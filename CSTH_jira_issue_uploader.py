"""
CSTH Jira Issue Uploader
Imports consolidations work records from Excel into CSTH Jira project
"""

import datetime
import json
import logging
import os
from openpyxl import load_workbook
import PySimpleGUI as sg
import requests
import shutil
from pathlib import Path
from requests.auth import HTTPBasicAuth
from logging.handlers import RotatingFileHandler

from csth_common import load_credentials

# Initialize counters
start_time = datetime.datetime.now()
today = start_time.strftime("%Y-%m-%d")
script_folder = Path(__file__).parent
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

# Create directories
os.makedirs(log_folder, exist_ok=True)
os.makedirs(archive_folder, exist_ok=True)

# Logging setup
log_filename = log_folder / f"csth_uploader_{start_time.strftime('%Y%m%d_%H%M%S')}.log"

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
    [sg.Text('Επιλέξτε αρχείο Excel για εισαγωγή στο CSTH:'), sg.Input(key='-FILE-'),
     sg.FileBrowse(file_types=(('Excel', '*.xlsx *.xls'),))],

    [sg.Push(),
     sg.Button('Εισαγωγή'),
     sg.Button('Exit'),
     sg.Push()],

    [sg.Push(), sg.ProgressBar(max_value=100, orientation='h', size=(52, 20), key='-PROG-'), sg.Push()],

    [sg.Push(), sg.Multiline(size=(80, 10), key='-LOG-', disabled=True, autoscroll=True), sg.Push()]
]

window = sg.Window('Consolidations Jira Uploader - CSTH', layout, icon=None, finalize=True)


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

logger.info("CSTH Jira Uploader started")


def load_field_mapping():
    """Load field mapping from JSON file"""
    mapping_file = script_folder / 'CSTH_field_mapping.json'
    with open(mapping_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data['field_mapping']


# Load credentials and field mapping
logger.info("Loading credentials and field mapping...")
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
    'CANCELED': 'ΑΚΥΡΩΣΗ'
}

# Workflow transition cache (populated at startup)
transition_cache = {}

# Administrative statuses - tasks in SAP payment workflow (do not edit)
ADMINISTRATIVE_STATUSES = ['DONE SAP', 'ΕΠΙΜΕΤΡΗΣΗ', 'NO_SES']

# Work type workflow stages for copper excavation workflow
# Higher stage = later in workflow. Transitions only allowed to equal or higher stages.
WORKFLOW_STAGES = {
    'εκσκαφη_χαλκου': 1,
    'αποκατασταση_βλαβης_χαλκινου_καλωδιου': 2,
    'επαναφορα_επιφανειας_χαλκου': 3,
}


def is_valid_work_type_transition(current_work_type, new_work_type):
    """
    Check if a work type transition is valid.
    Only forward progression is allowed within defined workflows.
    """
    # Sanitize both values (like we do before writing to Jira) so that
    # a Jira-stored value and a raw Excel value can be compared.
    current = sanitize_label(current_work_type).lower() if current_work_type else ''
    new = sanitize_label(new_work_type).lower() if new_work_type else ''

    # If either is empty, allow the transition
    if not current or not new:
        return True

    # If both are the same, it's not a transition
    if current == new:
        return True

    current_stage = WORKFLOW_STAGES.get(current)
    new_stage = WORKFLOW_STAGES.get(new)

    # If both work types are in a defined workflow, require forward progression
    if current_stage is not None and new_stage is not None:
        return new_stage >= current_stage

    # If at least one is not in a defined workflow, allow the transition
    return True


def parse_excel_date(date_str, field_type):
    """
    Parse Excel ISO datetime to Jira format
    Input: 2026-04-01T07:48:05.0370000
    Output for datetime: 2026-04-01T07:48:05.000+0000
    """
    if not date_str or date_str == '':
        return None
    
    # Handle datetime objects returned by openpyxl
    if isinstance(date_str, (datetime.datetime, datetime.date)):
        if isinstance(date_str, datetime.datetime):
            return date_str.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
        return f"{date_str.strftime('%Y-%m-%d')}T00:00:00.000+0000"
    
    try:
        # Parse the ISO datetime string
        # Remove extra precision beyond milliseconds
        if 'T' in date_str:
            date_part, time_part = date_str.split('T')
            # Take only up to seconds, ignore microseconds
            time_part = time_part.split('.')[0] if '.' in time_part else time_part
            # Format for Jira datetime: YYYY-MM-DDTHH:MM:SS.000+0000
            return f"{date_part}T{time_part}.000+0000"
        else:
            # If no time component, just use date
            return f"{date_str}T00:00:00.000+0000"
    except Exception as e:
        logger.warning(f"Error parsing date '{date_str}': {e}")
        return None


