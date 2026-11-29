import datetime
import json
import logging
import os
import sys
import requests
from pathlib import Path
from requests.auth import HTTPBasicAuth
from logging.handlers import RotatingFileHandler

# Allow importing csth_common from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from csth_common import load_credentials


start_time = datetime.datetime.now()
input_folder = str(Path(__file__).parents[0])
log_folder = os.path.join(input_folder, "Logs")

os.makedirs(log_folder, exist_ok=True)

log_filename = os.path.join(
    log_folder,
    f"CSTH_create_custom_fields_{start_time.strftime('%Y%m%d_%H%M%S')}.log"
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        RotatingFileHandler(log_filename, maxBytes=1_000_000, backupCount=5, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)
logger.info("CSTH Jira Custom Field Creation script started")

_creds = load_credentials()
JIRA_DOMAIN = _creds['JIRA_DOMAIN']
JIRA_EMAIL = _creds['JIRA_EMAIL']
API_TOKEN = _creds['API_TOKEN']
PROJECT_KEY = _creds['PROJECT_KEY']


def get_existing_fields():
    """
    Retrieve all existing custom fields from Jira
    Returns a dictionary mapping field names to field objects
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/field"
    headers = {"Accept": "application/json"}
    
    try:
        response = requests.get(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN)
        )
        response.raise_for_status()
        fields = response.json()
        
        custom_fields = {
            field['name']: field 
            for field in fields 
            if field.get('custom', False)
        }
        
        logger.info(f"Found {len(custom_fields)} existing custom fields")
        return custom_fields
    
    except requests.exceptions.RequestException as e:
        logger.error(f"Error retrieving existing fields: {e}")
        return {}


def create_custom_field(name, description, field_type, searcher_key):
    """
    Create a custom field in Jira
    
    Args:
        name: Field name (e.g., "Customer Phone")
        description: Field description
        field_type: Type of field (e.g., "com.atlassian.jira.plugin.system.customfieldtypes:textfield")
        searcher_key: Searcher for the field (e.g., "com.atlassian.jira.plugin.system.customfieldtypes:textsearcher")
    
    Returns:
        Field data if successful, None otherwise
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/field"
    
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    payload = {
        "name": name,
        "description": description,
        "type": field_type,
        "searcherKey": searcher_key
    }
    
    try:
        response = requests.post(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            json=payload
        )
        
        if response.status_code == 201:
            field_data = response.json()
            logger.info(f"✓ Created field '{name}' with ID: {field_data['id']}")
            return field_data
        else:
            logger.error(f"✗ Failed to create '{name}': {response.status_code} - {response.text}")
            return None
            
    except requests.exceptions.RequestException as e:
        logger.error(f"✗ Error creating field '{name}': {e}")
        return None


def get_field_contexts(field_id):
    """
    Get all contexts for a custom field
    
    Args:
        field_id: The custom field ID (e.g., "customfield_10001")
    
    Returns:
        List of contexts if successful, empty list otherwise
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/field/{field_id}/context"
    headers = {"Accept": "application/json"}
    
    try:
        response = requests.get(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN)
        )
        response.raise_for_status()
        
        data = response.json()
        contexts = data.get('values', [])
        return contexts
        
    except requests.exceptions.RequestException as e:
        logger.error(f"  ✗ Error retrieving contexts: {e}")
        return []


def update_field_context(field_id, context_id, project_keys):
    """
    Update an existing field context to associate it with projects
    
    Note: Jira automatically creates a global context when a field is created.
    We update this context to associate it with specific projects.
    
    Args:
        field_id: The custom field ID (e.g., "customfield_10001")
        context_id: The context ID to update
        project_keys: List of project keys to associate with this context
    
    Returns:
        True if successful, False otherwise
    """
    if not project_keys:
        logger.info(f"  ⊘ No projects specified, keeping global context")
        return True
    
    return associate_context_with_projects(field_id, context_id, project_keys)


def get_project_id(project_key):
    """
    Get project ID from project key
    
    Args:
        project_key: Project key (e.g., "CSTH")
    
    Returns:
        Project ID (numeric string) if found, None otherwise
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/project/{project_key}"
    headers = {"Accept": "application/json"}
    
    try:
        response = requests.get(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN)
        )
        response.raise_for_status()
        
        project_data = response.json()
        return project_data.get('id')
        
    except requests.exceptions.RequestException as e:
        logger.error(f"    ✗ Error getting project ID for '{project_key}': {e}")
        return None


