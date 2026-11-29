"""
CSTH Fix Problem Εναέριες Records (17/6/26 and 18/6/26)
--------------------------------------------------------
Targets the 130 records with dates 17 or 18 April 2026 that were skipped.
Updates three fields:
  - "Ημερομηνία ανάθεσης"  → "Ημερομηνία Ανάθεσης Εναέρια" (customfield_11015)
  - "Διεύθυνση"            → "Περιοχή" (customfield_10977)
  - "ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ"   → "Εργολάβος Εναέρια" (customfield_10980)

Usage:
  python CSTH_fix_problem_enaeries_records.py --dry-run   # Preview changes
  python CSTH_fix_problem_enaeries_records.py             # Execute updates
"""

import argparse
import datetime
import json
import logging
import sys
import time
from pathlib import Path

import pandas as pd
import requests
from requests.auth import HTTPBasicAuth

# Allow importing csth_common from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from csth_common import load_credentials

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)

script_folder = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
EXCEL_FILE = Path(r"Z:\Jira_TEBET\ConsololidationsTH_v2\Before_Jira_Loading\08.ΕΝΑΕΡΙΕΣ ΚΑΛΩΔΙΑΚΕΣ ΒΛΑΒΕΣ.xlsx")

# Value mappings for Διεύθυνση → Περιοχή
DIRECTION_TO_PERIOCHI_MAP = {
    "ΘΕΣ/ΝΙΚΗ": "ΘΕΣΣΑΛΟΝΙΚΗ",
    "ΠΑΥΛΟΥ ΜΕΛΑ": "ΠΑΥΛΟΥ_ΜΕΛΑ",
    "ΠΛΑΤ. ΔΗΜΟΚΡΑΤΙΑΣ": "ΠΛΑΤ_ΔΗΜΟΚΡΑΤΙΑΣ"
    # Add any other mappings if needed
}

SYNERGEIO_TO_ERGOLABOS_MAP = {
    "ΓΙΩΡΓΟΣ_-_ΣΩΤΗΡΗΣ": "ΓΙΩΡΓΟΣ_ΣΩΤΗΡΗΣ",
    "ΣΑΝΤΟΡΙΝΟΣ": "ΣΑΝΤΟΡΙΝΟΣ",
    "ΓΚΟΥΤΖΟΥΒΑΛΟΣ_ΓΕΩΡΓΙΟΣ": "ΓΚΟΥΤΖΟΥΒΑΛΟΣ_ΓΕΩΡΓΙΟΣ",
    "ΣΤΟΓΙΑΝΝΗΣ": "ΣΤΟΓΙΑΝΝΗΣ"
    # Add any other mappings if needed
}

# Current Περιοχή value used to filter target issues
CURRENT_PERIOCHI_VALUE = "ΑΠΟΚΑΤΑΣΤΑΣΗ_ΣΥΝΔΡΟΜΗΤΙΚΗΣ_ΒΛΑΒΗΣ, ΜΙΚΡΟΕΠΕΚΤΑΣΗ"

