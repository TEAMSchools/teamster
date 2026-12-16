with
    scored as (
        select
            co.academic_year,
            co.student_number,
            co.fleid,
            co.student_name as lastfirst,
            co.grade_level,
            co.schoolid,
            co.school_name,
            co.school as school_abbreviation,
            co.gender,
            co.ethnicity,
            co.is_retained_year,
            co.lep_status as is_esol,
            co.nj_student_tier as bucket,
            co.is_fldoe_fte_2 as is_enrolled_fte2,
            co.is_fldoe_fte_3 as is_enrolled_fte3,
            co.is_fldoe_fte_all as is_enrolled_fte,
            co.discipline,
            co.fast_subject as fsa_subject,
            co.is_current_academic_year,

            administration_window,

            ce.cc_course_number as course_number,
            ce.courses_course_name as course_name,
            ce.cc_section_number as section_number,
            ce.teacher_lastfirst as teacher_name,
            ce.teachernumber,

            ft.assessment_name,
            ft.test_code,
            ft.achievement_level,
            ft.achievement_level_int as fast_level_int,
            ft.scale_score,
            ft.sublevel_name as fast_sublevel_name,
            ft.sublevel_number as fast_sublevel_number,
            ft.is_proficient_int as is_proficient,
            ft.points_to_proficiency as fast_scale_points_to_proficiency,

            p.prior_year_scale_score as prev_pm3_scale,
            p.prior_year_performance_level as prev_pm3_level_int,
            p.prior_year_fast_sublevel_name as prev_pm3_sublevel_name,
            p.prior_year_fast_sublevel_number as prev_pm3_sublevel_number,
            p.fast_scale_for_growth as scale_for_growth_prev_pm3,
            p.prior_year_fast_sublevel_scale_low as prev_pm3_sublevel_scale_low,
            p.fast_dynamic_percentile_rank as fldoe_dynamic_percentile_rank,

            fs.standard as reporting_category,
            fs.performance as category_performance,

            if(co.spedlep = 'SPED', true, false) as is_ese,

            -- first year at KIPP Miami
            if(co.year_in_network = 1, true, false) as is_new_to_kipp,

            -- Level 3 is proficient
            if(
                p.prior_year_performance_level >= 3, true, false
            ) as is_prev_pm3_proficient,

            -- lowest 25 percent of last spring's scores
            if(p.fast_dynamic_percentile_rank < .255, true, false) as is_low_25,

            -- sublevels 6, 7 and 8 are Levels 3, 4 and 5
            case
                when
                    p.prior_year_scale_score is not null
                    and ft.sublevel_number > p.prior_year_fast_sublevel_number
                then true
                when p.prior_year_scale_score is not null and ft.sublevel_number = 8
                then true
                when
                    p.prior_year_scale_score is not null
                    and p.prior_year_fast_sublevel_number in (6, 7)
                    and p.prior_year_fast_sublevel_number = ft.sublevel_number
                    and ft.scale_score > p.prior_year_scale_score
                then true
                when p.prior_year_scale_score is not null
                then false
            end as is_fldoe_growth,

            max(if(ft.scale_score is not null, administration_window, null)) over (
                partition by co.academic_year, co.discipline
            ) as latest_window,

            row_number() over (
                partition by
                    co.student_number,
                    co.academic_year,
                    co.discipline,
                    administration_window
                order by fs.standard asc
            ) as rn_test_fast,
        from {{ ref("int_extracts__student_enrollments_subjects") }} as co
        cross join unnest(['PM1', 'PM2', 'PM3']) as administration_window
        left join
            {{ ref("int_students__course_enrollments") }} as ce
            on co.student_number = ce.students_student_number
            and co.academic_year = ce.cc_academic_year
            and co._dbt_source_project = ce._dbt_source_project
            and co.schoolid = ce.cc_schoolid
            and co.discipline = ce.core_subject
            and ce.rn_core_subject_year = 1
        left join
            {{ ref("int_fldoe__all_assessments") }} as ft
            on co.fleid = ft.student_id
            and co.academic_year = ft.academic_year
            and co.discipline = ft.discipline
            and co._dbt_source_project = ft._dbt_source_project
            and administration_window = ft.administration_window
            -- end-of-course scores also arrive as Math PM3
            and ft.assessment_name = 'FAST'
        left join
            {{ ref("int_students__subject_years_scaffold") }} as p
            on co.student_number = p.student_number
            and co.academic_year = p.academic_year
            and co.fast_subject = p.prior_year_raw_subject
            and co._dbt_source_project = p._dbt_source_project
            and p.has_prior_year_fast
        left join
            {{ ref("int_fldoe__fast_standard_performance_unpivot") }} as fs
            on co.fleid = fs.student_id
            and co.academic_year = fs.academic_year
            and co.fast_subject = fs.assessment_subject
            and co._dbt_source_project = fs._dbt_source_project
            and administration_window = fs.administration_window
        where
            co.region = 'Miami'
            and co.is_enrolled_y1
            and co.rn_year = 1
            -- this year and last, for the year-over-year comparison
            and co.academic_year >= {{ var("current_academic_year") - 1 }}
            -- FAST starts at grade 3
            and co.grade_level >= 3
    )

select
    academic_year,
    student_number,
    fleid,
    lastfirst,
    grade_level,
    schoolid,
    school_name,
    school_abbreviation,
    gender,
    ethnicity,
    is_retained_year,
    is_esol,
    bucket,
    is_enrolled_fte2,
    is_enrolled_fte3,
    is_enrolled_fte,
    discipline,
    fsa_subject,
    administration_window,
    course_number,
    course_name,
    section_number,
    teacher_name,
    teachernumber,
    assessment_name,
    test_code,
    achievement_level,
    fast_level_int,
    scale_score,
    fast_sublevel_name,
    fast_sublevel_number,
    is_proficient,
    fast_scale_points_to_proficiency,
    prev_pm3_scale,
    prev_pm3_level_int,
    prev_pm3_sublevel_name,
    prev_pm3_sublevel_number,
    scale_for_growth_prev_pm3,
    fldoe_dynamic_percentile_rank,
    reporting_category,
    category_performance,
    is_ese,
    is_new_to_kipp,
    is_current_academic_year,
    is_prev_pm3_proficient,
    is_low_25,
    is_fldoe_growth,
    rn_test_fast,

    -- PM1 until the first FAST score of the year loads
    if(
        administration_window = coalesce(latest_window, 'PM1'), true, false
    ) as is_latest_window,

    -- sublevels 6, 7 and 8 are Levels 3, 4 and 5
    case
        when is_fldoe_growth or scale_score is null or prev_pm3_scale is null
        then null
        when prev_pm3_sublevel_number <= 5
        then scale_for_growth_prev_pm3 - scale_score
        when prev_pm3_sublevel_number in (6, 7)
        then greatest(prev_pm3_scale + 1, prev_pm3_sublevel_scale_low) - scale_score
        when prev_pm3_sublevel_number = 8
        then prev_pm3_sublevel_scale_low - scale_score
    end as points_to_learning_gain,
from scored
