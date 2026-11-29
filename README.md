# jira-csth-consolidations

Scripts for bulk-loading and maintaining issues in the **CSTH** Jira project
(consolidations / θραυσματισμός work orders, FSM import, contractor fields).

Extracted from `Z:\Jira_TEBET\ConsololidationsTH_v2`. Data files (`*.xlsx`,
`*.zip`, `All_Issues/`, `Archive/`, `Before_Jira_Loading*/`, `Task_Tracking*/`,
`build/`, `dist/`, `Logs/`) are not tracked — provide your own input files.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # then fill in your Jira credentials
```

All scripts get credentials from `csth_common.load_credentials()`, which reads
the environment variables `JIRA_DOMAIN`, `JIRA_EMAIL`, `API_TOKEN`,
`PROJECT_KEY` (a `.env` file in the repo root is loaded automatically when
`python-dotenv` is installed).

Field IDs/names live in `CSTH_field_mapping.json` (regenerate with
`CSTH_get_field_ids.py`).

## Main scripts (repo root)

| Script | Purpose |
|---|---|
| `CSTH_jira_issue_uploader.py` | GUI: import consolidations work records from `.xlsx` into CSTH Jira issues (create/update, dedup, email-free). |
| `CSTH_jira_fsm_uploader.py` | GUI: import FSM work-order CSV into CSTH Jira issues with contractor/invoice enrichment fields. |
| `CSTH_bulk_field_updater.py` | Export current field values to Excel (`--export`), edit `CSTH_bulk_update.xlsx`, push back (`--update`, `--dry-run`). Used e.g. to rename multiselect options (space → underscore). |
| `CSTH_create_spacefree_options.py` | Scan all issues for multiselect values containing spaces and create underscore-replacement options (`--delete-old` removes the old ones). |
| `CSTH_update_enaeries_fields.py` | Update `Ημερομηνία Ανάθεσης Εναέρια` + `Περιοχή` for the ΕΝΑΕΡΙΕΣ_ΚΑΛΩΔΙΑΚΕΣ_ΒΛΑΒΕΣ issues from the source Excel (`--dry-run` supported). |
| `CSTH_get_field_ids.py` | Query Jira for all field IDs/types and write `CSTH_field_mapping.json`. |
| `CSTH_audit_work_type.py` | Find CSTH issues missing `Τύπος εργασίας` and export them to `CSTH_missing_work_type.xlsx`. |
| `CSTH_delete_all_issues.py` | **Destructive**: delete every issue in the CSTH project (e.g. before a re-upload). |

`ConsolidationsIssueUploader.spec` / `Consolidations_Jira_Uploader.spec` are
PyInstaller build specs for the two GUI uploaders.

## Subfolders

- `Create_things_in_jira/` — one-off Jira administration scripts: create custom
  fields (`CSTH_jira_create_custom_fields.py`), add fields to the edit screen
  (`CSTH_add_fields_to_edit_screen.py`), plus CSV/JSON converters for field
  import payloads.
- `filtering_scripts/` — `create_work_type_filters.py` creates shared Jira
  filters (one per `Τύπος εργασίας`) visible to all CSTH project members.
  See `filtering_scripts/README.md`.
- `debug/` — ad-hoc debug/verification scripts (issue checks, value audits,
  one-off record fixes). Not part of the normal workflow.

## Notes

- Scripts that read Excel/CSV inputs expect you to supply the files (the
  original data stayed on the network share and is intentionally not tracked).
- `CSTH_update_enaeries_fields.py` and the `debug/check_*`/`verify_*` scripts
  still point at the original `Z:\Jira_TEBET\...` data paths — update them to
  your local copies if you need to run them.