# Target dates (day of month)
TARGET_DAYS = [17, 18]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_field_mapping():
    """Load field mapping from CSTH_field_mapping.json"""
    mapping_file = script_folder / 'CSTH_field_mapping.json'
    with open(mapping_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data['field_mapping']


def parse_excel_date(date_val):
    """
    Parse Excel date to Jira datetime format.
    Input: 2026-04-17 or 2026-04-17 00:00:00
    Output: 2026-04-17T00:00:00.000+0000
    """
    if not date_val or pd.isna(date_val):
        return None

    # Handle datetime objects from pandas
    if isinstance(date_val, (datetime.datetime, datetime.date)):
        if isinstance(date_val, datetime.datetime):
            return date_val.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
        return f"{date_val.strftime('%Y-%m-%d')}T00:00:00.000+0000"

    date_str = str(date_val).strip()
    if not date_str or date_str.lower() == 'nan':
        return None

    try:
        if ' ' in date_str:
            date_part, time_part = date_str.split(' ', 1)
            # Take only HH:MM:SS, ignore microseconds
            time_part = time_part.split('.')[0] if '.' in time_part else time_part
            return f"{date_part}T{time_part}.000+0000"
        else:
            return f"{date_str}T00:00:00.000+0000"
    except Exception as e:
        logger.warning(f"Error parsing date '{date_str}': {e}")
        return None


def sanitize_multiselect_value(value):
    """
    Sanitize value for multiselect field (like contractor names).
    Replace spaces with underscores, remove parentheses.
    """
    if not value or pd.isna(value):
        return ""
    sanitized = str(value).strip()
    sanitized = sanitized.replace(' ', '_').replace('(', '').replace(')', '').replace('/', '_')
    # Remove any other special characters
    sanitized = ''.join(c for c in sanitized if c.isalnum() or c in ['_', '-'])
    return sanitized


def fetch_target_issues(domain, project_key, email, api_token, query_field_id, sr_field_id):
    """
    Fetch all issues where the query field (Τύπος εργασίας) matches CURRENT_PERIOCHI_VALUE.
    Returns list of dicts: {'key': ..., 'sr_id': ...}
    """
    issues = []
    last_key = None
    max_results = 100
    max_iterations = 5000
    iteration = 0

    fields_param = f"{sr_field_id},{query_field_id}"

    while iteration < max_iterations:
        iteration += 1

        # Build JQL using the query field number
        field_num = query_field_id.replace("customfield_", "")
        if last_key:
            jql = (f'project = {project_key} AND cf[{field_num}] in '
                   f'({CURRENT_PERIOCHI_VALUE}) AND key > "{last_key}" ORDER BY key ASC')
        else:
            jql = (f'project = {project_key} AND cf[{field_num}] in '
                   f'({CURRENT_PERIOCHI_VALUE}) ORDER BY key ASC')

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
            sr_raw = fields.get(sr_field_id, "")
            sr_id = str(sr_raw).strip() if sr_raw else ""

            issues.append({
                "key": issue["key"],
                "sr_id": sr_id
            })
            last_key = issue["key"]

        logger.info(f"Fetched {len(issues)} issues (batch: {len(page_issues)})...")

        if len(page_issues) < max_results:
            break

    if iteration >= max_iterations:
        logger.warning(f"Stopped after {max_iterations} iterations (safety limit)")

    return issues


def main():
    parser = argparse.ArgumentParser(description="Fix Problem Εναέριες Records")
    parser.add_argument("--dry-run", action="store_true", help="Preview payloads without sending to Jira")
    args = parser.parse_args()

    # Load config
    creds = load_credentials()
    field_mapping = load_field_mapping()

    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']
    project_key = creds['PROJECT_KEY']

    # Field used to query/filter issues in Jira (Τύπος εργασίας)
    query_field_id = field_mapping["Τύπος εργασίας"]["id"]
    # Field to update: Περιοχή
    periochi_field_id = field_mapping["Περιοχή"]["id"]
    anathesi_field_id = field_mapping["Ημερομηνία Ανάθεσης Εναέρια"]["id"]
    ergolabos_field_id = field_mapping["Εργολάβος Εναέρια"]["id"]
    sr_field_id = field_mapping["SR ID"]["id"]

    # Read Excel
    logger.info(f"Reading Excel: {EXCEL_FILE}")
    df = pd.read_excel(EXCEL_FILE)

    # Verify required columns exist
    required_cols = ["SR", "Ημερομηνία ανάθεσης", "Διεύθυνση", "ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ"]
    for col in required_cols:
        if col not in df.columns:
            logger.error(f"Excel must contain a '{col}' column.")
            sys.exit(1)

    # Filter to only problem records (dates with day 17 or 18 in June 2026)
    df['date_parsed'] = pd.to_datetime(df['Ημερομηνία ανάθεσης'], errors='coerce')
    problem_df = df[
        (df['date_parsed'].dt.day.isin(TARGET_DAYS)) &
        (df['date_parsed'].dt.month == 6) &
        (df['date_parsed'].dt.year == 2026)
    ].copy()
    logger.info(f"Found {len(problem_df)} problem records in Excel (June 2026, days {TARGET_DAYS})")

    # Build Excel lookup: SR -> {anathesi, direction, ergolabos}
    excel_data = {}
    for _, row in problem_df.iterrows():
        sr = str(row.get("SR", "")).strip()
        if not sr:
            continue
        
        anathesi = row.get("Ημερομηνία ανάθεσης", "")
        direction = row.get("Διεύθυνση", "")
        ergolabos = row.get("ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ", "")
        
        excel_data[sr] = {
            "anathesi": anathesi if not pd.isna(anathesi) else "",
            "direction": direction if not pd.isna(direction) else "",
            "ergolabos": ergolabos if not pd.isna(ergolabos) else ""
        }
    logger.info(f"Problem records with SR: {len(excel_data)}")

    # Fetch Jira issues
    logger.info(f"Fetching Jira issues where Τύπος εργασίας in ({CURRENT_PERIOCHI_VALUE})...")
    jira_issues = fetch_target_issues(domain, project_key, email, api_token, query_field_id, sr_field_id)
    logger.info(f"Found {len(jira_issues)} total Jira issues")

    # Match and update
    updated = 0
    failed = 0
    skipped = 0
    no_match = 0

    for idx, issue in enumerate(jira_issues):
        issue_key = issue["key"]
        sr_id = issue["sr_id"]

        if not sr_id:
            skipped += 1
            continue

        excel_row = excel_data.get(sr_id)
        if not excel_row:
            # Not a problem record, skip
            no_match += 1
            continue

        # Build payload
        payload = {"fields": {}}

        # 1. Ημερομηνία Ανάθεσης Εναέρια (datetime)
        anathesi_raw = excel_row["anathesi"]
        if anathesi_raw and str(anathesi_raw).strip().lower() != "nan":
            parsed_date = parse_excel_date(anathesi_raw)
            if parsed_date:
                payload["fields"][anathesi_field_id] = parsed_date

        # 2. Περιοχή (select) - from Διεύθυνση column
        direction_raw = excel_row["direction"]
        if direction_raw and str(direction_raw).strip().lower() != "nan":
            direction_val = str(direction_raw).strip()
            # Apply value mapping if configured
            mapped_val = DIRECTION_TO_PERIOCHI_MAP.get(direction_val, direction_val)
            payload["fields"][periochi_field_id] = {"value": mapped_val}

        # 3. Εργολάβος Εναέρια (multiselect) - from ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ column
        ergolabos_raw = excel_row["ergolabos"]
        if ergolabos_raw and str(ergolabos_raw).strip().lower() != "nan":
            ergolabos_val = sanitize_multiselect_value(ergolabos_raw)
            if ergolabos_val:
                # Apply value mapping to existing Jira options
                mapped_ergolabos = SYNERGEIO_TO_ERGOLABOS_MAP.get(ergolabos_val, ergolabos_val)
                payload["fields"][ergolabos_field_id] = [{"value": mapped_ergolabos}]

        if not payload["fields"]:
            logger.info(f"[{idx + 1}/{len(jira_issues)}] {issue_key}: no data to update, skipping")
            skipped += 1
            continue

        if args.dry_run:
            logger.info(f"[{updated + 1}] 📝 DRY-RUN {issue_key} (SR: {sr_id})")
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
            logger.info(f"[{updated + 1}] ✅ Updated {issue_key} (SR: {sr_id})")
            updated += 1

        except requests.exceptions.HTTPError as e:
            failed += 1
            err_detail = ""
            try:
                err_detail = e.response.json()
            except Exception:
                err_detail = e.response.text
            logger.error(f"❌ FAILED {issue_key}: {e}")
            logger.error(f"    Payload: {json.dumps(payload, ensure_ascii=False)}")
            logger.error(f"    Response: {err_detail}")

        except Exception as e:
            failed += 1
            logger.error(f"❌ FAILED {issue_key}: {e}")

        # Gentle rate-limiting
        time.sleep(0.15)

    logger.info("=" * 60)
    logger.info(f"Done. Updated: {updated}, Failed: {failed}, Skipped (no data): {skipped}, Not in problem set: {no_match}")


if __name__ == "__main__":
    main()
