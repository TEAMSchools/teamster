with
    union_relations as (
        {{
            dbt_utils.union_relations(
                relations=[
                    source(
                        "kippnewark_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                    source(
                        "kippcamden_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                    source(
                        "kipppaterson_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                ]
            )
        }}
    ),

    stints as (
        select
            _dbt_source_relation,
            student_number,
            studentid,
            students_dcid,
            schoolid,
            grade_level,
            academic_year,
            entrydate,
            exitdate,

            regexp_extract(_dbt_source_relation, r'(kipp\w+)_') as _dbt_source_project,

            initcap(regexp_extract(_dbt_source_relation, r'kipp(\w+)_')) as region,

            -- clipped so an overlapping earlier stint ends before the next starts
            date_sub(exitdate_clipped, interval 1 day) as last_enrolled_date,
        from union_relations

        union all

        select
            _dbt_source_relation,
            -- The 8400-prefixed Focus id is the Miami student number.
            network_student_number as student_number,
            cast(null as int64) as studentid,
            cast(null as int64) as students_dcid,
            ps_schoolid as schoolid,
            grade_level,
            academic_year,
            startdate as entrydate,
            exitdate,
            _dbt_source_project,
            region,
            exitdate as last_enrolled_date,
        from {{ ref("int_focus__student_enrollment_roster") }}
    ),

    school_year_bounds as (
        select
            schoolid,
            _dbt_source_project,
            academic_year,

            min(date_value) as school_first_in_session_date,
            max(date_value) as school_last_in_session_date,
        from {{ ref("int_students__calendar_day") }}
        where insession = 1
        group by schoolid, _dbt_source_project, academic_year
    )

-- the stint's enrolled days, clamped to its school's in-session year
select
    s._dbt_source_relation,
    s._dbt_source_project,
    s.region,
    s.student_number,
    s.studentid,
    s.students_dcid,
    s.schoolid,
    s.grade_level,
    s.academic_year,
    s.entrydate,
    s.exitdate,
    s.last_enrolled_date,

    syb.school_last_in_session_date,

    greatest(
        s.entrydate, syb.school_first_in_session_date
    ) as enrolled_window_start_date,

    least(
        coalesce(s.last_enrolled_date, syb.school_last_in_session_date),
        syb.school_last_in_session_date
    ) as enrolled_window_end_date,
from stints as s
left join
    school_year_bounds as syb
    on s.schoolid = syb.schoolid
    and s._dbt_source_project = syb._dbt_source_project
    and s.academic_year = syb.academic_year
