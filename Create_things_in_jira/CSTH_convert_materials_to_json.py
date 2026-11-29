import json
import os
from pathlib import Path


def convert_materials_to_custom_fields(input_file, output_file, field_description="Quantity used", project_keys=None, screen_names=None, screen_tabs=None):
    """
    Convert materials list from txt file to Jira custom fields JSON format for CSTH project
    
    Input format: 
        14005999  - ΠΟΡΤΑ KV 1200'' ΑΝΟΞΕΙΔΩΤΗ ΜΕ Υ.Κ.Α.
        14006000  - ΚΑΤΑΝΕΜΗΤΗΣ (ΚV) 1200'' ΑΝΟΞΕΙΔΩΤ ΜΕ ΥΚΑ
    
    Output format:
        JSON array of custom field definitions
    
    Args:
        input_file: Path to txt file with materials
        output_file: Path to output JSON file
        field_description: Description for all fields (default: "Quantity used")
        project_keys: List of project keys to associate with (default: ["CSTH"])
        screen_names: List of screen names to add fields to (default: None) - deprecated, use screen_tabs
        screen_tabs: Dict mapping screen names to tab names (default: None)
    """
    if project_keys is None:
        project_keys = ["CSTH"]
    
    if screen_names is None:
        screen_names = []
    
    if screen_tabs is None:
        screen_tabs = {}
    
    custom_fields = []
    
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        print(f"Processing {len(lines)} material entries...")
        
        for line_num, line in enumerate(lines, 1):
            line = line.strip()
            
            if not line:
                continue
            
            field_config = {
                "name": line,
                "description": field_description,
                "type": "com.atlassian.jira.plugin.system.customfieldtypes:float",
                "searcher": "com.atlassian.jira.plugin.system.customfieldtypes:exactnumber",
                "create_context": True,
                "project_keys": project_keys
            }
            
            if screen_tabs:
                field_config["screen_tabs"] = screen_tabs
            elif screen_names:
                field_config["add_to_screens"] = screen_names
            
            custom_fields.append(field_config)
            print(f"  [{line_num}] {line}")
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(custom_fields, f, ensure_ascii=False, indent=2)
        
        print(f"\n✓ Successfully created {len(custom_fields)} field definitions")
        print(f"✓ Saved to: {output_file}")
        print(f"\nNext step: Run 'python CSTH_jira_create_custom_fields.py' to create these fields in Jira")
        
        return custom_fields
        
    except FileNotFoundError:
        print(f"✗ Error: File not found: {input_file}")
        return None
    except Exception as e:
        print(f"✗ Error: {e}")
        return None


def main():
    """
    Main function - converts CSTH_materials.txt to CSTH_custom_fields.json
    """
    script_dir = Path(__file__).parent
    input_file = script_dir / "CSTH_materials.txt"
    output_file = script_dir / "CSTH_custom_fields.json"
    
    print("=" * 60)
    print("CSTH - Materials to Jira Custom Fields Converter")
    print("=" * 60)
    print(f"Input:  {input_file}")
    print(f"Output: {output_file}")
    print("=" * 60)
    print()
    
    if not os.path.exists(input_file):
        print(f"✗ Input file not found: {input_file}")
        print("\nPlease create CSTH_materials.txt with your materials list.")
        print("Format: One material per line")
        print("Example: 14005999  - ΠΟΡΤΑ KV 1200'' ΑΝΟΞΕΙΔΩΤΗ ΜΕ Υ.Κ.Α.")
        return
    
    if os.path.getsize(input_file) == 0:
        print(f"✗ Input file is empty: {input_file}")
        print("\nPlease add your materials to CSTH_materials.txt")
        print("Format: One material per line")
        print("Example: 14005999  - ΠΟΡΤΑ KV 1200'' ΑΝΟΞΕΙΔΩΤΗ ΜΕ Υ.Κ.Α.")
        return
    
    project_key = "CSTH"
    
    # Add fields to BOTH create and edit/view screens
    # This ensures fields are visible during creation AND editable later
    screen_tabs = {
        "CSTH: Blank project create issue screen": "Υλικά",
        "CSTH: Blank project edit/view issue screen": "Υλικά"
    }
    
    convert_materials_to_custom_fields(
        input_file=input_file,
        output_file=output_file,
        field_description="Quantity used",
        project_keys=[project_key],
        screen_tabs=screen_tabs
    )


if __name__ == '__main__':
    main()
