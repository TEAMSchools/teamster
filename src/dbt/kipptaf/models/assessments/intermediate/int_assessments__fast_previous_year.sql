with
    prev_year as (
        select
            sy.academic_year,
            sy.student_number,
            sy.grade_level,
            sy._dbt_source_project,
            sy.prior_year_state_student_id as student_id,
            sy.prior_year_test_grade as assessment_grade,
            sy.prior_year_raw_subject as assessment_subject,
            sy.discipline,
            sy.prior_year_performance_level_label as prev_pm3_achievement_level,
            sy.prior_year_performance_level as prev_pm3_level_int,
            sy.prior_year_scale_score as prev_pm3_scale,
            sy.fast_percentile_rank as fldoe_percentile_rank,
            sy.fast_dynamic_percentile_rank as fldoe_dynamic_percentile_rank,

            cw.sublevel_name as prev_pm3_sublevel_name,
            cw.sublevel_number as prev_pm3_sublevel_number,
        from {{ ref("int_students__subject_years_scaffold") }} as sy
        left join
            {{ ref("stg_google_sheets__iready__crosswalk") }} as cw
            on sy.prior_year_raw_subject = cw.test_name
            and sy.prior_year_test_grade = cw.grade_level
            and sy.prior_year_scale_score between cw.scale_low and cw.scale_high
            and cw.source_system = 'FAST_NEW'
            and cw.destination_system = 'FL'
        where sy.has_prior_year_fast
    )

select
    py.student_number,
    py.academic_year,
    py.grade_level,
    py._dbt_source_project,
    py.student_id,
    py.assessment_subject,
    py.discipline,
    py.prev_pm3_scale,
    py.prev_pm3_achievement_level,
    py.prev_pm3_level_int,
    py.prev_pm3_sublevel_name,
    py.prev_pm3_sublevel_number,
    py.fldoe_percentile_rank,
    py.fldoe_dynamic_percentile_rank,

    cw1.scale_low as scale_for_growth,
    cw1.sublevel_name as sublevel_for_growth,
    cw1.sublevel_number as sublevel_number_for_growth,

    cw2.scale_low as scale_for_proficiency,

    cw3.scale_low as prev_pm3_sublevel_scale_low,

    if(
        cw2.scale_low - py.prev_pm3_scale <= 0, null, cw2.scale_low - py.prev_pm3_scale
    ) as scale_points_to_proficiency_pm3,

    case
        when py.prev_pm3_level_int = 5 and cw4.sublevel_number = 8
        then null
        when
            py.prev_pm3_level_int between 3 and 4
            and py.prev_pm3_sublevel_number = cw4.sublevel_number
        then 1
        else cw1.scale_low - py.prev_pm3_scale
    end as scale_points_to_growth_pm3,

from prev_year as py
/* gets FL sublevels & scale for growth */
left join
    {{ ref("stg_google_sheets__iready__crosswalk") }} as cw1
    on py.assessment_subject = cw1.test_name
    and py.grade_level = cw1.grade_level
    and (py.prev_pm3_sublevel_number + 1) = cw1.sublevel_number
    and cw1.source_system = 'FAST_NEW'
    and cw1.destination_system = 'FL'
/* gets proficient scale score */
left join
    {{ ref("stg_google_sheets__iready__crosswalk") }} as cw2
    on py.assessment_subject = cw2.test_name
    and py.grade_level = cw2.grade_level
    and cw2.source_system = 'FAST_NEW'
    and cw2.destination_system = 'FL'
    and cw2.sublevel_number = 6
/* gets growth scale for students scoring 3 or 4 */
left join
    {{ ref("stg_google_sheets__iready__crosswalk") }} as cw3
    on py.assessment_subject = cw3.test_name
    and py.grade_level = cw3.grade_level
    and py.prev_pm3_sublevel_number = cw3.sublevel_number
    and cw3.source_system = 'FAST_NEW'
    and cw3.destination_system = 'FL'
/* gets current year level for past year test */
left join
    {{ ref("stg_google_sheets__iready__crosswalk") }} as cw4
    on py.assessment_subject = cw4.test_name
    and py.grade_level = cw4.grade_level
    and py.prev_pm3_scale between cw4.scale_low and cw4.scale_high
    and cw4.source_system = 'FAST_NEW'
    and cw4.destination_system = 'FL'