def associate_context_with_projects(field_id, context_id, project_keys):
    """
    Associate a field context with specific projects
    
    Args:
        field_id: The custom field ID
        context_id: The context ID
        project_keys: List of project keys (e.g., ["CSTH"])
    
    Returns:
        True if successful, False otherwise
    """
    project_ids = []
    for key in project_keys:
        project_id = get_project_id(key)
        if project_id:
            project_ids.append(project_id)
        else:
            logger.warning(f"    ⚠ Could not find project ID for key: {key}")
    
    if not project_ids:
        logger.error(f"    ✗ No valid project IDs found")
        return False
    
    url = f"{JIRA_DOMAIN}/rest/api/3/field/{field_id}/context/{context_id}/project"
    
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    payload = {
        "projectIds": project_ids
    }
    
    try:
        response = requests.put(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            json=payload
        )
        
        if response.status_code == 204:
            logger.info(f"    ✓ Associated context with projects: {project_keys}")
            return True
        else:
            logger.error(f"    ✗ Failed to associate context: {response.status_code} - {response.text}")
            return False
            
    except requests.exceptions.RequestException as e:
        logger.error(f"    ✗ Error associating context with projects: {e}")
        return False


def get_screen_id_by_name(screen_name):
    """
    Get screen ID by screen name
    
    Args:
        screen_name: Name of the screen
    
    Returns:
        Screen ID if found, None otherwise
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/screens"
    headers = {"Accept": "application/json"}
    
    try:
        response = requests.get(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN)
        )
        response.raise_for_status()
        
        screens = response.json().get('values', [])
        for screen in screens:
            if screen['name'] == screen_name:
                return screen['id']
        
        logger.warning(f"  ⚠ Screen '{screen_name}' not found")
        return None
        
    except requests.exceptions.RequestException as e:
        logger.error(f"  ✗ Error retrieving screens: {e}")
        return None


def add_field_to_screen(field_id, screen_id, tab_name=None, tab_id=None):
    """
    Add a custom field to a screen, optionally creating a tab if needed
    
    Args:
        field_id: The custom field ID (e.g., "customfield_10001")
        screen_id: The screen ID
        tab_name: Name of the tab to add to (will create if doesn't exist)
        tab_id: The tab ID (takes precedence over tab_name if both provided)
    
    Returns:
        True if successful, False otherwise
    """
    if tab_id is None:
        if tab_name:
            tab_id = get_or_create_tab(screen_id, tab_name)
            if not tab_id:
                logger.error(f"    ✗ Could not get or create tab '{tab_name}'")
                return False
        else:
            tabs = get_screen_tabs(screen_id)
            if tabs:
                tab_id = tabs[0]['id']
            else:
                logger.error(f"    ✗ No tabs found for screen {screen_id}")
                return False
    
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs/{tab_id}/fields"
    
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    payload = {
        "fieldId": field_id
    }
    
    try:
        response = requests.post(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            json=payload
        )
        
        if response.status_code == 200:
            logger.info(f"    ✓ Added field to screen tab")
            return True
        else:
            logger.error(f"    ✗ Failed to add to screen: {response.status_code} - {response.text}")
            return False
            
    except requests.exceptions.RequestException as e:
        logger.error(f"    ✗ Error adding field to screen: {e}")
        return False


def get_screen_tabs(screen_id):
    """
    Get tabs for a screen
    
    Args:
        screen_id: The screen ID
    
    Returns:
        List of tabs if successful, empty list otherwise
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs"
    headers = {"Accept": "application/json"}
    
    try:
        response = requests.get(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN)
        )
        response.raise_for_status()
        return response.json()
        
    except requests.exceptions.RequestException as e:
        logger.error(f"    ✗ Error retrieving screen tabs: {e}")
        return []


def create_screen_tab(screen_id, tab_name):
    """
    Create a new tab on a screen
    
    Args:
        screen_id: The screen ID
        tab_name: Name for the new tab
    
    Returns:
        Tab ID if successful, None otherwise
    """
    url = f"{JIRA_DOMAIN}/rest/api/3/screens/{screen_id}/tabs"
    
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    payload = {
        "name": tab_name
    }
    
    try:
        response = requests.post(
            url,
            headers=headers,
            auth=HTTPBasicAuth(JIRA_EMAIL, API_TOKEN),
            json=payload
        )
        
        if response.status_code == 200:
            tab_data = response.json()
            tab_id = tab_data.get('id')
            logger.info(f"    ✓ Created tab '{tab_name}' with ID: {tab_id}")
            return tab_id
        else:
            logger.error(f"    ✗ Failed to create tab: {response.status_code} - {response.text}")
            return None
            
    except requests.exceptions.RequestException as e:
        logger.error(f"    ✗ Error creating tab: {e}")
        return None


