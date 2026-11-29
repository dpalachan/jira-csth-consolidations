"""
Create shared Jira filters for each Τύπος εργασίας (Work Type)
Filters are shared with all project members in the CSTH project
"""

import requests
import json
import os
import sys
from pathlib import Path

# Allow importing csth_common from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from csth_common import load_credentials

def load_field_mapping(mapping_file):
    """Load field mapping to get custom field IDs"""
    with open(mapping_file, 'r', encoding='utf-8') as f:
        return json.load(f)

def get_work_types():
    """Get the list of work types to create filters for"""
    work_types = [
        'ΕΚΣΚΑΦΗ_ΧΑΛΚΟΥ', 
        'ΑΠΟΚΑΤΑΣΤΗΣΗ_ΒΛΑΒΗΣ_ΧΑΛΚΙΝΟΥ_ΚΑΛΩΔΙΟΥ', 
        'ΕΠΑΝΑΦΟΡΑ_ΕΠΙΦΑΝΕΙΑΣ_ΧΑΛΚΟΥ', 
        'ΜΙΚΡΟΕΠΕΚΤΑΣΗ', 
        'ΑΠΟΚΑΤΑΣΤΗΣΗ_ΣΥΝΔΡΟΜΗΤΙΚΗΣ_ΒΛΑΒΗΣ', 
    ]
    return work_types

def create_shared_filter(jira_url, email, api_token, filter_name, jql, project_id, description=""):
    """Create a Jira filter shared with all project members"""
    
    url = f"{jira_url}/rest/api/3/filter"
    auth = (email, api_token)
    
    payload = {
        "name": filter_name,
        "jql": jql,
        "description": description or f"Φίλτρο για {filter_name}",
        "sharePermissions": [
            {
                "type": "project",
                "project": {
                    "id": project_id
                }
            }
        ],
        "favourite": False
    }
    
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json"
    }
    
    response = requests.post(url, auth=auth, json=payload, headers=headers)
    
    if response.status_code == 200:
        filter_data = response.json()
        print(f"✓ Δημιουργήθηκε φίλτρο '{filter_name}'")
        print(f"  ID: {filter_data['id']}")
        print(f"  URL: {filter_data['viewUrl']}")
        return filter_data
    else:
        print(f"✗ Σφάλμα κατά τη δημιουργία φίλτρου '{filter_name}': {response.status_code}")
        print(f"  Απάντηση: {response.text}")
        return None

def get_project_id(jira_url, email, api_token, project_key):
    """Get the numeric project ID from the project key"""
    url = f"{jira_url}/rest/api/3/project/{project_key}"
    auth = (email, api_token)
    
    response = requests.get(url, auth=auth)
    
    if response.status_code == 200:
        data = response.json()
        return data['id']
    else:
        print(f"✗ Σφάλμα κατά την ανάκτηση project ID: {response.status_code}")
        print(f"  Απάντηση: {response.text}")
        return None

def get_existing_filters(jira_url, email, api_token):
    """Get all existing filters to check for duplicates"""
    url = f"{jira_url}/rest/api/3/filter/search"
    auth = (email, api_token)
    
    response = requests.get(url, auth=auth)
    
    if response.status_code == 200:
        data = response.json()
        return {f['name']: f['id'] for f in data.get('values', [])}
    else:
        print(f"⚠ Δεν ήταν δυνατή η ανάκτηση υπαρχόντων φίλτρων: {response.status_code}")
        return {}

def main():
    # Setup paths
    script_dir = Path(__file__).parent
    base_dir = script_dir.parent
    mapping_file = base_dir / "CSTH_field_mapping.json"
    
    print("=" * 60)
    print("Δημιουργία Φίλτρων Jira για Τύπους Εργασίας")
    print("=" * 60)
    print()
    
    # Load configuration
    print("📂 Φόρτωση ρυθμίσεων...")
    credentials = load_credentials()
    field_mapping = load_field_mapping(mapping_file)
    
    jira_url = credentials['JIRA_DOMAIN']
    email = credentials['JIRA_EMAIL']
    api_token = credentials['API_TOKEN']
    project_key = credentials['PROJECT_KEY']
    
    # Get the custom field ID for "Τύπος εργασίας"
    work_type_field = field_mapping['field_mapping']['Τύπος εργασίας']
    work_type_field_id = work_type_field['id']
    
    print(f"  ✓ Jira Domain: {jira_url}")
    print(f"  ✓ Project Key: {project_key}")
    print(f"  ✓ Τύπος εργασίας Field: {work_type_field_id}")
    print()
    
    # Get project ID
    print("🔍 Ανάκτηση project ID...")
    project_id = get_project_id(jira_url, email, api_token, project_key)
    if not project_id:
        print("✗ Αδυναμία συνέχισης χωρίς project ID")
        return
    print(f"  ✓ Project ID: {project_id}")
    print()
    
    # Get work types from predefined list
    print("📋 Φόρτωση τύπων εργασίας...")
    work_types = get_work_types()
    print(f"  ✓ Θα δημιουργηθούν φίλτρα για {len(work_types)} τύποι εργασίας:")
    for wt in work_types:
        print(f"    - {wt}")
    print()
    
    # Check for existing filters
    print("🔍 Έλεγχος για υπάρχοντα φίλτρα...")
    existing_filters = get_existing_filters(jira_url, email, api_token)
    print(f"  ✓ Βρέθηκαν {len(existing_filters)} υπάρχοντα φίλτρα")
    print()
    
    # Create filters for each work type
    print("🔧 Δημιουργία φίλτρων...")
    print()
    
    created_count = 0
    skipped_count = 0
    
    for work_type in work_types:
        filter_name = f"Τύπος: {work_type}"
        
        # Check if filter already exists
        if filter_name in existing_filters:
            print(f"⊘ Παράλειψη '{filter_name}' - υπάρχει ήδη (ID: {existing_filters[filter_name]})")
            skipped_count += 1
            continue
        
        # Create JQL query using the custom field ID
        # For labels fields, we use the field name in quotes
        jql = f'project = "{project_key}" AND "Τύπος εργασίας" = "{work_type}"'
        
        description = f"Εμφάνιση όλων των εργασιών τύπου: {work_type}"
        
        result = create_shared_filter(
            jira_url=jira_url,
            email=email,
            api_token=api_token,
            filter_name=filter_name,
            jql=jql,
            project_id=project_id,
            description=description
        )
        
        if result:
            created_count += 1
        
        print()
    
    # Summary
    print("=" * 60)
    print("Ολοκλήρωση!")
    print(f"  ✓ Δημιουργήθηκαν: {created_count} φίλτρα")
    print(f"  ⊘ Παραλείφθηκαν: {skipped_count} φίλτρα (υπήρχαν ήδη)")
    print("=" * 60)
    print()
    print("Τα φίλτρα είναι πλέον διαθέσιμα σε όλα τα μέλη του project.")
    print("Μπορείτε να τα βρείτε στο Jira στο μενού 'Filters' > 'Shared with me'")

if __name__ == "__main__":
    main()
