from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dagster_dbt import DbtProject

from teamster.core.utils.classes import FiscalYear

CODE_LOCATION = "kipppaterson"
LOCAL_TIMEZONE = ZoneInfo("America/New_York")

CURRENT_FISCAL_YEAR = FiscalYear(datetime=datetime.now(LOCAL_TIMEZONE), start_month=7)
# absolute: dagster-dbt runs dbt from inside project_dir, so a relative one doubles
DBT_PROJECT = DbtProject(project_dir=Path(f"src/dbt/{CODE_LOCATION}").resolve())
