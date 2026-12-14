from dagster import AutomationCondition, DailyPartitionsDefinition

from teamster.code_locations.kipppaterson import CODE_LOCATION, LOCAL_TIMEZONE
from teamster.code_locations.kipppaterson.edplan.schema import (
    NJSMART_POWERSCHOOL_SCHEMA,
    SECTION_504_STUDENT_REPORT_SCHEMA,
)
from teamster.libraries.sftp.assets import build_sftp_file_asset

njsmart_powerschool = build_sftp_file_asset(
    asset_key=[CODE_LOCATION, "edplan", "njsmart_powerschool"],
    remote_dir_regex=r"Reports",
    # Paterson's EdPlan account exports this report instead of Newark's and
    # Camden's `NJSMART-PowerSchool.txt`. Same 37 columns, same comma delimiter;
    # only the name differs, and like theirs it is one file overwritten daily.
    remote_file_regex=r"EDPlan Special Education Data Export\.txt",
    ssh_resource_key="ssh_edplan",
    avro_schema=NJSMART_POWERSCHOOL_SCHEMA,
    partitions_def=DailyPartitionsDefinition(
        # First recurring export EdPlan produced for Paterson.
        start_date="2026-08-26",
        timezone=str(LOCAL_TIMEZONE),
        fmt="%Y-%m-%d",
        end_offset=1,
    ),
    automation_condition=AutomationCondition.eager(),
)

# Unpartitioned: each daily file is a full export carrying its own event history.
section_504_student_report = build_sftp_file_asset(
    asset_key=[CODE_LOCATION, "edplan", "section_504_student_report"],
    remote_dir_regex=r"Reports",
    remote_file_regex=r"EDPlan-504StudentReport\.csv",
    ssh_resource_key="ssh_edplan",
    avro_schema=SECTION_504_STUDENT_REPORT_SCHEMA,
    # "504_case_manager" would start with a digit, which Avro rejects
    slugify_replacements=[["504 Case Manager", "Section 504 Case Manager"]],
    automation_condition=AutomationCondition.eager(),
)

assets = [
    njsmart_powerschool,
    section_504_student_report,
]
