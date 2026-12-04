with
    athletic_eligibility as (
        select academic_year, student_number, `quarter`, athletic_eligibility,
        from
            {{ ref("int_students__athletic_eligibility") }} unpivot (
                athletic_eligibility for `quarter` in (
                    q1_ae_status as 'Q1',
                    q2_ae_status as 'Q2',
                    q3_ae_status as 'Q3',
                    q4_ae_status as 'Q4'
                )
            )

    ),

    summer_school as (
        {{
            dbt_utils.deduplicate(
                relation=ref("int_powerschool__log"),
                partition_by="_dbt_source_relation, studentid, log_type, academic_year",
                order_by="entry_date desc",
            )
        }}
    )

select
    co.student_number,
    co.academic_year,
    co.cumulative_y1_gpa as gpa_cum,
    co.cumulative_y1_gpa_projected as gpa_cum_projected,

    term,

    gpa.gpa_term,
    gpa.gpa_y1,

    p.n_failing as grades_y1_failing_projected,
    p.n_failing_core,
    p.ada_term_running,
    p.projected_credits_y1_term,
    p.projected_credits_cum as grades_y1_credits_projected,
    p.academic_status as promo_status_grades,

    ae.athletic_eligibility,

    null as promo_status_qa_math,
    null as grades_y1_credits_enrolled,

    ss.dcid is not null as is_summer_school_eligible,

    if(
        p.attendance_status = 'Off-Track',
        'Off-track - excessive absences',
        p.attendance_status
    ) as promo_status_attendance,
    case
        when
            co.region in ('Newark', 'Camden', 'Paterson')
            and p.overall_status = 'Off-Track'
        then 'At-Risk for Retention'
        -- K-8 only; grades 9-12 keep the policy overall status
        when
            co.region in ('Newark', 'Camden', 'Paterson')
            and co.grade_level < 9
            and p.academic_status = 'Off-Track'
            and p.attendance_status = 'On-Track'
        then 'On-Track (Academic Warning)'
        when
            co.region in ('Newark', 'Camden', 'Paterson')
            and co.grade_level < 9
            and p.attendance_status = 'Off-Track'
            and p.academic_status = 'On-Track'
        then 'On-Track (Attendance Warning)'
        else p.overall_status
    end as promo_status_overall,

    case
        when co.grade_level < 3
        then p.academic_status
        when
            co.grade_level > 2
            and (
                p.iready_reading_recent
                in ('2 Grade Levels Below', '3 or More Grade Levels Below')
                or p.iready_reading_recent is null
            )
        then 'Off-Track'
        else 'On-Track'
    end as promo_status_lit,

    if(
        p.iready_math_recent in ('2 Grade Levels Below', '3 or More Grade Levels Below')
        or p.iready_math_recent is null,
        'Off-Track',
        'On-Track'
    ) as promo_status_math,

    case
        co.grade_level when 9 then 25 when 10 then 50 when 11 then 85 when 12 then 120
    end as promo_credits_needed,

    coalesce(
        p.dibels_composite_level_recent_str, '(No Data)'
    ) as dibels_composite_recent,
    coalesce(p.iready_reading_recent, '(No Data)') as iready_reading_recent,
    coalesce(p.iready_math_recent, '(No Data)') as iready_math_recent,

    coalesce(
        concat('Level ', p.star_reading_level_recent), '(No Data)'
    ) as star_reading_level_recent,

    coalesce(
        concat('Level ', p.star_math_level_recent), '(No Data)'
    ) as star_math_level_recent,

    coalesce(
        concat('Level ', p.fast_ela_level_recent), '(No Data)'
    ) as fast_ela_level_recent,

    coalesce(
        concat('Level ', p.fast_math_level_recent), '(No Data)'
    ) as fast_math_level_recent,
from {{ ref("int_extracts__student_enrollments") }} as co
cross join unnest(['Q1', 'Q2', 'Q3', 'Q4']) as term
left join
    {{ ref("int_powerschool__gpa_term") }} as gpa
    on co.studentid = gpa.studentid
    and co.yearid = gpa.yearid
    and term = gpa.term_name
    and co._dbt_source_project = gpa._dbt_source_project
    and gpa.rn_student_year_term = 1
left join
    {{ ref("int_students__promotional_status") }} as p
    on co.student_number = p.student_number
    and co.academic_year = p.academic_year
    and term = p.term_name
left join
    athletic_eligibility as ae
    on co.student_number = ae.student_number
    and co.academic_year = ae.academic_year
    and term = ae.quarter
left join
    summer_school as ss
    on co.studentid = ss.studentid
    and co.academic_year = ss.academic_year
    and ss.log_type = 'ARFR (Summer School)'
    and co._dbt_source_project = ss._dbt_source_project

where
    co.academic_year = {{ var("current_academic_year") }}
    and co.rn_year = 1
    and co.region != 'Miami'
