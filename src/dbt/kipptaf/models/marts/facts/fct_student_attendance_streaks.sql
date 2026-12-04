select
    {{ dbt_utils.generate_surrogate_key(["st.streak_id", "st._dbt_source_project"]) }}
    as student_attendance_streak_key,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "enr.student_number",
                "enr._dbt_source_project",
                "st.academic_year",
                "enr.entrydate",
            ]
        )
    }} as student_enrollment_key,

    st.streak_start_date as streak_start_date_key,
    st.streak_end_date as streak_end_date_key,

    st.academic_year,
    st.att_code as attendance_code,
    st.streak_length_membership,
    st.streak_length_calendar,
from {{ ref("int_students__attendance_streak") }} as st
inner join
    {{ ref("int_students__student_enrollment_union") }} as enr
    on st.student_number = enr.student_number
    and st.academic_year = enr.academic_year
    and st.streak_start_date >= enr.entrydate
    and st.streak_start_date < enr.exitdate_clipped
    and st._dbt_source_project = enr._dbt_source_project
