with
    surveys as (
        select
            student_id,
            academic_year,
            _dbt_source_project,
            survey_2 as fte_capped,

            2 as survey_number,
        from {{ ref("int_fldoe__fte_pivot") }}
        where survey_2 is not null

        union all

        select
            student_id,
            academic_year,
            _dbt_source_project,
            survey_3 as fte_capped,

            3 as survey_number,
        from {{ ref("int_fldoe__fte_pivot") }}
        where survey_3 is not null
    ),

    survey_weeks as (
        select
            academic_year,
            `start_date`,
            end_date,

            case `name` when 'FTE2' then 2 when 'FTE3' then 3 end as survey_number,
        from {{ ref("stg_google_sheets__reporting__terms") }}
        where `type` = 'FTE'
    ),

    -- the state id lives on the student, so attach it to each stint first
    stints as (
        select
            es.student_number,
            es.academic_year,
            es._dbt_source_project,
            es.schoolid,
            es.grade_level,
            es.entrydate,
            es.last_enrolled_date,

            ss.state_studentnumber,
        from {{ ref("int_students__enrollment_stints") }} as es
        inner join
            {{ ref("int_students__students") }} as ss
            on es.student_number = ss.student_number
            and es._dbt_source_project = ss._dbt_source_project
    ),

    survey_enrollments as (
        select
            s.student_id,
            s.academic_year,
            s.survey_number,
            s.fte_capped,
            s._dbt_source_project,

            -- the week's last day, else its first day for a student who left
            -- during the week
            coalesce(ee.student_number, es.student_number) as student_number,
            coalesce(ee.schoolid, es.schoolid) as schoolid,
            coalesce(ee.grade_level, es.grade_level) as grade_level,
        from surveys as s
        left join
            survey_weeks as w
            on s.academic_year = w.academic_year
            and s.survey_number = w.survey_number
        left join
            stints as ee
            on s.student_id = ee.state_studentnumber
            and s.academic_year = ee.academic_year
            and s._dbt_source_project = ee._dbt_source_project
            and w.end_date between ee.entrydate and ee.last_enrolled_date
        left join
            stints as es
            on s.student_id = es.state_studentnumber
            and s.academic_year = es.academic_year
            and s._dbt_source_project = es._dbt_source_project
            and w.start_date between es.entrydate and es.last_enrolled_date
    )

select
    se.student_id,
    se.student_number,
    se.academic_year,
    se.survey_number,
    se.fte_capped,
    se.grade_level,
    se._dbt_source_project,

    sch.location_key,
from survey_enrollments as se
left join
    {{ ref("int_students__schools") }} as sch
    on se.schoolid = sch.school_number
    and se._dbt_source_project = sch._dbt_source_project
