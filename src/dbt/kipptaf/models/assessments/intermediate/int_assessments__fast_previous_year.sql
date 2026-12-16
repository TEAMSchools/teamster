with
    fte_survey_availability as (
        select
            academic_year,

            countif(survey_2 is not null) > 0 as has_fte2_data,
            countif(survey_3 is not null) > 0 as has_fte3_data,
        from {{ ref("int_fldoe__fte_pivot") }}
        group by academic_year
    ),

    prev_year as (
        select
            co.academic_year,
            co.student_number,
            co.grade_level,
            co._dbt_source_project,

            pp.state_student_id as student_id,
            pp.test_grade as assessment_grade,
            pp.raw_subject as assessment_subject,
            pp.discipline,
            pp.performance_level_label as prev_pm3_achievement_level,
            pp.performance_level as prev_pm3_level_int,

            cw.sublevel_name as prev_pm3_sublevel_name,
            cw.sublevel_number as prev_pm3_sublevel_number,

            cast(pp.scale_score as int64) as prev_pm3_scale,

            case
                when fa.has_fte3_data
                then fte.survey_2 is not null and fte.survey_3 is not null
                when fa.has_fte2_data
                then fte.survey_2 is not null
                else ss.enroll_status = 0
            end as is_valid_dynamic,

            round(
                rank() over (
                    partition by pp.academic_year, pp.test_grade, pp.raw_subject
                    order by pp.scale_score asc
                ) / count(*) over (
                    partition by pp.academic_year, pp.test_grade, pp.raw_subject
                ),
                4
            ) as fldoe_percentile_rank,
        from {{ ref("int_students__enrollment_stints") }} as co
        left join fte_survey_availability as fa on co.academic_year = fa.academic_year
        left join
            {{ ref("int_students__students") }} as ss
            on co.student_number = ss.student_number
            and co._dbt_source_project = ss._dbt_source_project
        left join
            {{ ref("int_fldoe__fte_pivot") }} as fte
            on ss.state_studentnumber = fte.student_id
            and co.academic_year = fte.academic_year
            and co._dbt_source_project = fte._dbt_source_project
        inner join
            {{ ref("int_assessments__state_scores") }} as pp
            on ss.florida_education_identifier = pp.state_student_id
            and co.academic_year = pp.benchmark_academic_year
            and co._dbt_source_project = pp._dbt_source_project
            and pp.score_source = 'state_fl'
            and pp.assessment_name = 'FAST'
            and pp.administration_period = 'PM3'
        left join
            {{ ref("stg_google_sheets__iready__crosswalk") }} as cw
            on pp.raw_subject = cw.test_name
            and pp.test_grade = cw.grade_level
            and pp.scale_score between cw.scale_low and cw.scale_high
            and cw.source_system = 'FAST_NEW'
            and cw.destination_system = 'FL'
        where co.rn_year = 1 and co.region = 'Miami' and co.grade_level != 99
    ),

    -- ranks the valid rows among themselves in the same pass, so prev_year (and
    -- the enrollment spine under it) is read once
    prev_year_ranked as (
        select
            *,

            if(
                is_valid_dynamic,
                round(
                    rank() over (
                        partition by
                            academic_year,
                            assessment_grade,
                            assessment_subject,
                            is_valid_dynamic
                        order by prev_pm3_scale asc
                    ) / count(*) over (
                        partition by
                            academic_year,
                            assessment_grade,
                            assessment_subject,
                            is_valid_dynamic
                    ),
                    4
                ),
                null
            ) as fldoe_dynamic_percentile_rank,
        from prev_year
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

from prev_year_ranked as py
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
