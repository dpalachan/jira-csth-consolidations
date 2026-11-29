"""
CSTH Jira FSM Uploader
Imports FSM_Full_History data (merged with contractor/invoice) into CSTH Jira project

Based on CSTH_jira_issue_uploader.py with modifications:
- Reads from CSV (final_jira_import_data_clean.csv)
- Maps FSM columns to Jira fields
- Includes contractor/invoice enrichment fields
- Skips duplicates in the dataset
"""

import datetime
import json
import logging
import os
import sys
import pandas as pd
import PySimpleGUI as sg
import requests
from pathlib import Path
from requests.auth import HTTPBasicAuth
from logging.handlers import RotatingFileHandler

# Allow importing csth_common from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from csth_common import load_credentials

# Initialize counters
start_time = datetime.datetime.now()
today = start_time.strftime("%Y-%m-%d")
script_folder = Path(__file__).resolve().parent.parent
log_folder = script_folder / "Logs"
archive_folder = script_folder / "Archive"

created_count = 0
updated_count = 0
skipped_count = 0
duplicate_count = 0
error_count = 0
status_only_updates = 0
stage_progressions = 0
unknown_status_rows = []
errors = []
sap_locked_issues = []
dataset_duplicates_skipped = 0

# Create directories
os.makedirs(log_folder, exist_ok=True)
os.makedirs(archive_folder, exist_ok=True)

# Logging setup
log_filename = log_folder / f"csth_fsm_uploader_{start_time.strftime('%Y%m%d_%H%M%S')}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        RotatingFileHandler(log_filename, maxBytes=1_000_000, backupCount=5, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# GUI setup
layout = [
    [sg.Text('Επιλέξτε CSV αρχείο FSM για εισαγωγή στο CSTH:'), sg.Input(key='-FILE-'),
     sg.FileBrowse(file_types=(('CSV', '*.csv'),))],

    [sg.Push(),
     sg.Button('Εισαγωγή'),
     sg.Button('Exit'),
     sg.Push()],

    [sg.Push(), sg.ProgressBar(max_value=100, orientation='h', size=(52, 20), key='-PROG-'), sg.Push()],

    [sg.Push(), sg.Multiline(size=(80, 10), key='-LOG-', disabled=True, autoscroll=True), sg.Push()]
]

window = sg.Window('Consolidations Jira FSM Uploader - CSTH', layout, icon=None, finalize=True)


class PSGHandler(logging.Handler):
    """Custom logging handler for PySimpleGUI window"""
    def __init__(self, window, key):
        super().__init__()
        self.window = window
        self.key = key

    def emit(self, record):
        msg = self.format(record)
        self.window[self.key].print(msg, autoscroll=True)
        self.window.refresh()


# Add GUI handler to logger
gui_handler = PSGHandler(window, '-LOG-')
gui_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(gui_handler)

logger.info("CSTH Jira FSM Uploader started")


