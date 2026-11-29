import csv
import json
import os
from pathlib import Path


FIELD_TYPE_MAPPING = {
    "short text": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:textfield",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:textsearcher"
    },
    "long text": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:textarea",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:textsearcher"
    },
    "number": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:float",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:exactnumber"
    },
    "date picker": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:datepicker",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:daterange"
    },
    "date-time picker": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:datetime",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:datetimerange"
    },
    "labels": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:labels",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:labelsearcher"
    },
    "select list": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:select",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:multiselectsearcher"
    },
    "multi select": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:multiselect",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:multiselectsearcher"
    },
    "user picker": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:userpicker",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:userpickersearcher"
    },
    "url": {
        "type": "com.atlassian.jira.plugin.system.customfieldtypes:url",
        "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:exacttextsearcher"
    }
}


def normalize_type(field_type_str):
    """
    Normalize field type string (lowercase, strip whitespace)
    """
    if not field_type_str:
        return "short text"
    return field_type_str.lower().strip()


def convert_csv_to_custom_fields(csv_file, output_file, screen_name, project_keys=None, default_description=""):
    """
    Convert CSV file with custom fields to Jira JSON format for CSTH project
    
    CSV format:
        Name,Tab,Type,Description (optional)
        Field Name,Tab Name,field type,Helper text that appears on hover
    
    Args:
        csv_file: Path to CSV file
        output_file: Path to output JSON file
        screen_name: Name of the screen to add fields to
        project_keys: List of project keys (default: ["CSTH"])
        default_description: Default description for fields without a Description column
    """
    if project_keys is None:
        project_keys = ["CSTH"]
    
    custom_fields = []
    
    try:
        with open(csv_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            print(f"Processing CSV file: {csv_file}")
            print("=" * 70)
            
            for row_num, row in enumerate(reader, 1):
                name = row.get('Name', '').strip()
                tab = row.get('Tab', '').strip()
                field_type_str = normalize_type(row.get('Type', ''))
                description = row.get('Description', '').strip()
                
                if not name:
                    print(f"  [Row {row_num}] Skipping - empty name")
                    continue
                
                type_config = FIELD_TYPE_MAPPING.get(field_type_str)
                
                if not type_config:
                    print(f"  [Row {row_num}] ⚠ Unknown type '{field_type_str}' for '{name}', defaulting to short text")
                    type_config = FIELD_TYPE_MAPPING["short text"]
                
                # Use custom description if provided, otherwise use default
                if not description:
                    description = default_description or f"{name} field"
                
                # Warn if description exceeds Jira's limit
                if len(description) > 255:
                    print(f"  [Row {row_num}] ⚠ Description too long ({len(description)} chars), truncating to 255")
                    description = description[:255]
                
                field_config = {
                    "name": name,
                    "description": description,
                    "type": type_config["type"],
                    "searcher": type_config["searcher"],
                    "create_context": True,
                    "project_keys": project_keys,
                    "screen_tabs": {
                        screen_name: tab,
                        "CSTH: Blank project edit/view issue screen": tab
                    }
                }
                
                custom_fields.append(field_config)
                desc_preview = f" | Desc: {description[:30]}..." if description and description != f"{name} field" else ""
                print(f"  [{row_num}] {name:40} → Tab: {tab:20} Type: {field_type_str}{desc_preview}")
            
            print("=" * 70)
            print(f"\n✓ Processed {len(custom_fields)} field(s)")
            
            with open(output_file, 'w', encoding='utf-8') as out:
                json.dump(custom_fields, out, ensure_ascii=False, indent=2)
            
            print(f"✓ Saved to: {output_file}")
            print(f"\nNext step: Run 'python CSTH_jira_create_custom_fields.py' to create these fields in Jira")
            
            return custom_fields
            
    except FileNotFoundError:
        print(f"✗ CSV file not found: {csv_file}")
        return None
    except Exception as e:
        print(f"✗ Error processing CSV: {e}")
        import traceback
        traceback.print_exc()
        return None


def main():
    """
    Main function - converts articles_to_import.csv to materials_to_import.json
    """
    script_dir = Path(__file__).parent
    csv_file = script_dir / "CSTH_custom_fields_2.csv"
    output_file = script_dir / "custom_fields_to_import_2.json"
    
    print("=" * 70)
    print("CSTH - CSV to Jira Custom Fields JSON Converter")
    print("=" * 70)
    print(f"Input:  {csv_file}")
    print(f"Output: {output_file}")
    print("=" * 70)
    print()
    
    if not os.path.exists(csv_file):
        print(f"✗ Input file not found: {csv_file}")
        print("\nPlease create CSTH_custom_fields.csv with the following format:")
        print("Name,Tab,Type,Description")
        print("Field Name,Tab Name,field type,Helper text (optional)")
        return
    
    project_key = "CSTH"
    
    # Note: We use the create screen name, but fields will be added to both screens
    # by specifying both in the screen_tabs configuration
    screen_name = "CSTH: Blank project create issue screen"
    
    convert_csv_to_custom_fields(
        csv_file=csv_file,
        output_file=output_file,
        screen_name=screen_name,
        project_keys=[project_key],
        default_description="Custom field"
    )
    
    print("\n" + "=" * 70)
    print("FIELD TYPE REFERENCE:")
    print("=" * 70)
    print("Available types you can use in the CSV:")
    for type_name in sorted(FIELD_TYPE_MAPPING.keys()):
        print(f"  - {type_name}")
    print()


if __name__ == '__main__':
    main()
