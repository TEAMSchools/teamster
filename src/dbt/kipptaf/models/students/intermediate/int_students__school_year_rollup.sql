select
    schoolid,
    _dbt_source_project,
    academic_year,

    min(date_value) as school_first_in_session_date,
    max(date_value) as school_last_in_session_date,
from {{ ref("int_students__calendar_day") }}
where insession = 1
group by schoolid, _dbt_source_project, academic_year
