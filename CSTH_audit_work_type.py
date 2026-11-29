"""
CSTH Audit Work Type
--------------------
Finds all issues in the CSTH project that are missing the
"Τύπος εργασίας" custom field value and exports them to Excel.

Usage:
    python CSTH_audit_work_type.py

Output:
    CSTH_missing_work_type.xlsx
"""

import json
import logging
import sys
from pathlib import Path

import pandas as pd
import requests
from requests.auth import HTTPBasicAuth

from csth_common import load_credentials

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)

script_folder = Path(__file__).parent
OUTPUT_FILE = script_folder / "CSTH_missing_work_type.xlsx"


def load_field_mapping():
    """Load field mapping from CSTH_field_mapping.json"""
    mapping_file = script_folder / 'CSTH_field_mapping.json'
    with open(mapping_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data['field_mapping']


def fetch_all_issues(domain, project_key, email, api_token, work_type_field_id):
    """
    Paginate through every issue in the project.
    Returns list of issue dicts with key and work_type value.
    """
    issues = []
    last_key = None
    max_results = 100
    max_iterations = 5000
    iteration = 0

    while iteration < max_iterations:
        iteration += 1

        if last_key:
            jql = f'project = {project_key} AND key > "{last_key}" ORDER BY key ASC'
        else:
            jql = f'project = {project_key} ORDER BY key ASC'

        params = {
            "jql": jql,
            "maxResults": max_results,
            "fields": f"key,summary,{work_type_field_id}"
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
            work_type_raw = fields.get(work_type_field_id)
            work_type_value = ""
            if isinstance(work_type_raw, dict) and "value" in work_type_raw:
                work_type_value = work_type_raw["value"]
            elif isinstance(work_type_raw, list) and len(work_type_raw) > 0:
                if isinstance(work_type_raw[0], dict) and "value" in work_type_raw[0]:
                    work_type_value = work_type_raw[0]["value"]
                else:
                    work_type_value = str(work_type_raw[0])
            elif work_type_raw:
                work_type_value = str(work_type_raw)

            issues.append({
                "Issue Key": issue["key"],
                "Summary": fields.get("summary", ""),
                "Τύπος εργασίας": work_type_value,
                "Has Work Type": bool(work_type_value and str(work_type_value).strip())
            })
            last_key = issue["key"]

        logger.info(f"Fetched {len(issues)} issues (batch: {len(page_issues)})...")

        if len(page_issues) < max_results:
            break

    if iteration >= max_iterations:
        logger.warning(f"Stopped after {max_iterations} iterations (safety limit)")

    return issues


def main():
    creds = load_credentials()
    field_mapping = load_field_mapping()

    domain = creds['JIRA_DOMAIN']
    project_key = creds['PROJECT_KEY']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']

    work_type_field_id = field_mapping.get('Τύπος εργασίας', {}).get('id', 'customfield_10982')

    logger.info(f"Auditing project {project_key} for missing 'Τύπος εργασίας' values...")
    logger.info(f"Using field ID: {work_type_field_id}")

    all_issues = fetch_all_issues(domain, project_key, email, api_token, work_type_field_id)

    if not all_issues:
        logger.info("No issues found in project.")
        sys.exit(0)

    missing_issues = [issue for issue in all_issues if not issue["Has Work Type"]]

    logger.info(f"Total issues scanned: {len(all_issues)}")
    logger.info(f"Issues with work type: {len(all_issues) - len(missing_issues)}")
    logger.info(f"Issues missing work type: {len(missing_issues)}")

    if not missing_issues:
        logger.info("All issues have a work type assigned. Nothing to export.")
        sys.exit(0)

    # Build DataFrame and export
    df = pd.DataFrame(missing_issues)
    df = df.drop(columns=["Has Work Type"])
    df.to_excel(OUTPUT_FILE, index=False)

    logger.info(f"Exported {len(df)} issues missing work type to: {OUTPUT_FILE}")
    logger.info("You can use CSTH_bulk_field_updater.py to populate these fields.")


if __name__ == "__main__":
    main()
