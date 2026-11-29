import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

# Allow importing csth_common from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from csth_common import load_credentials

creds = load_credentials()
auth = HTTPBasicAuth(creds['JIRA_EMAIL'], creds['API_TOKEN'])
fields = requests.get(f"{creds['JIRA_DOMAIN']}/rest/api/3/field", auth=auth).json()

print("Searching for coordinate-related fields...\n")
for f in fields:
    if f.get('custom'):
        name = f.get('name', '')
        if any(term in name.lower() for term in ['πλατος', 'πλάτος', 'μηκος', 'μήκος', 'latitude', 'longitude']):
            print(f"{name} → {f['id']} → {f.get('schema', {}).get('custom', 'unknown')}")