def load_field_mapping():
    """Load field mapping from CSTH_field_mapping.json"""
    mapping_file = script_folder / 'CSTH_field_mapping.json'
    with open(mapping_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
        return data.get('field_mapping', {})


def normalize_text(text):
    """Normalize text for comparison (remove whitespace, lowercase)"""
    if not text or text == '':
        return ''
    return str(text).strip().lower()


# Load credentials and field mapping
creds = load_credentials()
JIRA_DOMAIN = creds['JIRA_DOMAIN']
JIRA_EMAIL = creds['JIRA_EMAIL']
API_TOKEN = creds['API_TOKEN']
PROJECT_KEY = creds['PROJECT_KEY']

field_mapping = load_field_mapping()
logger.info(f"Domain: {JIRA_DOMAIN}")
logger.info(f"Project: {PROJECT_KEY}")
logger.info(f"Loaded {len(field_mapping)} custom field mappings")

# Session setup
session = requests.Session()
session.auth = (JIRA_EMAIL, API_TOKEN)
session.headers["Accept"] = "application/json"

# FSM Status to Jira Status mapping
FSM_TO_JIRA_STATUS = {
    'MANUAL': 'ΧΕΙΡ.ΠΡΟΓΡ/ΣΜΟΣ',
    'COMPLETED': 'ΟΛΟΚΛΗΡΩΣΗ',
    'CANCELED': 'ΑΚΥΡΩΣΗ',
    'DONE SAP': 'DONE SAP',
    'INCOMPLETED': 'ΜΗ ΟΛΟΚΛΗΡΩΣΗ',
    'ONSITE': 'ONSITE'
}

# Workflow transition cache
transition_cache = {}

# Administrative statuses (do not edit)
ADMINISTRATIVE_STATUSES = ['DONE SAP', 'ΕΠΙΜΕΤΡΗΣΗ', 'NO_SES']


def sanitize_label(value):
    """
    Sanitize label value for Jira
    Jira labels: no spaces, use underscores/hyphens
    """
    if not value or value == '':
        return ''
    
    # Convert to string and strip
    value = str(value).strip()
    
    # Replace spaces with underscores
    value = value.replace(' ', '_')
    
    # Remove special characters that Jira doesn't allow
    value = ''.join(c for c in value if c.isalnum() or c in ['_', '-', '.'])
    
    return value


def format_field_value(value, field_name):
    """
    Format a field value based on its Jira field type.
    Looks up field type from field_mapping.

    Labels:      ["label1", "label2"]  (sanitized, lowercase, no spaces)
    Select:      {"value": "Option"}    (single value, exact text match)
    Multiselect: [{"value": "Opt1"}, {"value": "Opt2"}]  (exact text match)
    """
    print(f"[DEBUG format_field_value] field_name={field_name}, raw_value={value!r}")
    if field_name not in field_mapping:
        print(f"[DEBUG format_field_value] field_name not in field_mapping, returning raw value")
        return value

    field_type = field_mapping[field_name]['type']
    type_key = field_type.split(':')[-1] if ':' in field_type else field_type
    print(f"[DEBUG format_field_value] detected type_key={type_key}")

    if not value or value == '':
        result = [] if type_key in ['labels', 'multiselect'] else None
        print(f"[DEBUG format_field_value] empty value -> returning {result}")
        return result

    # Split by semicolon if multiple values
    values = [v.strip() for v in str(value).split(';') if v.strip()]

    if type_key == 'labels':
        result = [sanitize_label(v) for v in values if sanitize_label(v)]
        print(f"[DEBUG format_field_value] labels -> {result}")
        return result
    elif type_key == 'multiselect':
        result = [{"value": v} for v in values]
        print(f"[DEBUG format_field_value] multiselect -> {result}")
        return result
    elif type_key == 'select':
        # Single value only — take first if multiple provided
        result = {"value": values[0]} if values else None
        print(f"[DEBUG format_field_value] select -> {result}")
        return result
    else:
        print(f"[DEBUG format_field_value] unknown type -> returning raw {value!r}")
        return value


def parse_excel_date(date_str, field_type):
    """
    Parse Excel ISO datetime to Jira format
    Input: 2026-04-01T07:48:05.0370000
    Output for datetime: 2026-04-01T07:48:05.000+0000
    """
    if not date_str or date_str == '':
        return None
    
    try:
        # Parse the ISO datetime string
        if 'T' in date_str:
            date_part, time_part = date_str.split('T')
            # Remove extra precision
            time_part = time_part.split('.')[0] if '.' in time_part else time_part
            
            if field_type == 'datetime':
                return f"{date_part}T{time_part}.000+0000"
            else:  # date only
                return date_part
        else:
            # Just a date
            return date_str
    except Exception as e:
        logger.warning(f"Error parsing date '{date_str}': {e}")
        return None


def concat_coordinates(lat, lon):
    """
    Concatenate latitude and longitude for Google Maps compatibility
    """
    if not lat or not lon or lat == '' or lon == '':
        return ''
    return f"{lat} {lon}"


def get_workflow_transitions():
    """Query Jira API to get all available transitions"""
    global transition_cache
    
    jql = f'project = {PROJECT_KEY} ORDER BY created DESC'
    params = {'jql': jql, 'maxResults': 1, 'fields': 'key'}
    
    try:
        response = requests.get(
            f"{JIRA_DOMAIN}/rest/api/3/search/jql",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json"},
            params=params
        )
        response.raise_for_status()
        issues = response.json().get('issues', [])
        
        if not issues:
            logger.warning("No issues found to query transitions")
            return
        
        issue_key = issues[0]['key']
        
        # Get transitions
        trans_response = requests.get(
            f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json"}
        )
        trans_response.raise_for_status()
        
        transitions = trans_response.json().get('transitions', [])
        for trans in transitions:
            status_name = trans['to']['name']
            trans_id = trans['id']
            transition_cache[status_name] = trans_id
        
        logger.info(f"Cached {len(transition_cache)} workflow transitions")
        
    except Exception as e:
        logger.error(f"Error loading workflow transitions: {e}")


def get_available_transitions(issue_key):
    """Get available transitions for a specific issue (current state)"""
    try:
        response = requests.get(
            f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        
        transitions = {}
        for trans in response.json().get('transitions', []):
            status_name = trans['to']['name']
            trans_id = trans['id']
            transitions[status_name] = trans_id
        
        return transitions
        
    except Exception as e:
        logger.error(f"Error getting transitions for {issue_key}: {e}")
        return {}


def transition_issue_status(issue_key, target_status):
    """
    Transition an issue to target status
    Dynamically handles multi-step workflow for DONE SAP based on current state
    """
    # Special handling for DONE SAP - may require multi-step transition
    if target_status == "DONE SAP":
        try:
            # Get current available transitions
            available = get_available_transitions(issue_key)
            
            # Path to DONE SAP: try direct first, then multi-step
            if "DONE SAP" in available:
                # Direct transition available
                payload = {"transition": {"id": available["DONE SAP"]}}
                response = requests.post(
                    f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
                    auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    json=payload
                )
                response.raise_for_status()
                return True
            
            # Multi-step path: need to go through intermediate states
            # Path: Current → ΟΛΟΚΛΗΡΩΣΗ → ΕΠΙΜΕΤΡΗΣΗ → DONE SAP
            
            # Step 1: Try to reach ΟΛΟΚΛΗΡΩΣΗ first (if not already there)
            if "ΟΛΟΚΛΗΡΩΣΗ" in available:
                payload = {"transition": {"id": available["ΟΛΟΚΛΗΡΩΣΗ"]}}
                response = requests.post(
                    f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
                    auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    json=payload
                )
                response.raise_for_status()
                logger.debug(f"   Step 1: Transitioned {issue_key} to ΟΛΟΚΛΗΡΩΣΗ")
                
                # Get new available transitions after moving to ΟΛΟΚΛΗΡΩΣΗ
                available = get_available_transitions(issue_key)
            
            # Step 2: Transition to ΕΠΙΜΕΤΡΗΣΗ
            if "ΕΠΙΜΕΤΡΗΣΗ" not in available:
                logger.error(f"Cannot reach DONE SAP - ΕΠΙΜΕΤΡΗΣΗ not available from current state")
                return False
            
            payload = {"transition": {"id": available["ΕΠΙΜΕΤΡΗΣΗ"]}}
            response = requests.post(
                f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
                auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                json=payload
            )
            response.raise_for_status()
            logger.debug(f"   Step 2: Transitioned {issue_key} to ΕΠΙΜΕΤΡΗΣΗ")
            
            # Get new available transitions after moving to ΕΠΙΜΕΤΡΗΣΗ
            available = get_available_transitions(issue_key)
            
            # Step 3: Transition to DONE SAP
            if "DONE SAP" not in available:
                logger.error(f"Cannot transition to DONE SAP - not available from ΕΠΙΜΕΤΡΗΣΗ")
                return False
            
            payload = {"transition": {"id": available["DONE SAP"]}}
            response = requests.post(
                f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
                auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                json=payload
            )
            response.raise_for_status()
            logger.debug(f"   Step 3: Transitioned {issue_key} to DONE SAP")
            return True
            
        except Exception as e:
            logger.error(f"Error in multi-step transition {issue_key} to DONE SAP: {e}")
            return False
    
    # Standard transition for other statuses
    try:
        # Get current available transitions
        available = get_available_transitions(issue_key)
        
        if target_status not in available:
            logger.error(f"No transition found for status: '{target_status}' from current state")
            return False
        
        transition_id = available[target_status]
        payload = {"transition": {"id": transition_id}}
        response = requests.post(
            f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/transitions",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json=payload
        )
        response.raise_for_status()
        return True
        
    except Exception as e:
        logger.error(f"Error transitioning {issue_key} to {target_status}: {e}")
        return False


def find_existing_issue(sr_id):
    """
    Search for existing Jira issue by SR ID
    Returns: (issue_key, current_status, current_work_type, id_ergasias)
    """
    work_type_field_id = field_mapping.get('Τύπος εργασίας', {}).get('id', 'customfield_10077')
    id_ergasias_field_id = field_mapping.get('ID Εργασίας', {}).get('id', 'customfield_10839')
    
    jql_query = f'project = {PROJECT_KEY} AND summary ~ "{sr_id}"'
    params = {
        "jql": jql_query,
        "maxResults": 1,
        "fields": f"key,status,{work_type_field_id},{id_ergasias_field_id}"
    }
    
    try:
        response = requests.get(
            f"{JIRA_DOMAIN}/rest/api/3/search/jql",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json"},
            params=params
        )
        response.raise_for_status()
        issues = response.json().get("issues", [])
        
        if not issues:
            return None, None, None, None
        
        issue = issues[0]
        issue_key = issue['key']
        current_status = issue['fields']['status']['name']
        
        current_work_type = issue['fields'].get(work_type_field_id, [])
        print(f"[DEBUG find_existing_issue] raw current_work_type={current_work_type!r}, type={type(current_work_type)}")
        if isinstance(current_work_type, dict):
            # Select field format: {"value": "...", "id": "..."}
            current_work_type = current_work_type.get('value')
        elif isinstance(current_work_type, list) and len(current_work_type) > 0:
            # Old labels format: ["value"]
            current_work_type = current_work_type[0]
        else:
            current_work_type = None
        print(f"[DEBUG find_existing_issue] extracted current_work_type={current_work_type!r}")
        
        id_ergasias = issue['fields'].get(id_ergasias_field_id, '')
        
        return issue_key, current_status, current_work_type, id_ergasias
        
    except Exception as e:
        logger.error(f"Error searching for issue {sr_id}: {e}")
        return None, None, None, None


def determine_action(sr_id, id_ergasias, work_type, fsm_status):
    """
    Determine if we should CREATE, UPDATE, or SKIP
    Returns: (action, issue_key, reason)
    """
    issue_key, current_status, current_work_type, current_id_ergasias = find_existing_issue(sr_id)
    
    if not issue_key:
        return "CREATE", None, "New issue"
    
    # Check if in administrative workflow - allow field updates but no status changes
    if current_status in ADMINISTRATIVE_STATUSES:
        # Update custom fields only, don't touch workflow status
        return "UPDATE", issue_key, "admin_fields_only"
    
    print(f"[DEBUG determine_action] current_id_ergasias={current_id_ergasias!r}, new_id_ergasias={id_ergasias!r}")
    print(f"[DEBUG determine_action] current_work_type={current_work_type!r}, new_work_type={work_type!r}")
    print(f"[DEBUG determine_action] current_status={current_status!r}, fsm_status={fsm_status!r}")
    
    # Check if exact duplicate
    id_match = normalize_text(current_id_ergasias) == normalize_text(id_ergasias)
    wt_match = normalize_text(current_work_type) == normalize_text(work_type)
    print(f"[DEBUG determine_action] id_match={id_match}, wt_match={wt_match}")
    
    if id_match and wt_match:
        jira_target_status = FSM_TO_JIRA_STATUS.get(fsm_status)
        print(f"[DEBUG determine_action] exact duplicate -> jira_target_status={jira_target_status}")
        if current_status != jira_target_status:
            print(f"[DEBUG determine_action] returning status_only")
            return "UPDATE", issue_key, "status_only"
        else:
            print(f"[DEBUG determine_action] returning SKIP duplicate")
            return "SKIP", issue_key, "duplicate - already up to date"
    
    # Different work type = stage progression
    if normalize_text(current_work_type) != normalize_text(work_type):
        print(f"[DEBUG determine_action] returning stage_progression")
        return "UPDATE", issue_key, "stage_progression"
    
    print(f"[DEBUG determine_action] returning update_fields")
    return "UPDATE", issue_key, "update_fields"
    
    return "UPDATE", issue_key, "update_fields"


def build_issue_payload(row):
    """Build Jira issue payload from CSV row"""
    payload = {
        "fields": {
            "project": {"key": PROJECT_KEY},
            "summary": row['SR ID'],
            "issuetype": {"name": "Task"},
            "priority": {"name": "Medium"}
        }
    }
    
    # FSM fields mapping
    custom_field_map = {
        "ID Εργασίας": row.get('ID Εργασίας', ''),
        "SR ID": row['SR ID'],
        "Ημερομηνία Δημιουργίας FSM": parse_excel_date(row.get('Ημερομηνία Δημιουργίας', ''), 'datetime'),
        "Τύπος εργασίας": format_field_value(row.get('Τύπος εργασίας', ''), 'Τύπος εργασίας'),
        "Τεχνικό Τμήμα": row.get('Τεχνικό Τμήμα', ''),
        "Όνομα": row.get('Όνομα', ''),
        "Επώνυμο": row.get('Επώνυμο', ''),
        "Κατάσταση": format_field_value(row.get('Κατάσταση', ''), 'Κατάσταση'),
        "ΤΤΛΠ": row.get('Τ.Τ.Λ.Π.', ''),
        "Διεύθυνση πελάτη": row.get('Διεύθυνση πελάτη', ''),
        "Ημερομηνία Ολοκλήρωσης": parse_excel_date(row.get('Ημερομηνία Ολοκλήρωσης', ''), 'datetime'),
        "Γεωγραφικό Πλατος-Μήκος": concat_coordinates(
            row.get('Γεωγραφικό Πλάτος', ''),
            row.get('Γεωγραφικό Μήκος', '')
        ),
        "Έγκριση Εργασίας": row.get('Έγκριση Εργασίας', ''),
        "Κατηγορία Αιτήματος": format_field_value(row.get('Κατηγορία Αιτήματος', ''), 'Κατηγορία Αιτήματος'),
        "ΑΚ": format_field_value(row.get('A/K', ''), 'ΑΚ'),
        # Enrichment fields
        "Εργολάβος Χωμ.": format_field_value(row.get('Εργολάβος_Χωμ', ''), 'Εργολάβος Χωμ.'),
        "Εργολάβος Δικ.": format_field_value(row.get('Εργολάβος_Δικ', ''), 'Εργολάβος Δικ.'),
        "Εργολάβος Εναέρια": format_field_value(row.get('Εργολάβος_Εναέρια', ''), 'Εργολάβος Εναέρια'),
        "Αριθμός Λογαριασμού": format_field_value(row.get('Αριθμός_Λογαριασμού', ''), 'Αριθμός Λογαριασμού'),
        "Περιοχή": format_field_value(row.get('Region', ''), 'Περιοχή')
    }

    # Add fields to payload
    for field_name, field_value in custom_field_map.items():
        if field_name in field_mapping:
            field_id = field_mapping[field_name]['id']
            if field_value is not None and field_value != '' and field_value != []:
                payload['fields'][field_id] = field_value

    # Add comment if present
    comment_text = row.get('Comment', '')
    if comment_text and comment_text.strip():
        payload['comment'] = comment_text.strip()
    
    return payload


def create_issue(row):
    """Create new Jira issue from CSV row"""
    global created_count, error_count, errors
    
    sr_id = row['SR ID']
    fsm_status = row.get('Κατάσταση', '')
    
    # Validate FSM status
    if fsm_status not in FSM_TO_JIRA_STATUS:
        error_count += 1
        error_msg = f"{sr_id}: Unknown FSM status '{fsm_status}'"
        errors.append(error_msg)
        unknown_status_rows.append((sr_id, fsm_status))
        logger.error(f"   ❌ {error_msg}")
        return None
    
    try:
        payload = build_issue_payload(row)
        comment = payload.pop('comment', None)
        
        response = requests.post(
            f"{JIRA_DOMAIN}/rest/api/3/issue",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json=payload
        )
        response.raise_for_status()
        
        issue_key = response.json().get('key', 'unknown')
        
        # Add comment if present
        if comment:
            try:
                comment_payload = {"body": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": comment}]}]}}
                requests.post(
                    f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/comment",
                    auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    json=comment_payload
                )
            except Exception as e:
                logger.warning(f"   ⚠️  Created {issue_key} but failed to add comment: {e}")
        
        # Transition to correct status
        jira_status = FSM_TO_JIRA_STATUS[fsm_status]
        if transition_issue_status(issue_key, jira_status):
            created_count += 1
            logger.info(f"   ✅ Created: {issue_key} (Status: {jira_status})")
            return issue_key
        else:
            logger.warning(f"   ⚠️  Created {issue_key} but failed to set status to {jira_status}")
            created_count += 1
            return issue_key
            
    except Exception as e:
        error_count += 1
        error_msg = f"{sr_id}: CREATE ERROR - {e}"
        errors.append(error_msg)
        logger.error(f"   ❌ {error_msg}")
        return None


def update_issue(issue_key, row, update_type="status_only"):
    """Update existing Jira issue"""
    global updated_count, status_only_updates, stage_progressions, error_count, errors
    
    sr_id = row['SR ID']
    fsm_status = row.get('Κατάσταση', '')
    
    # Validate FSM status
    if fsm_status not in FSM_TO_JIRA_STATUS:
        error_count += 1
        error_msg = f"{sr_id}: Unknown FSM status '{fsm_status}'"
        errors.append(error_msg)
        unknown_status_rows.append((sr_id, fsm_status))
        logger.error(f"   ❌ {error_msg}")
        return False
    
    try:
        update_payload = {"fields": {}}
        
        # Always update enrichment fields and key FSM fields
        custom_field_map = {
            "ID Εργασίας": row.get('ID Εργασίας', ''),
            "Ημερομηνία Δημιουργίας FSM": parse_excel_date(row.get('Ημερομηνία Δημιουργίας', ''), 'datetime'),
            "Όνομα": row.get('Όνομα', ''),
            "Επώνυμο": row.get('Επώνυμο', ''),
            "Κατάσταση": format_field_value(row.get('Κατάσταση', ''), 'Κατάσταση'),
            "Τύπος εργασίας": format_field_value(row.get('Τύπος εργασίας', ''), 'Τύπος εργασίας'),
            "ΤΤΛΠ": row.get('Τ.Τ.Λ.Π.', ''),
            "Διεύθυνση πελάτη": row.get('Διεύθυνση πελάτη', ''),
            "Ημερομηνία Ολοκλήρωσης": parse_excel_date(row.get('Ημερομηνία Ολοκλήρωσης', ''), 'datetime'),
            "Γεωγραφικό Πλατος-Μήκος": concat_coordinates(
                row.get('Γεωγραφικό Πλάτος', ''),
                row.get('Γεωγραφικό Μήκος', '')
            ),
            "Έγκριση Εργασίας": row.get('Έγκριση Εργασίας', ''),
            "Κατηγορία Αιτήματος": format_field_value(row.get('Κατηγορία Αιτήματος', ''), 'Κατηγορία Αιτήματος'),
            "ΑΚ": format_field_value(row.get('A/K', ''), 'ΑΚ'),
            # Enrichment fields
            "Εργολάβος Χωμ.": format_field_value(row.get('Εργολάβος_Χωμ', ''), 'Εργολάβος Χωμ.'),
            "Εργολάβος Δικ.": format_field_value(row.get('Εργολάβος_Δικ', ''), 'Εργολάβος Δικ.'),
            "Εργολάβος Εναέρια": format_field_value(row.get('Εργολάβος_Εναέρια', ''), 'Εργολάβος Εναέρια'),
            "Αριθμός Λογαριασμού": format_field_value(row.get('Αριθμός_Λογαριασμού', ''), 'Αριθμός Λογαριασμού'),
            "Περιοχή": format_field_value(row.get('Region', ''), 'Περιοχή')
        }

        print(f"[DEBUG update_issue] update_type={update_type}")
        print(f"[DEBUG update_issue] custom_field_map keys={list(custom_field_map.keys())}")
        
        # Add fields to payload
        for field_name, field_value in custom_field_map.items():
            if field_name in field_mapping:
                field_id = field_mapping[field_name]['id']
                if field_value is not None and field_value != '' and field_value != []:
                    update_payload['fields'][field_id] = field_value
        
        print(f"[DEBUG update_issue] final update_payload fields={update_payload['fields']}")
        
        # Update issue
        if update_payload['fields']:
            response = requests.put(
                f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}",
                auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                json=update_payload
            )
            response.raise_for_status()
        
        # Add comment if present
        comment_text = row.get('Comment', '')
        if comment_text and comment_text.strip():
            try:
                comment_payload = {"body": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": comment_text.strip()}]}]}}
                requests.post(
                    f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}/comment",
                    auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    json=comment_payload
                )
            except Exception as e:
                logger.warning(f"   ⚠️  Updated {issue_key} but failed to add comment: {e}")
        
        # Transition status (skip for admin_fields_only)
        if update_type != "admin_fields_only":
            jira_status = FSM_TO_JIRA_STATUS[fsm_status]
            transition_issue_status(issue_key, jira_status)
        
        # Update counters
        updated_count += 1
        if update_type == "admin_fields_only":
            logger.info(f"   🔄 Updated: {issue_key} (Fields only - status locked)")
        elif update_type == "status_only":
            status_only_updates += 1
            jira_status = FSM_TO_JIRA_STATUS[fsm_status]
            logger.info(f"   🔄 Updated: {issue_key} (Status → {jira_status})")
        elif update_type == "stage_progression":
            stage_progressions += 1
            work_type = row.get('Τύπος εργασίας', '')
            jira_status = FSM_TO_JIRA_STATUS[fsm_status]
            logger.info(f"   🔄 Updated: {issue_key} (Stage → {work_type}, Status → {jira_status})")
        else:
            jira_status = FSM_TO_JIRA_STATUS[fsm_status]
            logger.info(f"   🔄 Updated: {issue_key} (Fields + Status → {jira_status})")
        
        return True
        
    except Exception as e:
        error_count += 1
        error_msg = f"{sr_id}: UPDATE ERROR - {e}"
        errors.append(error_msg)
        logger.error(f"   ❌ {error_msg}")
        return False


def read_csv(file_path):
    """Read CSV file and validate columns"""
    logger.info(f"Reading CSV: {file_path}")
    
    df = pd.read_csv(file_path, dtype=str, keep_default_na=False)
    
    # Check for required columns
    required_cols = ['SR ID', 'ID Εργασίας', 'Τύπος εργασίας', 'Κατάσταση']
    missing_cols = [col for col in required_cols if col not in df.columns]
    
    if missing_cols:
        logger.error(f"Missing columns in CSV: {missing_cols}")
        raise ValueError(f"Missing required columns: {missing_cols}")
    
    logger.info(f"Read {len(df)} rows from CSV")
    logger.info(f"Columns: {len(df.columns)}")
    
    # Check for duplicate SRs in dataset
    duplicate_mask = df.duplicated(subset=['SR ID'], keep='first')
    duplicate_count = duplicate_mask.sum()
    
    if duplicate_count > 0:
        logger.warning(f"⚠️  Found {duplicate_count} duplicate SRs in dataset - will skip them")
        df = df[~duplicate_mask]
        logger.info(f"After removing duplicates: {len(df)} rows")
        global dataset_duplicates_skipped
        dataset_duplicates_skipped = duplicate_count
    
    return df


def upload_issues(df, progress_bar):
    """Process issues - create or update based on logic"""
    global created_count, updated_count, skipped_count, duplicate_count
    global error_count, errors, sap_locked_issues
    
    total_rows = len(df)
    logger.info(f"Starting processing of {total_rows} records...")
    
    for idx, row in df.iterrows():
        # Update progress
        progress = int((idx / total_rows) * 100)
        progress_bar.update(progress)
        window.refresh()
        
        sr_id = row['SR ID']
        id_ergasias = row.get('ID Εργασίας', '')
        work_type = row.get('Τύπος εργασίας', '')
        fsm_status = row.get('Κατάσταση', '')
        
        logger.info(f"Processing [{idx+1}/{total_rows}]: {sr_id} ({work_type})")
        
        # Determine action
        action, issue_key, reason = determine_action(sr_id, id_ergasias, work_type, fsm_status)
        
        if action == "SKIP":
            skipped_count += 1
            if "locked for SAP payment workflow" in reason:
                sap_locked_issues.append((sr_id, issue_key))
                logger.warning(f"   ⚠️  Skipped: {issue_key} - {reason}")
            elif "duplicate" in reason:
                duplicate_count += 1
                logger.info(f"   ⏭️  Skipped: {reason}")
            else:
                logger.info(f"   ⏭️  Skipped: {reason}")
        
        elif action == "CREATE":
            create_issue(row)
        
        elif action == "UPDATE":
            update_issue(issue_key, row, update_type=reason)
    
    # Final progress
    progress_bar.update(100)
    window.refresh()


def generate_report():
    """Generate final report"""
    total = created_count + updated_count + skipped_count + duplicate_count
    
    report = f"""
{'='*80}
Εισαγωγή FSM στο Jira ολοκληρώθηκε
{'='*80}

Σύνολο εγγραφών: {total}

Dataset:
  📊 Διπλότυπα στο CSV (παραλείφθηκαν): {dataset_duplicates_skipped}

Νέα:
  ✅ Δημιουργήθηκαν: {created_count}

Υπάρχοντα:
  🔄 Ενημερώθηκαν: {updated_count}
     - Αλλαγή κατάστασης μόνο: {status_only_updates}
     - Προώθηση workflow (stage): {stage_progressions}
  ⏭️  Παραλείφθηκαν (σε SAP workflow): {len(sap_locked_issues)}
  ⏭️  Διπλότυπα (ήδη ενημερωμένα): {duplicate_count}

Σφάλματα:
  ❌ Αποτυχίες: {error_count}

"""
    
    if sap_locked_issues:
        report += f"\n⚠️  Issues που δεν ενημερώθηκαν (σε SAP payment workflow):\n"
        for sr_id, issue_key in sap_locked_issues[:10]:
            report += f"  - {sr_id} ({issue_key})\n"
        if len(sap_locked_issues) > 10:
            report += f"  ... και {len(sap_locked_issues) - 10} ακόμα\n"
    
    if unknown_status_rows:
        report += f"\n⚠️  Άγνωστες τιμές κατάστασης FSM:\n"
        for sr_id, status in unknown_status_rows[:10]:
            report += f"  - {sr_id}: '{status}'\n"
        if len(unknown_status_rows) > 10:
            report += f"  ... και {len(unknown_status_rows) - 10} ακόμα\n"
    
    if errors:
        report += f"\nΓενικά σφάλματα ({len(errors)}):\n"
        for error in errors[:20]:
            report += f"  - {error}\n"
        if len(errors) > 20:
            report += f"  ... και {len(errors) - 20} ακόμα\n"
    
    report += f"\nΑρχείο καταγραφής: {log_filename}\n"
    report += "=" * 80
    
    return report


# Load workflow transitions
logger.info("Loading workflow transitions...")
get_workflow_transitions()

# Main event loop
logger.info("Ready to process FSM CSV files")

while True:
    event, values = window.read()
    
    if event in (sg.WIN_CLOSED, 'Exit'):
        break
    
    if event == 'Εισαγωγή':
        file_path = values['-FILE-']
        
        if not file_path:
            sg.popup_error('Παρακαλώ επιλέξτε αρχείο CSV')
            continue
        
        if not os.path.exists(file_path):
            sg.popup_error('Το αρχείο δεν υπάρχει')
            continue
        
        # Reset counters
        created_count = 0
        updated_count = 0
        skipped_count = 0
        duplicate_count = 0
        error_count = 0
        status_only_updates = 0
        stage_progressions = 0
        unknown_status_rows = []
        errors = []
        sap_locked_issues = []
        dataset_duplicates_skipped = 0
        
        # Clear log window
        window['-LOG-'].update('')
        window['-PROG-'].update(0)
        
        try:
            # Read CSV
            df = read_csv(file_path)
            
            # Upload issues
            upload_issues(df, window['-PROG-'])
            
            # Generate and show report
            report = generate_report()
            logger.info(report)
            
            sg.popup_scrolled(report, title='Αποτελέσματα Εισαγωγής FSM', size=(80, 20))
            
        except Exception as e:
            error_msg = f"Σφάλμα: {str(e)}"
            logger.error(error_msg)
            sg.popup_error(error_msg)

window.close()
