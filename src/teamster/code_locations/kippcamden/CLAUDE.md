# CLAUDE.md — `teamster/code_locations/kippcamden/`

Pearson assets are manual only: retired, Cambium replaced it.

## PowerSchool Configuration

dlt wiring and schedule: `libraries/dlt/CLAUDE.md` → `powerschool/`. Pool limit:
same file → _Pool limits_.

## Extracts

`extracts/` queries BigQuery and pushes CSV/JSON files to PowerSchool SFTP via
`build_bigquery_query_sftp_asset()`. Config: `extracts/config/powerschool.yaml`.