def sanitize_label(value):
    """
    Sanitize label value by removing spaces and special characters
    Jira labels cannot contain spaces, parentheses, or special chars
    Examples:
      'ΕΚΣΚΑΦΗ (ΧΑΛΚΟΥ)' -> 'ΕΚΣΚΑΦΗ_ΧΑΛΚΟΥ'
      'A/K' -> 'A_K'
    """
    if not value or value == '':
        return ''
    # Replace spaces and common separators with underscore
    sanitized = value.replace(' ', '_').replace('(', '').replace(')', '').replace('/', '_')
    # Remove any other special characters that Jira doesn't allow
    sanitized = ''.join(c for c in sanitized if c.isalnum() or c in ['_', '-'])
    return sanitized


def normalize_text(text):
    """
    Normalize text for comparison by removing whitespace and converting to lowercase
    Helps prevent duplicates from case/whitespace variations
    """
    if text is None or text == '':
        return ""
    return str(text).strip().lower()


def format_field_value(value, field_name):
    """
    Format a field value based on its Jira field type.
    Looks up field type from field_mapping.

    Labels:      ["label1", "label2"]  (sanitized, lowercase, no spaces)
    Select:      {"value": "Option"}    (single value, exact text match)
    Multiselect: [{"value": "Opt1"}, {"value": "Opt2"}]  (exact text match)
    """
    if field_name not in field_mapping:
        return value

    field_type = field_mapping[field_name]['type']
    type_key = field_type.split(':')[-1] if ':' in field_type else field_type

    if not value or value == '':
        return [] if type_key in ['labels', 'multiselect'] else None

    # Split by semicolon if multiple values
    values = [v.strip() for v in str(value).split(';') if v.strip()]

    if type_key == 'labels':
        return [sanitize_label(v) for v in values if sanitize_label(v)]
    elif type_key == 'multiselect':
        return [{"value": sanitize_label(v)} for v in values if sanitize_label(v)]
    elif type_key == 'select':
        # Single value only — take first if multiple provided
        sanitized = [sanitize_label(v) for v in values if sanitize_label(v)]
        return {"value": sanitized[0]} if sanitized else None
    else:
        return value


def concat_coordinates(lat, lon):
    """
    Concatenate latitude and longitude for Google Maps compatibility
    Input: lat="40.7621260000", lon="22.4913580000"
    Output: "40.7621260000 22.4913580000"
    """
    if not lat or not lon or lat == '' or lon == '':
        return ''
    return f"{lat} {lon}"


def get_workflow_transitions():
    """
    Query Jira API to get all available transitions and cache them
    Returns dict mapping status_name -> transition_id
    """
    global transition_cache
    
    # Create a dummy search to find any issue to get transitions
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
            logger.warning("No issues found to query transitions. Transition cache will be empty.")
            return
        
        issue_key = issues[0]['key']
        
        # Get transitions for this issue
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
        
        logger.info(f"Cached {len(transition_cache)} workflow transitions:")
        for status_name in transition_cache.keys():
            logger.info(f"  - '{status_name}'")
        
    except Exception as e:
        logger.error(f"Error loading workflow transitions: {e}")