def get_or_create_tab(screen_id, tab_name):
    """
    Get tab ID by name, or create it if it doesn't exist
    
    Args:
        screen_id: The screen ID
        tab_name: Name of the tab to find or create
    
    Returns:
        Tab ID if found or created, None otherwise
    """
    tabs = get_screen_tabs(screen_id)
    
    for tab in tabs:
        if tab.get('name') == tab_name:
            logger.info(f"    ✓ Found existing tab '{tab_name}' (ID: {tab['id']})")
            return tab['id']
    
    logger.info(f"    Tab '{tab_name}' not found, creating it...")
    return create_screen_tab(screen_id, tab_name)


def process_fields_from_json(json_file_path):
    """
    Process custom fields from a JSON file
    
    JSON format:
    [
        {
            "name": "Field Name",
            "description": "Field description",
            "type": "com.atlassian.jira.plugin.system.customfieldtypes:textfield",
            "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:textsearcher",
            "create_context": true,
            "project_keys": ["CSTH"]
        }
    ]
    """
    try:
        with open(json_file_path, 'r', encoding='utf-8') as f:
            fields_config = json.load(f)
        
        logger.info(f"Loaded {len(fields_config)} field(s) from {json_file_path}")
        
        existing_fields = get_existing_fields()
        
        created_count = 0
        skipped_count = 0
        failed_count = 0
        
        for field_config in fields_config:
            name = field_config.get('name')
            description = field_config.get('description', '')
            field_type = field_config.get('type')
            searcher = field_config.get('searcher')
            create_context = field_config.get('create_context', False)
            project_keys = field_config.get('project_keys', [])
            add_to_screens = field_config.get('add_to_screens', [])
            screen_tabs = field_config.get('screen_tabs', {})
            
            if name in existing_fields:
                logger.info(f"⊘ Field '{name}' already exists (ID: {existing_fields[name]['id']})")
                skipped_count += 1
                continue
            
            logger.info(f"Creating field: {name}")
            field_data = create_custom_field(name, description, field_type, searcher)
            
            if field_data:
                created_count += 1
                field_id = field_data.get('id')
                
                if create_context and field_id and project_keys:
                    contexts = get_field_contexts(field_id)
                    if contexts:
                        context_id = contexts[0]['id']
                        logger.info(f"  ✓ Found existing context (ID: {context_id})")
                        update_field_context(field_id, context_id, project_keys)
                    else:
                        logger.warning(f"  ⚠ No context found for field {field_id}")
                
                if screen_tabs and field_id:
                    for screen_name, tab_name in screen_tabs.items():
                        screen_id = get_screen_id_by_name(screen_name)
                        if screen_id:
                            add_field_to_screen(field_id, screen_id, tab_name=tab_name)
                elif add_to_screens and field_id:
                    for screen_name in add_to_screens:
                        screen_id = get_screen_id_by_name(screen_name)
                        if screen_id:
                            add_field_to_screen(field_id, screen_id)
            else:
                failed_count += 1
        
        logger.info("=" * 50)
        logger.info(f"SUMMARY:")
        logger.info(f"  Created: {created_count}")
        logger.info(f"  Skipped (already exists): {skipped_count}")
        logger.info(f"  Failed: {failed_count}")
        logger.info("=" * 50)
        
    except FileNotFoundError:
        logger.error(f"JSON file not found: {json_file_path}")
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON format: {e}")
    except Exception as e:
        logger.error(f"Unexpected error: {e}")


def main():
    """
    Main function - looks for articles_to_import.json in the same directory
    """
    default_json_file = os.path.join(input_folder, "custom_fields_to_import_2.json")
    
    if os.path.exists(default_json_file):
        logger.info(f"Using JSON file: {default_json_file}")
        process_fields_from_json(default_json_file)
    else:
        logger.warning(f"No CSTH_custom_fields.json found at {default_json_file}")
        logger.info("Please create a CSTH_custom_fields.json file with your field definitions")
        logger.info("Example format:")
        example = [
            {
                "name": "Customer Mobile",
                "description": "Customer mobile phone number",
                "type": "com.atlassian.jira.plugin.system.customfieldtypes:textfield",
                "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:textsearcher",
                "create_context": True,
                "project_keys": ["CSTH"]
            }
        ]
        print(json.dumps(example, indent=2))


if __name__ == '__main__':
    main()
