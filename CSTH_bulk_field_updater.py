"""
CSTH Bulk Field Updater
-----------------------
Exports current field values from all CSTH issues to Excel, allows editing,
then bulk-updates them back into Jira.

Modes:
  1. Export:  python CSTH_bulk_field_updater.py --export
              → Creates CSTH_bulk_export.xlsx with current values

  2. Update:  python CSTH_bulk_field_updater.py --update
              → Reads CSTH_bulk_update.xlsx and updates every issue

  3. Dry-run: python CSTH_bulk_field_updater.py --update --dry-run
              → Preview payloads without sending to Jira

Typical workflow for renaming multiselect options (e.g. space → underscore):
  1. In Jira, add the new option names to each multiselect field configuration.
  2. Run: python CSTH_bulk_field_updater.py --export
  3. Open CSTH_bulk_export.xlsx, edit the values (e.g. "ΜΕΚΑ ΔΗΜΗΤΡΙΟΣ" → "ΜΕΚΑ_ΔΗΜΗΤΡΙΟΣ").
  4. Save as CSTH_bulk_update.xlsx.
  5. Run: python CSTH_bulk_field_updater.py --update
  6. In Jira, remove the old option names from the field configuration.

Note: Jira does NOT automatically migrate existing issue values when you rename
an option. You must run this updater (or manually edit each issue).
"""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests
from requests.auth import HTTPBasicAuth

from csth_common import load_credentials

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)

script_folder = Path(__file__).parent

EXPORT_FILE = script_folder / "CSTH_bulk_export.xlsx"
UPDATE_FILE = script_folder / "CSTH_bulk_update.xlsx"

# ---------------------------------------------------------------------------
# Config: which fields to read / update
# ---------------------------------------------------------------------------
# These are the "contractor" multiselect fields the user is concerned with.
# Add or remove field names here as needed.
DEFAULT_TARGET_FIELDS = [
    "Εργολάβος Εναέρια",
    "Εργολάβος Χωμ.",
    "Εργολάβος Δικ.",
    "Εργολάβος FTTH",
    "Τύπος εργασίας",
    "Περιοχή"
]