def transition_issue_status(issue_key, target_status):
    """
    Transition an issue to target status
    Returns True if successful, False otherwise
    """
    if target_status not in transition_cache:
        logger.error(f"No transition found for status: '{target_status}'")
        logger.error(f"Available transitions: {list(transition_cache.keys())}")
        return False
    
    transition_id = transition_cache[target_status]
    
    try:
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
    Returns: (issue_key, current_status, current_work_type, id_ergasias) or (None, None, None, None)
    """
    # Get field IDs
    work_type_field_id = field_mapping.get('Τύπος εργασίας', {}).get('id', 'customfield_10982')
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
        
        work_type_field = field_mapping.get('Τύπος εργασίας', {}).get('id', 'customfield_10982')
        current_work_type = issue['fields'].get(work_type_field, [])
        if isinstance(current_work_type, dict):
            # Select field format: {"value": "...", "id": "..."}
            current_work_type = current_work_type.get('value')
        elif isinstance(current_work_type, list) and len(current_work_type) > 0:
            # Old labels format: ["value"]
            current_work_type = current_work_type[0]
        else:
            current_work_type = None
        
        id_ergasias_field = field_mapping.get('ID Εργασίας', {}).get('id', 'customfield_10839')
        id_ergasias = issue['fields'].get(id_ergasias_field, '')
        
        return issue_key, current_status, current_work_type, id_ergasias
        
    except Exception as e:
        logger.error(f"Error searching for issue {sr_id}: {e}")
        return None, None, None, None


def determine_action(sr_id, id_ergasias, work_type, fsm_status):
    """
    Determine if we should CREATE, UPDATE, or SKIP
    Returns: (action, issue_key, reason)
    """
    # Find existing issue
    issue_key, current_status, current_work_type, current_id_ergasias = find_existing_issue(sr_id)
    
    # If not found, create new
    if not issue_key:
        return "CREATE", None, "New issue"
    
    # Check if in administrative workflow (DONE SAP, ΕΠΙΜΕΤΡΗΣΗ, NO_SES)
    if current_status in ADMINISTRATIVE_STATUSES:
        return "SKIP", issue_key, f"{current_status} - locked for SAP payment workflow"
    
    # Check if exact duplicate (same ID Εργασίας + Work Type)
    # Use normalization for IDs, but label-sanitization for work type so that
    # Jira-stored values (e.g. "ΕΠΑΝΑΦΟΡΑ_ΕΠΙΦΑΝΕΙΑΣ_ΧΑΛΚΟΥ") match raw Excel values
    # (e.g. "ΕΠΑΝΑΦΟΡΑ ΕΠΙΦΑΝΕΙΑΣ (ΧΑΛΚΟΥ)")
    current_work_sanitized = sanitize_label(current_work_type).lower() if current_work_type else ''
    new_work_sanitized = sanitize_label(work_type).lower() if work_type else ''
    if normalize_text(current_id_ergasias) == normalize_text(id_ergasias) and current_work_sanitized == new_work_sanitized:
        # Same task, just check if status needs update
        jira_target_status = FSM_TO_JIRA_STATUS.get(fsm_status)
        if current_status != jira_target_status:
            return "UPDATE", issue_key, "status_only"
        else:
            return "SKIP", issue_key, "duplicate - already up to date"

    # Different work type - check if transition is valid
    if current_work_sanitized != new_work_sanitized:
        if is_valid_work_type_transition(current_work_type, work_type):
            return "UPDATE", issue_key, "stage_progression"
        else:
            return "SKIP", issue_key, f"invalid_work_type_transition ({current_work_type} -> {work_type})"

    # Default: update
    return "UPDATE", issue_key, "update_fields"


def create_issue(row):
    """
    Create new Jira issue from Excel row
    Returns: issue_key or None
    """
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

    # Validate work type is present
    work_type = row.get('Τύπος εργασίας', '')
    if not work_type or str(work_type).strip() == '':
        error_count += 1
        error_msg = f"{sr_id}: Missing or empty Τύπος εργασίας"
        errors.append(error_msg)
        logger.error(f"   ❌ {error_msg}")
        return None
    
    try:
        payload = build_issue_payload(row)
        
        response = requests.post(
            f"{JIRA_DOMAIN}/rest/api/3/issue",
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json=payload
        )
        response.raise_for_status()
        
        issue_key = response.json().get('key', 'unknown')
        
        # Transition to correct status
        jira_status = FSM_TO_JIRA_STATUS[fsm_status]
        if transition_issue_status(issue_key, jira_status):
            created_count += 1
            logger.info(f"   ✅ Created: {issue_key} (Status: {jira_status})")
            return issue_key
        else:
            logger.warning(f"   ⚠️ Created {issue_key} but failed to set status to {jira_status}")
            created_count += 1
            return issue_key
            
    except requests.exceptions.HTTPError as e:
        error_count += 1
        error_msg = f"{sr_id}: CREATE ERROR"
        errors.append(error_msg)
        # Log detailed error response from Jira
        error_detail = ""
        try:
            error_detail = e.response.json()
            logger.error(f"   ❌ {error_msg} - {e}")
            logger.error(f"   Jira response: {error_detail}")
        except:
            logger.error(f"   ❌ {error_msg} - {e}")
        return None
    except Exception as e:
        error_count += 1
        error_msg = f"{sr_id}: CREATE ERROR"
        errors.append(error_msg)
        logger.error(f"   ❌ {error_msg} - {e}")
        return None


def update_issue(issue_key, row, update_type="status_only"):
    """
    Update existing Jira issue
    update_type: 'status_only', 'stage_progression', or 'update_fields'
    Returns: True if successful
    """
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

    # For stage progression, ensure work type is not empty
    if update_type == "stage_progression":
        work_type = row.get('Τύπος εργασίας', '')
        if not work_type or str(work_type).strip() == '':
            error_count += 1
            error_msg = f"{sr_id}: Stage progression requires non-empty Τύπος εργασίας"
            errors.append(error_msg)
            logger.error(f"   ❌ {error_msg}")
            return False
    
    try:
        # Build update payload
        update_payload = {"fields": {}}
        
        # Always update custom fields
        custom_field_map = {
            "ID Εργασίας": row.get('ID Εργασίας', ''),
            "Ημερομηνία Δημιουργίας FSM": parse_excel_date(row.get('Ημερομηνία Δημιουργίας', ''), 'datetime'),
            "Όνομα": row['Όνομα'],
            "Επώνυμο": row['Επώνυμο'],
            "Κατάσταση": format_field_value(row.get('Κατάσταση', ''), 'Κατάσταση'),
            "ΤΤΛΠ": row.get('Τ.Τ.Λ.Π.', ''),
            "Ημερομηνία Ολοκλήρωσης": parse_excel_date(row.get('Ημερομηνία Ολοκλήρωσης', ''), 'datetime'),
            "Γεωγραφικό Πλατος-Μήκος": concat_coordinates(
                row.get('Γεωγραφικό Πλάτος', ''),
                row.get('Γεωγραφικό Μήκος', '')
            ),
            "Έγκριση Εργασίας": row.get('Έγκριση Εργασίας', ''),
            "Κατηγορία Αιτήματος": format_field_value(row.get('Κατηγορία Αιτήματος', ''), 'Κατηγορία Αιτήματος'),
            "ΑΚ": format_field_value(row.get('A/K', ''), 'ΑΚ')
        }
        
        # For stage progression, also update Work Type
        if update_type == "stage_progression":
            custom_field_map["Τύπος εργασίας"] = format_field_value(row.get('Τύπος εργασίας', ''), 'Τύπος εργασίας')
        
        # Add fields to payload
        for field_name, field_value in custom_field_map.items():
            if field_name in field_mapping:
                field_id = field_mapping[field_name]['id']
                if field_value is not None and field_value != '' and field_value != []:
                    update_payload['fields'][field_id] = field_value
        
        # Update issue
        if update_payload['fields']:
            response = requests.put(
                f"{JIRA_DOMAIN}/rest/api/3/issue/{issue_key}",
                auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                json=update_payload
            )
            response.raise_for_status()
        
        # Transition status
        jira_status = FSM_TO_JIRA_STATUS[fsm_status]
        transition_success = transition_issue_status(issue_key, jira_status)
        
        # Update counters
        updated_count += 1
        if update_type == "status_only":
            status_only_updates += 1
            logger.info(f"   🔄 Updated: {issue_key} (Status → {jira_status})")
        elif update_type == "stage_progression":
            stage_progressions += 1
            work_type = row.get('Τύπος εργασίας', '')
            logger.info(f"   🔄 Updated: {issue_key} (Stage → {work_type}, Status → {jira_status})")
        else:
            logger.info(f"   🔄 Updated: {issue_key} (Fields + Status → {jira_status})")
        
        return True
        
    except Exception as e:
        error_count += 1
        error_msg = f"{sr_id}: UPDATE ERROR"
        errors.append(error_msg)
        logger.error(f"   ❌ {error_msg} - {e}")
        return False


def build_issue_payload(row):
    """Build Jira issue payload from Excel row"""
    # Standard fields
    payload = {
        "fields": {
            "project": {"key": PROJECT_KEY},
            "summary": row['SR ID'],
            "issuetype": {"name": "Task"},
            "priority": {"name": "Medium"}
        }
    }
    
    # Custom fields mapping (including ID Εργασίας)
    custom_field_map = {
        "ID Εργασίας": row.get('ID Εργασίας', ''),
        "SR ID": row['SR ID'],
        "Ημερομηνία Δημιουργίας FSM": parse_excel_date(row.get('Ημερομηνία Δημιουργίας', ''), 'datetime'),
        "Όνομα": row['Όνομα'],
        "Επώνυμο": row['Επώνυμο'],
        "Κατάσταση": format_field_value(row.get('Κατάσταση', ''), 'Κατάσταση'),
        "Τύπος εργασίας": format_field_value(row.get('Τύπος εργασίας', ''), 'Τύπος εργασίας'),
        "ΤΤΛΠ": row.get('Τ.Τ.Λ.Π.', ''),
        "Ημερομηνία Ολοκλήρωσης": parse_excel_date(row.get('Ημερομηνία Ολοκλήρωσης', ''), 'datetime'),
        "Γεωγραφικό Πλατος-Μήκος": concat_coordinates(
            row.get('Γεωγραφικό Πλάτος', ''),
            row.get('Γεωγραφικό Μήκος', '')
        ),
        "Έγκριση Εργασίας": row.get('Έγκριση Εργασίας', ''),
        "Κατηγορία Αιτήματος": format_field_value(row.get('Κατηγορία Αιτήματος', ''), 'Κατηγορία Αιτήματος'),
        "ΑΚ": format_field_value(row.get('A/K', ''), 'ΑΚ')
    }
    
    # Add custom fields to payload (skip None and empty values)
    for field_name, field_value in custom_field_map.items():
        if field_name in field_mapping:
            field_id = field_mapping[field_name]['id']
            # Skip empty values
            if field_value is not None and field_value != '' and field_value != []:
                payload['fields'][field_id] = field_value
    
    return payload


def read_excel(file_path):
    """Read Excel file and return list of row dicts with required columns"""
    logger.info(f"Reading Excel file: {os.path.basename(file_path)}")
    
    # Required columns from Excel (including ID Εργασίας)
    required_cols = [
        'ID Εργασίας',
        'SR ID',
        'Ημερομηνία Δημιουργίας',
        'Όνομα',
        'Επώνυμο',
        'Κατάσταση',
        'Τύπος εργασίας',
        'Τ.Τ.Λ.Π.',
        'Ημερομηνία Ολοκλήρωσης',
        'Γεωγραφικό Πλάτος',
        'Γεωγραφικό Μήκος',
        'Έγκριση Εργασίας',
        'Κατηγορία Αιτήματος',
        'A/K'
    ]
    
    # Read Excel with openpyxl
    wb = load_workbook(file_path, read_only=True, data_only=True)
    ws = wb.active
    
    # Read header row
    header = [str(cell.value) if cell.value is not None else '' for cell in next(ws.iter_rows(max_row=1))]
    
    # Check if all required columns exist
    missing_cols = [col for col in required_cols if col not in header]
    if missing_cols:
        logger.error(f"Missing columns in Excel: {missing_cols}")
        raise ValueError(f"Missing required columns: {missing_cols}")
    
    # Build column index map
    col_idx = {col: header.index(col) for col in required_cols}
    
    # Read data rows
    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        row_dict = {}
        for col in required_cols:
            val = row[col_idx[col]]
            row_dict[col] = '' if val is None else str(val)
        rows.append(row_dict)
    
    wb.close()
    
    logger.info(f"Read {len(rows)} rows from Excel")
    return rows


def upload_issues(rows, progress_bar):
    """Process issues - create or update based on logic"""
    global created_count, updated_count, skipped_count, duplicate_count
    global error_count, errors, sap_locked_issues
    
    total_rows = len(rows)
    logger.info(f"Starting processing of {total_rows} records...")
    
    for idx, row in enumerate(rows):
        # Update progress
        progress = int((idx / total_rows) * 100)
        progress_bar.update(progress)
        window.refresh()
        
        sr_id = row['SR ID']
        id_ergasias = row.get('ID Εργασίας', '')
        work_type = row.get('Τύπος εργασίας', '')
        fsm_status = row.get('Κατάσταση', '')
        first_name = row['Όνομα']
        last_name = row['Επώνυμο']
        
        logger.info(f"Processing [{idx+1}/{total_rows}]: {sr_id} - {first_name} {last_name} ({work_type})")
        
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
    """Generate final report text with enhanced categories"""
    total = created_count + updated_count + skipped_count + duplicate_count
    
    report = f"""
{'='*80}
Εισαγωγή στο Jira ολοκληρώθηκε
{'='*80}

