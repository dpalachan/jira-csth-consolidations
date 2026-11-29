"""
CSTH Field ID Mapper
Queries Jira API to retrieve custom field IDs and types for the CSTH project
Outputs mapping to CSTH_field_mapping.json
"""

import json
import os
import requests
from requests.auth import HTTPBasicAuth

from csth_common import load_credentials

# Required field names to search for
REQUIRED_FIELDS = [
    "SR ID",
    "Ημερομηνία Δημιουργίας FSM",
    "Όνομα",
    "Επώνυμο",
    "Κατάσταση",
    "Τύπος εργασίας",
    "Τ.Τ.Λ.Π.",
    "ΤΤΛΠ",  # Alternative spelling
    "Ημερομηνία Ολοκλήρωσης",
    "Γεωγραφικό Πλατος-Μήκος",  # Combined coordinates (as found in Jira)
    "Γεωγραφικό Πλάτος",  # For reference (separate field)
    "Γεωγραφικό Μήκος",   # For reference (separate field)
    "Έγκριση Εργασίας",
    "Κατηγορία Αιτήματος",
    "A/K",
    "ΑΚ",  # Alternative spelling
    "ID Εργασίας",
    "Εργολάβος Χωμ.",      # Excavation contractor (from Task_Tracking)
    "Εργολάβος Δικ.",      # Cable crew (from Task_Tracking)
    "Εργολάβος Εναέρια",   # Aerial crew (from Task_Tracking)
    "Αριθμός Λογαριασμού"  # Invoice number (from Λογαριασμος.xlsx)
]

def get_all_fields(domain, email, token):
    """Query Jira API to get all fields"""
    url = f"{domain}/rest/api/3/field"
    auth = HTTPBasicAuth(email, token)
    headers = {"Accept": "application/json"}
    
    print(f"Querying {url}...")
    response = requests.get(url, auth=auth, headers=headers)
    response.raise_for_status()
    
    return response.json()

def filter_custom_fields(all_fields):
    """Filter for custom fields that match our required field names"""
    custom_fields = {}
    
    for field in all_fields:
        if field.get('custom') and field.get('name'):
            field_name = field['name']
            field_id = field['id']
            field_type = field.get('schema', {}).get('custom', 'unknown')
            
            # Check if this field name is in our required list
            if field_name in REQUIRED_FIELDS:
                custom_fields[field_name] = {
                    'id': field_id,
                    'type': field_type
                }
                print(f"✓ Found: {field_name} → {field_id} ({field_type})")
    
    return custom_fields

def identify_field_categories(field_mapping):
    """Categorize fields by type"""
    text_fields = []
    label_fields = []
    date_fields = []
    datetime_fields = []
    unknown_fields = []
    
    for name, info in field_mapping.items():
        field_type = info['type']
        
        if 'labels' in field_type:
            label_fields.append(name)
        elif 'datepicker' in field_type:
            date_fields.append(name)
        elif 'datetime' in field_type:
            datetime_fields.append(name)
        elif 'textfield' in field_type:
            text_fields.append(name)
        else:
            unknown_fields.append(name)
    
    return {
        'text': text_fields,
        'labels': label_fields,
        'date': date_fields,
        'datetime': datetime_fields,
        'unknown': unknown_fields
    }

def main():
    print("=" * 80)
    print("CSTH Field ID Mapper")
    print("=" * 80)
    
    # Load credentials
    print("\n1. Loading credentials...")
    creds = load_credentials()
    domain = creds['JIRA_DOMAIN']
    email = creds['JIRA_EMAIL']
    token = creds['API_TOKEN']
    project_key = creds['PROJECT_KEY']
    print(f"   Domain: {domain}")
    print(f"   Project: {project_key}")
    
    # Get all fields
    print("\n2. Querying Jira API for all fields...")
    all_fields = get_all_fields(domain, email, token)
    print(f"   Total fields retrieved: {len(all_fields)}")
    
    # Filter for our required custom fields
    print("\n3. Filtering for required custom fields...")
    field_mapping = filter_custom_fields(all_fields)
    print(f"\n   Found {len(field_mapping)} out of {len(REQUIRED_FIELDS)} required fields")
    
    # Check for missing fields
    found_names = set(field_mapping.keys())
    required_names = set(REQUIRED_FIELDS)
    missing = required_names - found_names
    
    if missing:
        print("\n⚠ Missing fields:")
        for name in missing:
            print(f"   - {name}")
    
    # Categorize fields
    print("\n4. Categorizing fields by type...")
    categories = identify_field_categories(field_mapping)
    
    print("\n   Text fields:")
    for name in categories['text']:
        print(f"      - {name}")
    
    print("\n   Labels fields (send as arrays):")
    for name in categories['labels']:
        print(f"      - {name}")
    
    print("\n   Date fields (format: YYYY-MM-DD):")
    for name in categories['date']:
        print(f"      - {name}")
    
    print("\n   DateTime fields (format: YYYY-MM-DDTHH:MM:SS.000+0000):")
    for name in categories['datetime']:
        print(f"      - {name}")
    
    if categories['unknown']:
        print("\n   Unknown/Other fields:")
        for name in categories['unknown']:
            print(f"      - {name} ({field_mapping[name]['type']})")
    
    # Save to JSON
    output_file = 'CSTH_field_mapping.json'
    print(f"\n5. Saving field mapping to {output_file}...")
    
    output_data = {
        'field_mapping': field_mapping,
        'categories': categories,
        'project_key': project_key,
        'domain': domain
    }
    
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, indent=2, ensure_ascii=False)
    
    print(f"   ✓ Saved successfully")
    
    print("\n" + "=" * 80)
    print("Field mapping complete!")
    print("=" * 80)
    print(f"\nNext steps:")
    print(f"1. Review {output_file} to verify field mappings")
    print(f"2. Proceed with Phase 2: Create the main uploader script")

if __name__ == '__main__':
    main()
