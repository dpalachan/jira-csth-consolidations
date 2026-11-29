"""
CSTH Create Space-Free Options
-----------------------------
Scans all issues for the contractor multiselect fields, finds values that
contain spaces, and creates new underscore-replacement options in Jira.

This does NOT update existing issue values — it only adds new options to the
field configuration. After running this, use CSTH_bulk_field_updater.py to
migrate the actual issue values.

Usage:
    python CSTH_create_spacefree_options.py              # create new options
    python CSTH_create_spacefree_options.py --delete-old # remove spaced options
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

from csth_common import load_credentials

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)

script_folder = Path(__file__).parent

# Target fields to scan and create space-free options for
TARGET_FIELDS = [
    "Εργολάβος Εναέρια",
    "Εργολάβος Χωμ.",
    "Εργολάβος Δικ.",
    "Εργολάβος FTTH",
    "Περιοχή",
    "Τύπος εργασίας"
]


def load_field_mapping():
    mapping_file = script_folder / 'CSTH_field_mapping.json'
    with open(mapping_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data['field_mapping']


def fetch_all_issues(domain, project_key, email, api_token, field_ids):
    """Key-based pagination to fetch every issue in the project."""
    issues = []
    last_key = None
    max_results = 100
    max_iterations = 5000
    iteration = 0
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
            break

        for issue in page_issues:
            fields = issue.get("fields", {})
            issues.append(fields)
            last_key = issue["key"]

        logger.info(f"Fetched {len(issues)} issues (batch: {len(page_issues)})...")

        if len(page_issues) < max_results:
            break

    if iteration >= max_iterations:
        logger.warning("Stopped after safety limit")

    return issues


def extract_multiselect_values(raw):
    """Extract list of values from a Jira multiselect field."""
    if not raw:
        return []
    if isinstance(raw, list):
        return [item.get("value", item) if isinstance(item, dict) else item for item in raw]
    if isinstance(raw, dict) and "value" in raw:
        return [raw["value"]]
    return [str(raw)]


def get_field_context_id(domain, email, api_token, field_id):
    """Get the first context ID for a custom field."""
    url = f"{domain}/rest/api/3/field/{field_id}/context"
    response = requests.get(url, auth=HTTPBasicAuth(email, api_token),
                            headers={"Accept": "application/json"})
    if response.status_code != 200:
        logger.error(f"Failed to get contexts for {field_id}: {response.status_code}")
        return None
    contexts = response.json().get("values", [])
    if not contexts:
        logger.error(f"No contexts found for {field_id}")
        return None
    return contexts[0]["id"]


def get_existing_options(domain, email, api_token, field_id, context_id):
    """Return set of existing option values for a field context."""
    existing = set()
    url = f"{domain}/rest/api/3/field/{field_id}/context/{context_id}/option"
    response = requests.get(url, auth=HTTPBasicAuth(email, api_token),
                            headers={"Accept": "application/json"})
    if response.status_code == 200:
        for opt in response.json().get("values", []):
            existing.add(opt.get("value", ""))
    else:
        logger.warning(f"Could not read existing options for {field_id}: {response.status_code}")
    return existing


def get_existing_options_with_ids(domain, email, api_token, field_id, context_id):
    """Return list of dicts {id, value} for all options in a field context."""
    options = []
    url = f"{domain}/rest/api/3/field/{field_id}/context/{context_id}/option"
    response = requests.get(url, auth=HTTPBasicAuth(email, api_token),
                            headers={"Accept": "application/json"})
    if response.status_code == 200:
        for opt in response.json().get("values", []):
            options.append({"id": opt.get("id"), "value": opt.get("value", "")})
    else:
        logger.warning(f"Could not read existing options for {field_id}: {response.status_code}")
    return options


def delete_option(domain, email, api_token, field_id, context_id, option_id):
    """Delete a single option from a select/multiselect field."""
    url = f"{domain}/rest/api/3/field/{field_id}/context/{context_id}/option/{option_id}"
    response = requests.delete(
        url,
        auth=HTTPBasicAuth(email, api_token),
        headers={"Accept": "application/json"}
    )
    if response.status_code in [200, 204]:
        return True
    else:
        logger.error(f"Failed to delete option {option_id}: {response.status_code} - {response.text[:200]}")
        return False


def create_option(domain, email, api_token, field_id, context_id, value):
    """Create a single option in a select/multiselect field."""
    url = f"{domain}/rest/api/3/field/{field_id}/context/{context_id}/option"
    payload = {"options": [{"value": value, "disabled": False}]}
    response = requests.post(
        url,
        auth=HTTPBasicAuth(email, api_token),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        json=payload
    )
    if response.status_code in [200, 201]:
        return True
    else:
        logger.error(f"Failed to add '{value}': {response.status_code} - {response.text[:200]}")
        return False


def create_mode(creds, field_mapping):
    """Scan issues and create new space-free options."""
    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']
    project_key = creds['PROJECT_KEY']

    target_field_info = []
    for name in TARGET_FIELDS:
        if name not in field_mapping:
            logger.warning(f"Field '{name}' not in mapping, skipping")
            continue
        target_field_info.append((name, field_mapping[name]["id"]))

    if not target_field_info:
        logger.error("No target fields found")
        sys.exit(1)

    logger.info(f"Target fields: {[n for n, _ in target_field_info]}")
    field_ids = [fid for _, fid in target_field_info]

    logger.info("Fetching all issues...")
    issues = fetch_all_issues(domain, project_key, email, api_token, field_ids)
    logger.info(f"Total issues fetched: {len(issues)}")

    field_values = {name: set() for name, _ in target_field_info}
    for issue_fields in issues:
        for name, fid in target_field_info:
            raw = issue_fields.get(fid)
            for val in extract_multiselect_values(raw):
                if val:
                    field_values[name].add(val)

    logger.info("=" * 60)
    for name, fid in target_field_info:
        values = field_values[name]
        spaced = {v for v in values if " " in v}
        if not spaced:
            logger.info(f"\n{name}: no spaced values found")
            continue

        logger.info(f"\n{name}: {len(spaced)} spaced values out of {len(values)} total")

        context_id = get_field_context_id(domain, email, api_token, fid)
        if not context_id:
            logger.error(f"  Skipping — could not determine context for {name}")
            continue

        existing = get_existing_options(domain, email, api_token, fid, context_id)

        created = 0
        skipped = 0
        for old_val in sorted(spaced):
            new_val = old_val.replace(" ", "_").replace("(", "").replace(")", "")
            if new_val in existing:
                logger.info(f"  SKIP '{old_val}' → '{new_val}' (already exists)")
                skipped += 1
                continue

            logger.info(f"  CREATE '{old_val}' → '{new_val}'")
            if create_option(domain, email, api_token, fid, context_id, new_val):
                created += 1
                existing.add(new_val)
            else:
                logger.error(f"    FAILED to create '{new_val}'")

        logger.info(f"  Done: {created} created, {skipped} skipped (already existed)")

    logger.info("\n" + "=" * 60)
    logger.info("Next step: run CSTH_bulk_field_updater.py to migrate issue values")


def delete_old_mode(creds, field_mapping):
    """Delete old options that contain spaces from each target field."""
    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']

    target_field_info = []
    for name in TARGET_FIELDS:
        if name not in field_mapping:
            logger.warning(f"Field '{name}' not in mapping, skipping")
            continue
        target_field_info.append((name, field_mapping[name]["id"]))

    if not target_field_info:
        logger.error("No target fields found")
        sys.exit(1)

    logger.info("=" * 60)
    logger.info("DELETE OLD SPACED OPTIONS")
    logger.info("=" * 60)

    for name, fid in target_field_info:
        logger.info(f"\n{name}:")

        context_id = get_field_context_id(domain, email, api_token, fid)
        if not context_id:
            logger.error(f"  Could not determine context, skipping")
            continue

        options = get_existing_options_with_ids(domain, email, api_token, fid, context_id)
        spaced_options = [opt for opt in options if " " in opt["value"]]

        if not spaced_options:
            logger.info(f"  No spaced options to delete")
            continue

        logger.info(f"  Found {len(spaced_options)} spaced option(s) to delete")

        deleted = 0
        failed = 0
        for opt in spaced_options:
            logger.info(f"  DELETE '{opt['value']}' (id={opt['id']})")
            if delete_option(domain, email, api_token, fid, context_id, opt["id"]):
                deleted += 1
            else:
                failed += 1

        logger.info(f"  Done: {deleted} deleted, {failed} failed")

    logger.info("\n" + "=" * 60)


def main():
    parser = argparse.ArgumentParser(description="CSTH Create / Delete Space-Free Options")
    parser.add_argument(
        "--delete-old",
        action="store_true",
        help="Delete old options that contain spaces from the field configuration"
    )
    args = parser.parse_args()

    creds = load_credentials()
    field_mapping = load_field_mapping()

    if args.delete_old:
        delete_old_mode(creds, field_mapping)
    else:
        create_mode(creds, field_mapping)


if __name__ == "__main__":
    main()