def load_field_mapping():
    """Load field mapping from CSTH_field_mapping.json"""
    mapping_file = script_folder / 'CSTH_field_mapping.json'
    with open(mapping_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data['field_mapping']


def fetch_all_issues(domain, project_key, email, api_token, field_ids):
    """
    Paginate through every issue in the project using key-based pagination.
    Returns list of dicts: { 'key': ..., 'csth_id': ..., 'fields': {field_id: raw_value} }
    """
    issues = []
    last_key = None
    max_results = 100
    max_iterations = 5000  # Safety limit
    iteration = 0

    # Always include the CSTH ID field (ID Εργασίας)
    all_field_ids = list(set(field_ids + ["customfield_10839"]))
    fields_param = ",".join(all_field_ids)

    while iteration < max_iterations:
        iteration += 1

        if last_key:
            jql = f'project = {project_key} AND key > "{last_key}" ORDER BY key ASC'
        else:
            jql = f'project = {project_key} ORDER BY key ASC'

        params = {
            "jql": jql,
            "maxResults": max_results,
            "fields": fields_param
        }

        response = requests.get(
            f"{domain}/rest/api/3/search/jql",
            auth=HTTPBasicAuth(email, api_token),
            headers={"Accept": "application/json"},
            params=params
        )
        response.raise_for_status()
        data = response.json()

        page_issues = data.get("issues", [])
        if not page_issues:
            logger.info("No more issues found")
            break

        for issue in page_issues:
            fields = issue.get("fields", {})
            csth_id = fields.get("customfield_10839", "")
            issues.append({
                "key": issue["key"],
                "csth_id": csth_id if csth_id else "",
                "fields": fields
            })
            last_key = issue["key"]

        logger.info(f"Fetched {len(issues)} issues (batch: {len(page_issues)})...")

        # Stop when the last page had fewer results than requested
        if len(page_issues) < max_results:
            logger.info("Last page reached")
            break

    if iteration >= max_iterations:
        logger.warning(f"Stopped after {max_iterations} iterations (safety limit)")

    return issues


def extract_multiselect_value(raw):
    """
    Jira multiselect raw format: [{"value": "Opt1"}, {"value": "Opt2"}]
    Returns semicolon-joined string: "Opt1;Opt2"
    """
    if not raw:
        return ""
    if isinstance(raw, list):
        values = []
        for item in raw:
            if isinstance(item, dict) and "value" in item:
                values.append(item["value"])
            elif isinstance(item, str):
                values.append(item)
        return ";".join(values)
    if isinstance(raw, dict) and "value" in raw:
        return raw["value"]
    return str(raw)


def format_multiselect_for_jira(value_string):
    """
    Converts semicolon-separated string to Jira multiselect payload:
    [{"value": "Opt1"}, {"value": "Opt2"}]
    """
    if not value_string or str(value_string).strip() == "":
        return []
    values = [v.strip() for v in str(value_string).split(";") if v.strip()]
    return [{"value": v} for v in values]


def format_select_for_jira(value_string):
    """
    Converts string to Jira select payload:
    {"value": "Opt1"}
    """
    if not value_string or str(value_string).strip() == "":
        return None
    return {"value": str(value_string).strip()}


def export_mode(creds, field_mapping):
    """Export current field values for all issues to Excel."""
    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']
    project_key = creds['PROJECT_KEY']

    # Resolve field IDs for target fields
    target_field_ids = []
    target_field_names = []
    for name in DEFAULT_TARGET_FIELDS:
        if name in field_mapping:
            target_field_ids.append(field_mapping[name]["id"])
            target_field_names.append(name)
        else:
            logger.warning(f"Field '{name}' not found in mapping, skipping.")

    if not target_field_ids:
        logger.error("No valid target fields found. Check DEFAULT_TARGET_FIELDS and mapping.")
        sys.exit(1)

    logger.info(f"Exporting fields: {target_field_names}")
    logger.info("Fetching all issues...")
    issues = fetch_all_issues(domain, project_key, email, api_token, target_field_ids)

    # Build DataFrame
    rows = []
    for issue in issues:
        row = {
            "Issue Key": issue["key"],
            "CSTH ID (ID Εργασίας)": issue["csth_id"],
        }
        for name in target_field_names:
            field_id = field_mapping[name]["id"]
            raw_value = issue["fields"].get(field_id)
            row[name] = extract_multiselect_value(raw_value)
        rows.append(row)

    df = pd.DataFrame(rows)
    df.to_excel(EXPORT_FILE, index=False)
    logger.info(f"Exported {len(df)} issues to: {EXPORT_FILE}")
    logger.info("Edit the values in this file, then save as CSTH_bulk_update.xlsx and run --update")


def update_mode(creds, field_mapping, dry_run=False):
    """Read update Excel and push changes to Jira."""
    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']

    if not UPDATE_FILE.exists():
        logger.error(f"Update file not found: {UPDATE_FILE}")
        logger.error("Please create it (e.g. by copying/editing the export file).")
        sys.exit(1)

    logger.info(f"Reading update file: {UPDATE_FILE}")
    df = pd.read_excel(UPDATE_FILE, dtype=str)

    # Detect expected columns
    if "Issue Key" not in df.columns:
        logger.error("Excel must contain an 'Issue Key' column.")
        sys.exit(1)

    # Determine which fields are present in the Excel (must exist in mapping)
    updateable_fields = []
    for col in df.columns:
        if col in field_mapping and col not in ("Issue Key", "CSTH ID (ID Εργασίας)"):
            updateable_fields.append(col)

    if not updateable_fields:
        logger.error("No recognizable Jira field columns found in the Excel.")
        sys.exit(1)

    logger.info(f"Will update fields: {updateable_fields}")

    updated = 0
    failed = 0
    skipped = 0

    for idx, row in df.iterrows():
        issue_key = str(row.get("Issue Key", "")).strip()
        if not issue_key:
            logger.warning(f"Row {idx + 2}: missing Issue Key, skipping")
            skipped += 1
            continue

        payload = {"fields": {}}

        for field_name in updateable_fields:
            field_id = field_mapping[field_name]["id"]
            field_type = field_mapping[field_name].get("type", "")
            type_key = field_type.split(":")[-1] if ":" in field_type else field_type

            raw_val = row.get(field_name, "")
            if pd.isna(raw_val):
                raw_val = ""
            raw_val = str(raw_val).strip()

            # Skip empty / blank — Jira API treats empty string differently from null;
            # we skip entirely so we don't accidentally wipe a field.
            if raw_val == "" or raw_val.lower() == "nan":
                continue

            if type_key == "multiselect":
                payload["fields"][field_id] = format_multiselect_for_jira(raw_val)
            elif type_key == "select":
                payload["fields"][field_id] = format_select_for_jira(raw_val)
            elif type_key == "labels":
                # semicolon-separated labels
                labels = [v.strip() for v in raw_val.split(";") if v.strip()]
                payload["fields"][field_id] = labels
            elif type_key in ("textfield", "textarea"):
                payload["fields"][field_id] = raw_val
            else:
                # Fallback: pass as-is
                payload["fields"][field_id] = raw_val

        if not payload["fields"]:
            logger.info(f"[{idx + 1}/{len(df)}] {issue_key}: no changes, skipping")
            skipped += 1
            continue

        if dry_run:
            logger.info(f"[{idx + 1}/{len(df)}] 📝 DRY-RUN {issue_key}")
            logger.info(f"    Payload: {json.dumps(payload, ensure_ascii=False)}")
            updated += 1
            continue

        try:
            response = requests.put(
                f"{domain}/rest/api/3/issue/{issue_key}",
                auth=HTTPBasicAuth(email, api_token),
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                json=payload
            )
            response.raise_for_status()
            logger.info(f"[{idx + 1}/{len(df)}] ✅ Updated {issue_key}")
            updated += 1

        except requests.exceptions.HTTPError as e:
            failed += 1
            err_detail = ""
            try:
                err_detail = e.response.json()
            except Exception:
                err_detail = e.response.text
            logger.error(f"[{idx + 1}/{len(df)}] ❌ FAILED {issue_key}: {e}")
            logger.error(f"    Payload: {json.dumps(payload, ensure_ascii=False)}")
            logger.error(f"    Response: {err_detail}")

        except Exception as e:
            failed += 1
            logger.error(f"[{idx + 1}/{len(df)}] ❌ FAILED {issue_key}: {e}")

        # Gentle rate-limiting
        time.sleep(0.15)

    logger.info("=" * 60)
    logger.info(f"Done. Updated: {updated}, Failed: {failed}, Skipped: {skipped}, Total: {len(df)}")


def main():
    parser = argparse.ArgumentParser(description="CSTH Bulk Field Updater")
    parser.add_argument(
        "--export",
        action="store_true",
        help="Export current field values from all issues to Excel"
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="Read update Excel and push changes to Jira"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview payloads without sending to Jira (only valid with --update)"
    )
    args = parser.parse_args()

    if not args.export and not args.update:
        parser.print_help()
        sys.exit(0)

    if args.dry_run and not args.update:
        logger.error("--dry-run can only be used together with --update")
        sys.exit(1)

    creds = load_credentials()
    field_mapping = load_field_mapping()

    if args.export:
        export_mode(creds, field_mapping)
    elif args.update:
        update_mode(creds, field_mapping, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