Σύνολο εγγραφών: {total}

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
    
    # SAP locked issues
    if sap_locked_issues:
        report += f"\n⚠️  Issues που δεν ενημερώθηκαν (σε SAP payment workflow - DONE SAP/ΕΠΙΜΕΤΡΗΣΗ/NO_SES):\n"
        for sr_id, issue_key in sap_locked_issues[:10]:
            report += f"  - {sr_id} ({issue_key})\n"
        if len(sap_locked_issues) > 10:
            report += f"  ... και {len(sap_locked_issues) - 10} ακόμα\n"
    
    # Unknown status values
    if unknown_status_rows:
        report += f"\n⚠️  Άγνωστες τιμές κατάστασης FSM:\n"
        for sr_id, status in unknown_status_rows[:10]:
            report += f"  - {sr_id}: '{status}'\n"
        if len(unknown_status_rows) > 10:
            report += f"  ... και {len(unknown_status_rows) - 10} ακόμα\n"
    
    # General errors
    if errors:
        report += f"\nΓενικά σφάλματα ({len(errors)}):\n"
        for error in errors[:20]:
            report += f"  - {error}\n"
        if len(errors) > 20:
            report += f"  ... και {len(errors) - 20} ακόμα\n"
    
    report += f"\nΑρχείο καταγραφής: {log_filename}\n"
    report += "=" * 80
    
    return report


