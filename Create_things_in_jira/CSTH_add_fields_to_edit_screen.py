"""
Add existing CSTH custom fields to the edit/view screen
This script adds all fields that are on the create screen to the edit/view screen
"""

import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

# Allow importing csth_common from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from csth_common import load_credentials

_creds = load_credentials()
JIRA_DOMAIN = _creds['JIRA_DOMAIN']
JIRA_EMAIL = _creds['JIRA_EMAIL']
API_TOKEN = _creds['API_TOKEN']

CREATE_SCREEN_ID = "10000"  # CSTH: Blank project create issue screen
EDIT_SCREEN_ID = "10001"    # CSTH: Blank project edit/view issue screen


def get_screen_tabs(screen_id):
    """Get all tabs for a screen"""
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs"
    response = requests.get(
        url,
        auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
        headers={"Accept": "application/json"}
    )
    response.raise_for_status()
    return response.json()


def get_tab_fields(screen_id, tab_id):
    """Get all fields on a specific tab"""
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs/{tab_id}/fields"
    response = requests.get(
        url,
        auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
        headers={"Accept": "application/json"}
    )
    response.raise_for_status()
    return response.json()


def create_tab_if_not_exists(screen_id, tab_name):
    """Create tab on screen if it doesn't exist"""
    tabs = get_screen_tabs(screen_id)
    
    # Check if tab exists
    for tab in tabs:
        if tab['name'] == tab_name:
            print(f"  ✓ Tab '{tab_name}' already exists (ID: {tab['id']})")
            return tab['id']
    
    # Create tab
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs"
    response = requests.post(
        url,
        auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        json={"name": tab_name}
    )
    response.raise_for_status()
    tab_data = response.json()
    print(f"  ✓ Created tab '{tab_name}' (ID: {tab_data['id']})")
    return tab_data['id']


def add_field_to_tab(screen_id, tab_id, field_id, field_name):
    """Add a field to a specific tab"""
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs/{tab_id}/fields"
    
    try:
        response = requests.post(
            url,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json={"fieldId": field_id}
        )
        
        if response.status_code == 200:
            print(f"    ✓ Added '{field_name}'")
            return True
        elif response.status_code == 400 and "already exists" in response.text.lower():
            print(f"    ⊘ '{field_name}' already on this tab")
            return True
        else:
            print(f"    ✗ Failed to add '{field_name}': {response.status_code}")
            return False
            
    except Exception as e:
        print(f"    ✗ Error adding '{field_name}': {e}")
        return False


def main():
    print("=" * 70)
    print("Adding CSTH fields to edit/view screen")
    print("=" * 70)
    
    # Get tabs from create screen
    print("\n1. Reading create screen structure...")
    create_tabs = get_screen_tabs(CREATE_SCREEN_ID)
    print(f"   Found {len(create_tabs)} tab(s) on create screen")
    
    total_added = 0
    total_skipped = 0
    
    # Process each tab
    for create_tab in create_tabs:
        tab_name = create_tab['name']
        create_tab_id = create_tab['id']
        
        print(f"\n2. Processing tab: '{tab_name}'")
        
        # Get fields from create screen tab
        fields = get_tab_fields(CREATE_SCREEN_ID, create_tab_id)
        print(f"   Found {len(fields)} field(s)")
        
        if not fields:
            continue
        
        # Create/get same tab on edit screen
        edit_tab_id = create_tab_if_not_exists(EDIT_SCREEN_ID, tab_name)
        
        # Add each field to edit screen
        print(f"\n   Adding fields to edit/view screen:")
        for field in fields:
            field_id = field['id']
            field_name = field.get('name', field_id)
            
            # Skip system fields (don't start with customfield)
            if not field_id.startswith('customfield'):
                continue
            
            result = add_field_to_tab(EDIT_SCREEN_ID, edit_tab_id, field_id, field_name)
            if result:
                if "already" not in str(result):
                    total_added += 1
                else:
                    total_skipped += 1
    
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"  Fields added: {total_added}")
    print(f"  Fields already present: {total_skipped}")
    print("=" * 70)
    print("\n✓ Edit/view screen is now synced with create screen!")


if __name__ == '__main__':
    main()
