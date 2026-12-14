with
    colliding as (
        select
            lc.location_region,
            a.student_primary_id,
            a.school_year,
            a.pm_period,
            a.measure,
            a.assessment_grade,
            a.probe_number,
        from
            {{
                source(
                    "kippnewark_amplify",
                    "stg_amplify__mclass__sftp__pm_student_summary_aimline",
                )
            }} as a
        left join
            {{ ref("int_people__location_crosswalk") }} as lc
            on a.school_name = lc.location_name
        group by
            lc.location_region,
            a.student_primary_id,
            a.school_year,
            a.pm_period,
            a.measure,
            a.assessment_grade,
            a.probe_number
        having count(*) > 1
    )

select
    c.location_region,
    c.student_primary_id,
    c.school_year,
    c.pm_period,
    c.measure,
    c.assessment_grade,
    c.probe_number,
from colliding as c
inner join
    {{ ref("stg_amplify__mclass__sftp__pm_student_summary_aimline") }} as s
    on c.location_region = s.region
    and c.student_primary_id = s.student_primary_id
    and c.school_year = s.school_year
    and c.pm_period = s.pm_period
    and c.measure = s.measure
    and c.assessment_grade = s.assessment_grade
    and c.probe_number = s.probe_number
