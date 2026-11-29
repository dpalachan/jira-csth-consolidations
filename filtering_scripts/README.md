# Jira Filter Creation Scripts

## Overview
Scripts to automatically create and manage Jira filters for the CSTH project.

## Scripts

### `create_work_type_filters.py`
Creates shared filters for each work type (Τύπος εργασίας) in the project.

**What it does:**
- Reads work types from the `All_Issues/` folder (based on Excel filenames)
- Creates a Jira filter for each work type
- Shares each filter with all CSTH project members
- Checks for existing filters to avoid duplicates

**Requirements:**
- Python 3.x
- `requests` library: `pip install requests`

**Usage:**
```bash
cd filtering_scripts
python create_work_type_filters.py
```

**Configuration:**
- Credentials are read from environment variables (or a `.env` file in the
  repo root — see `.env.example`): `JIRA_DOMAIN`, `JIRA_EMAIL`, `API_TOKEN`,
  `PROJECT_KEY`
- `../CSTH_field_mapping.json` - Custom field mappings

**Output:**
Each filter will be named: `Τύπος: [Work Type Name]`

Example filters created:
- `Τύπος: ΕΚΣΚΑΦΗ ΧΑΛΚΟΥ`
- `Τύπος: ΜΙΚΡΟΕΠΕΚΤΑΣΗ`
- `Τύπος: ΑΠΟΚ. ΣΥΝΔΡΟΜΗΤΙΚΗΣ ΒΛΑΒΗΣ`

**Finding the filters:**
Team members can access the filters in Jira:
1. Go to Filters → View all filters
2. Look under "Shared with me" section
3. Or use the filter dropdown in issue search

## Notes
- Filters are shared at the **project level** (all CSTH members can access them)
- The script skips filters that already exist
- JQL queries use the custom field "Τύπος εργασίας" (customfield_10077)
