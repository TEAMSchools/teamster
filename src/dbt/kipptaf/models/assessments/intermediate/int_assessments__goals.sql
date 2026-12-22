with
    module_types as (
        -- grain projection, not dup-masking: 1 row per module type
        select distinct module_type, 'internal' as goal_scope,
        from {{ ref("int_assessments__assessments_members") }}

        union all

        -- a state goal takes no module type
        select cast(null as string) as module_type, 'state' as goal_scope,
    ),

    academic_goals as (
        select
            academic_year,
            school_id,
            region,
            grade_level,
            state_assessment_code,
            illuminate_subject_area,
            grade_goal,
            school_goal,
            region_goal,
            organization_goal,
            grade_band_goal,
            assessment_band_goal,
            qa_goal,

            array_agg(grade_level) over (
                partition by academic_year, school_id, illuminate_subject_area
            ) as subject_grade_levels,
        from {{ ref("int_assessments__academic_goals") }}
    ),

    -- 1 read of the goals feeds the state rows, the internal rows, and the
    -- grades 9 to 12 an every-grade high school goal covers
    academic_goal_candidates as (
        select
            a.academic_year,
            a.school_id,
            a.region,
            a.state_assessment_code,
            a.illuminate_subject_area,
            a.grade_goal,
            a.school_goal,
            a.region_goal,
            a.organization_goal,
            a.grade_band_goal,
            a.assessment_band_goal,
            a.qa_goal,

            c.goal_scope,

            coalesce(c.hs_grade, a.grade_level) as grade_level,

            case
                -- state goals: every row with a state test
                when c.goal_scope = 'state'
                then a.state_assessment_code is not null
                -- internal goals need a subject
                when a.illuminate_subject_area is null
                then false
                -- internal goals for a set grade
                when c.hs_grade is null
                then a.grade_level is not null
                -- internal goals copied to HS grades 9-12 come only from
                -- grade-less rows
                when a.grade_level is not null
                then false
                -- a null year matches no grade's own goal
                when a.academic_year is null
                then true
                -- the grade's own goal wins
                when c.hs_grade in unnest(a.subject_grade_levels)
                then false
                else true
            end as is_goal_row,
        from academic_goals as a
        cross join
            unnest(
                [
                    struct('state' as goal_scope, cast(null as int64) as hs_grade),
                    struct('internal' as goal_scope, cast(null as int64) as hs_grade),
                    struct('internal' as goal_scope, 9 as hs_grade),
                    struct('internal' as goal_scope, 10 as hs_grade),
                    struct('internal' as goal_scope, 11 as hs_grade),
                    struct('internal' as goal_scope, 12 as hs_grade)
                ]
            ) as c
    ),

    academic_goal_rules as (
        select
            g.academic_year,
            g.school_id,
            g.region,
            g.grade_level,
            g.state_assessment_code,
            g.illuminate_subject_area,
            g.grade_goal,
            g.school_goal,
            g.region_goal,
            g.organization_goal,
            g.grade_band_goal,
            g.assessment_band_goal,
            g.qa_goal,
            g.goal_scope,

            mt.module_type,

            r.goal as rule_goal,

            if(
                g.goal_scope = 'internal', coalesce(r.goal_offset, 0), null
            ) as rule_offset,

            -- the DDI quarterly modules, held to the quarterly assessment goal
            if(
                mt.module_type in ('QA', 'CRQ', 'MQQ'), g.qa_goal, null
            ) as quarterly_goal_for_module,
        from academic_goal_candidates as g
        inner join module_types as mt on g.goal_scope = mt.goal_scope
        -- a null-subject rule covers every subject; overlapping rules, a
        -- subject rule and an all-subject rule included, are dropped upstream,
        -- so at most 1 matches
        left join
            {{ ref("int_assessments__module_goal_rules") }} as r
            on g.region = r.region
            and g.grade_level between r.grade_min and r.grade_max
            and mt.module_type = r.module_type
            and coalesce(r.illuminate_subject_area, g.illuminate_subject_area)
            = g.illuminate_subject_area
        where g.is_goal_row
    ),

    dibels_pm_goals as (
        select
            *,

            {{ dibels_pm_round_label("admin_season", "round_number") }}
            as administration_period,
        from {{ ref("stg_google_sheets__dibels_pm_goals") }}
        where pm_goal_include is null
    ),

    dibels_goals as (
        select
            g.academic_year,
            g.region,
            g.assessment_grade_int as grade_level,
            g.period as administration_period,
            g.n_admin_season_school_gl_at_above_expected
            as school_students_needed_count,
            g.n_admin_season_school_gl_at_above_expected_iep
            as school_students_needed_count_iep,
            g.n_admin_season_school_gl_at_above_expected_mll
            as school_students_needed_count_mll,

            r.region_all as region_students_needed_count,
            r.region_iep as region_students_needed_count_iep,
            r.region_mll as region_students_needed_count_mll,

            l.powerschool_school_id as school_id,
            l.location_key,
            l.dagster_code_location as code_location,

            cast(null as string) as response_type_code,
            cast(null as int64) as starting_score_goal,
            cast(null as int64) as round_growth_goal,
            cast(null as float64) as cumulative_growth_goal,
            cast(null as float64) as benchmark_goal,
            cast(null as float64) as benchmark_goal_padded,

            'dibels' as goal_scope,

            -- DIBELS test_type, an administration key input: keep in step
            -- across models
            'Benchmark' as test_type,
        from {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
        left join
            {{ ref("int_google_sheets__dibels_bm_goals_region_rollup") }} as r
            on g.academic_year = r.academic_year
            and g.region = r.region
            and g.assessment_grade_int = r.grade_level
            and g.period = r.administration_period
        -- drops a school the locations sheet lacks on purpose; the goals sheet's
        -- school relationships test names it
        inner join
            {{ ref("stg_google_sheets__people__locations") }} as l
            on g.school = l.abbreviation

        union all

        select
            g.academic_year,
            g.region,
            g.assessment_grade_int as grade_level,
            g.administration_period,

            cast(null as int64) as school_students_needed_count,
            cast(null as int64) as school_students_needed_count_iep,
            cast(null as int64) as school_students_needed_count_mll,
            cast(null as int64) as region_students_needed_count,
            cast(null as int64) as region_students_needed_count_iep,
            cast(null as int64) as region_students_needed_count_mll,
            cast(null as int64) as school_id,
            cast(null as string) as location_key,

            e.code_location,

            g.measure_standard as response_type_code,
            g.starting_words as starting_score_goal,
            g.round_growth_words_goal as round_growth_goal,
            g.cumulative_growth_words as cumulative_growth_goal,
            g.benchmark_goal,
            g.benchmark_goal_padded,

            'dibels_pm' as goal_scope,

            -- DIBELS test_type, an administration key input: keep in step
            -- across models
            'Progress Monitoring' as test_type,
        from dibels_pm_goals as g
        -- keeps only the measures the internal method expects in that round;
        -- the sheet is unique on these keys among live PM rows
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as e
            on g.academic_year = e.academic_year
            and g.region = e.region
            and g.assessment_grade_int = e.grade
            and g.admin_season = e.admin_season
            and g.round_number = e.round_number
            and g.measure_standard = e.expected_measure_standard
            and e.assessment_type = 'PM'
            and e.is_tested
    ),

    -- KIPP Forward's college-entrance goals, set network-wide. A by-grade
    -- threshold the sheet states no goal for at that grade carries no grade
    -- and only repeats the all-grades row, so it is not a stated goal.
    college_goal_rows as (
        select
            academic_year,
            test_type,
            grade_level,
            expected_scope,
            expected_subject_area,
            expected_goal_subtype,
            expected_goal_type,
            expected_metric_goal,
            expected_min_score,

            goal_branch = 'All Grades' or grade_level is not null as is_stated_goal,
        from {{ ref("int_google_sheets__kippfwd__goals_unpivot") }}
    ),

    college_goals as (
        select
            academic_year,
            test_type,
            expected_scope as category,
            expected_subject_area as subject_area,
            expected_goal_subtype as goal_metric,
            expected_goal_type,
            expected_metric_goal as organization_goal,

            cast(grade_level as int64) as grade_level,
            cast(expected_min_score as float64) as min_score,

            'college' as goal_scope,
        from college_goal_rows
        where is_stated_goal
    )

select
    academic_year,
    school_id,
    region,
    grade_level,
    state_assessment_code,
    illuminate_subject_area,
    grade_goal,
    school_goal,
    region_goal,
    organization_goal,
    grade_band_goal,
    assessment_band_goal,
    goal_scope,
    qa_goal as quarterly_assessment_goal,

    cast(null as string) as location_key,
    cast(null as string) as code_location,

    module_type,

    cast(null as string) as administration_period,

    coalesce(
        rule_goal, quarterly_goal_for_module, grade_goal + rule_offset
    ) as grade_goal_differentiated,
    coalesce(
        rule_goal, quarterly_goal_for_module, school_goal + rule_offset
    ) as school_goal_differentiated,
    coalesce(
        rule_goal, quarterly_goal_for_module, region_goal + rule_offset
    ) as region_goal_differentiated,

    cast(null as int64) as school_students_needed_count,
    cast(null as int64) as school_students_needed_count_iep,
    cast(null as int64) as school_students_needed_count_mll,
    cast(null as int64) as region_students_needed_count,
    cast(null as int64) as region_students_needed_count_iep,
    cast(null as int64) as region_students_needed_count_mll,
    cast(null as string) as response_type_code,
    cast(null as string) as test_type,
    cast(null as int64) as starting_score_goal,
    cast(null as int64) as round_growth_goal,
    cast(null as float64) as cumulative_growth_goal,
    cast(null as float64) as benchmark_goal,
    cast(null as float64) as benchmark_goal_padded,
    cast(null as string) as category,
    cast(null as string) as goal_metric,
from academic_goal_rules

union all

select
    academic_year,
    school_id,
    region,
    grade_level,

    cast(null as string) as state_assessment_code,
    cast(null as string) as illuminate_subject_area,
    cast(null as float64) as grade_goal,
    cast(null as float64) as school_goal,
    cast(null as float64) as region_goal,
    cast(null as float64) as organization_goal,
    cast(null as float64) as grade_band_goal,
    cast(null as float64) as assessment_band_goal,

    goal_scope,

    cast(null as float64) as quarterly_assessment_goal,

    location_key,
    code_location,

    cast(null as string) as module_type,

    administration_period,

    cast(null as float64) as grade_goal_differentiated,
    cast(null as float64) as school_goal_differentiated,
    cast(null as float64) as region_goal_differentiated,

    school_students_needed_count,
    school_students_needed_count_iep,
    school_students_needed_count_mll,
    region_students_needed_count,
    region_students_needed_count_iep,
    region_students_needed_count_mll,
    response_type_code,
    test_type,
    starting_score_goal,
    round_growth_goal,
    cumulative_growth_goal,
    benchmark_goal,
    benchmark_goal_padded,

    cast(null as string) as category,
    cast(null as string) as goal_metric,
from dibels_goals

union all

select
    academic_year,

    cast(null as int64) as school_id,
    cast(null as string) as region,

    grade_level,

    cast(null as string) as state_assessment_code,

    subject_area as illuminate_subject_area,

    cast(null as float64) as grade_goal,
    cast(null as float64) as school_goal,
    cast(null as float64) as region_goal,

    organization_goal,

    cast(null as float64) as grade_band_goal,
    cast(null as float64) as assessment_band_goal,

    goal_scope,

    cast(null as float64) as quarterly_assessment_goal,
    cast(null as string) as location_key,
    cast(null as string) as code_location,
    cast(null as string) as module_type,
    cast(null as string) as administration_period,
    cast(null as float64) as grade_goal_differentiated,
    cast(null as float64) as school_goal_differentiated,
    cast(null as float64) as region_goal_differentiated,
    cast(null as int64) as school_students_needed_count,
    cast(null as int64) as school_students_needed_count_iep,
    cast(null as int64) as school_students_needed_count_mll,
    cast(null as int64) as region_students_needed_count,
    cast(null as int64) as region_students_needed_count_iep,
    cast(null as int64) as region_students_needed_count_mll,
    cast(null as string) as response_type_code,

    test_type,

    cast(null as int64) as starting_score_goal,
    cast(null as int64) as round_growth_goal,
    cast(null as float64) as cumulative_growth_goal,

    if(expected_goal_type = 'Benchmark', min_score, null) as benchmark_goal,

    cast(null as float64) as benchmark_goal_padded,

    category,
    goal_metric,
from college_goals
