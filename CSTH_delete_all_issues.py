"""
CSTH Delete All Issues
Deletes every issue in the CSTH Jira project.
Use this to "nuke" the project before re-uploading.
"""

import json
import logging
import os
import sys
import time
from pathlib import Path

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


def fetch_all_issue_keys(domain, project_key, email, api_token):
    """
    Paginate through every issue in the project and collect keys.
    Uses POST /rest/api/3/search (recommended for large datasets).
    """
    issue_keys = []
    start_at = 0
    max_results = 100

    while True:
        payload = {
            "jql": f"project = {project_key}",
            "startAt": start_at,
            "maxResults": max_results,
            "fields": ["key"]
        }

        response = requests.post(
            f"{domain}/rest/api/3/search",
            auth=HTTPBasicAuth(email, api_token),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json=payload
        )
        response.raise_for_status()
        data = response.json()

        issues = data.get("issues", [])
        if not issues:
            break

        for issue in issues:
            issue_keys.append(issue["key"])

        total = data.get("total", 0)
        start_at += len(issues)
        logger.info(f"Fetched {len(issue_keys)} / {total} issues...")

        if start_at >= total:
            break

    return issue_keys


def delete_issue(domain, issue_key, email, api_token):
    """Delete a single issue (including sub-tasks)."""
    url = f"{domain}/rest/api/3/issue/{issue_key}"
    params = {"deleteSubtasks": "true"}

    response = requests.delete(
        url,
        auth=HTTPBasicAuth(email, api_token),
        headers={"Accept": "application/json"},
        params=params
    )

    if response.status_code == 204:
        return True, None
    else:
        return False, f"HTTP {response.status_code}: {response.text}"


def main():
    # Confirm with user
    confirm = input(f"WARNING: This will delete ALL issues in project.\n"
                    f"Type 'yes' to proceed: ")
    if confirm.strip().lower() != "yes":
        logger.info("Aborted.")
        sys.exit(0)

    # Load credentials
    logger.info("Loading credentials...")
    creds = load_credentials()
    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    api_token = creds['API_TOKEN']
    project_key = creds['PROJECT_KEY']

    logger.info(f"Domain: {domain}")
    logger.info(f"Project: {project_key}")

    # Fetch all issue keys
    logger.info("Fetching all issues...")
    issue_keys = ['CSTH-2100', 'CSTH-2101']# fetch_all_issue_keys(domain, project_key, email, api_token)
    total = len(issue_keys)
    logger.info(f"Total issues to delete: {total}")

    if total == 0:
        logger.info("No issues found. Nothing to delete.")
        return

    # Confirm again
    confirm2 = input(f"\nReally delete {total} issues? Type 'delete {total}' to confirm: ")
    if confirm2.strip().lower() != f"delete {total}":
        logger.info("Aborted.")
        sys.exit(0)

    # Delete issues
    deleted = 0
    failed = 0
    for idx, key in enumerate(issue_keys, 1):
        success, err = delete_issue(domain, key, email, api_token)
        if success:
            deleted += 1
            logger.info(f"[{idx}/{total}] Deleted {key}")
        else:
            failed += 1
            logger.error(f"[{idx}/{total}] FAILED to delete {key}: {err}")

        # Small delay to avoid rate-limiting
        time.sleep(0.15)

    logger.info("=" * 60)
    logger.info(f"Done. Deleted: {deleted}, Failed: {failed}, Total: {total}")
    logger.info("You can now re-run the uploader.")


if __name__ == "__main__":
    main()