def archive_file(file_path):
    """Move imported file to Archive folder with timestamp"""
    try:
        source_path = Path(file_path)
        filename = source_path.name
        timestamp = start_time.strftime("%Y%m%d_%H%M%S")
        
        # Create new filename with timestamp
        name_parts = filename.rsplit('.', 1)
        if len(name_parts) == 2:
            archived_filename = f"{name_parts[0]}_{timestamp}.{name_parts[1]}"
        else:
            archived_filename = f"{filename}_{timestamp}"
        
        destination_path = archive_folder / archived_filename
        
        # Move file to archive
        shutil.move(str(source_path), str(destination_path))
        logger.info(f"File archived: {archived_filename}")
        return True
        
    except Exception as e:
        logger.error(f"Error archiving file: {e}")
        return False


# Load workflow transitions
logger.info("Loading workflow transitions...")
get_workflow_transitions()

# Main event loop
logger.info("Ready to process files")

while True:
    event, values = window.read()
    
    if event in (sg.WIN_CLOSED, 'Exit'):
        break
    
    if event == 'Εισαγωγή':
        file_path = values['-FILE-']
        
        if not file_path:
            sg.popup_error('Παρακαλώ επιλέξτε αρχείο Excel')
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
        
        # Clear log window
        window['-LOG-'].update('')
        window['-PROG-'].update(0)
        
        try:
            # Read Excel
            rows = read_excel(file_path)
            
            # Upload issues
            upload_issues(rows, window['-PROG-'])
            
            # Generate and show report
            report = generate_report()
            logger.info(report)
            
            # Archive the imported file
            if archive_file(file_path):
                logger.info("✅ File moved to Archive folder")
            
            sg.popup_scrolled(report, title='Αποτελέσματα Εισαγωγής', size=(80, 20))
            
        except Exception as e:
            error_msg = f"Σφάλμα: {str(e)}"
            logger.error(error_msg)
            sg.popup_error(error_msg)

window.close()
# Remove GUI handler to prevent errors when logging after window closes
logger.removeHandler(gui_handler)
logger.info("CSTH Jira Uploader closed")
