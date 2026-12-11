with
    module_types as (
        -- grain projection, not dup-masking: 1 row per module type
        select distinct module_type,
        from {{ ref("int_assessments__assessments_members") }}
    ),

    internal_grades as (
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
        from {{ ref("int_assessments__academic_goals") }}
        where illuminate_subject_area is not null and grade_level is not null

        union all

        -- a high school goal set for every grade covers grades 9 to 12 that
        -- the sheet gives no goal of their own
        select
            a.academic_year,
            a.school_id,
            a.region,
            hs_grade as grade_level,
            a.state_assessment_code,
            a.illuminate_subject_area,
            a.grade_goal,
            a.school_goal,
            a.region_goal,
            a.organization_goal,
            a.grade_band_goal,
            a.assessment_band_goal,
            a.qa_goal,
        from {{ ref("int_assessments__academic_goals") }} as a
        cross join unnest(generate_array(9, 12)) as hs_grade
        left join
            {{ ref("int_assessments__academic_goals") }} as e
            on a.academic_year = e.academic_year
            and a.school_id = e.school_id
            and a.illuminate_subject_area = e.illuminate_subject_area
            and hs_grade = e.grade_level
        where
            a.illuminate_subject_area is not null
            and a.grade_level is null
            and e.school_id is null
    ),

    internal_rules as (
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

            mt.module_type,

            -- overlapping rules are dropped upstream, so at most 1 matches
            coalesce(rs.goal, ra.goal) as rule_goal,
            coalesce(rs.goal_offset, ra.goal_offset, 0) as rule_offset,

            -- the DDI quarterly modules, held to the quarterly assessment goal
            if(
                mt.module_type in ('QA', 'CRQ', 'MQQ'), g.qa_goal, null
            ) as quarterly_goal_for_module,
        from internal_grades as g
        cross join module_types as mt
        left join
            {{ ref("int_assessments__module_goal_rules") }} as rs
            on g.region = rs.region
            and g.illuminate_subject_area = rs.illuminate_subject_area
            and g.grade_level between rs.grade_min and rs.grade_max
            and mt.module_type = rs.module_type
        left join
            {{ ref("int_assessments__module_goal_rules") }} as ra
            on g.region = ra.region
            and g.grade_level between ra.grade_min and ra.grade_max
            and mt.module_type = ra.module_type
            and ra.illuminate_subject_area is null
    ),

    dibels as (
        select
            g.academic_year,
            g.region,
            g.period as administration_period,
            g.n_admin_season_school_gl_at_above_expected
            as school_students_needed_count,
            g.n_admin_season_school_gl_at_above_expected_iep
            as school_students_needed_count_iep,
            g.n_admin_season_school_gl_at_above_expected_mll
            as school_students_needed_count_mll,
            g.assessment_grade_int as grade_level,

            l.powerschool_school_id as school_id,
            l.location_key,
            l.dagster_code_location as code_location,

            r.region_all as region_students_needed_count,
            r.region_iep as region_students_needed_count_iep,
            r.region_mll as region_students_needed_count_mll,
        from {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
        -- drops a school the locations sheet lacks on purpose; the goals
        -- sheet's school relationships test names it
        inner join
            {{ ref("stg_google_sheets__people__locations") }} as l
            on g.school = l.abbreviation
        left join
            {{ ref("int_google_sheets__dibels_bm_goals_region_rollup") }} as r
            on g.academic_year = r.academic_year
            and g.region = r.region
            and g.assessment_grade_int = r.grade_level
            and g.period = r.administration_period
    ),

    dibels_pm_goals as (
        select
            *,

            -- twin of int_assessments__dibels_pm_expected.expected_round_label,
            -- an administration key input: keep in step
            format('%s: R%d', admin_season, round_number) as administration_period,
        from {{ ref("stg_google_sheets__dibels_pm_goals") }}
        where pm_goal_include is null
    ),

    -- grain projection, not dup-masking: 1 row per round the internal method
    -- expects, the rounds dim_assessment_administrations holds
    internal_pm_rounds as (
        select distinct academic_year, region, expected_round_label,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        where model_type = 'Internal'
    ),

    dibels_pm as (
        select
            g.academic_year,
            g.region,
            g.assessment_grade_int as grade_level,
            g.measure_standard as response_type_code,
            g.starting_words as starting_score_goal,
            g.round_growth_words_goal as round_growth_goal,
            g.cumulative_growth_words as cumulative_growth_goal,
            g.benchmark_goal,
            g.benchmark_goal_padded,
            g.administration_period,

            s.ps_schoolid as school_id,

            l.location_key,
            l.dagster_code_location as code_location,
        from dibels_pm_goals as g
        -- a round the internal method does not expect has no administration
        inner join
            internal_pm_rounds as r
            on g.academic_year = r.academic_year
            and g.region = r.region
            and g.administration_period = r.expected_round_label
        -- the sheet sets goals by region; every school with the grade holds them
        inner join
            {{ ref("int_students__school_directory") }} as s
            on g.academic_year = s.academic_year
            and g.region = s.region
            and g.assessment_grade_int = s.grade_level
            and s.school_source != 'finalsite'
            and s.school_level_alt != 'HS'
        inner join
            {{ ref("stg_google_sheets__people__locations") }} as l
            on s.school_short_name = l.abbreviation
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

    'state' as goal_scope,

    qa_goal as quarterly_assessment_goal,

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
    cast(null as string) as test_type,
    cast(null as int64) as starting_score_goal,
    cast(null as int64) as round_growth_goal,
    cast(null as float64) as cumulative_growth_goal,
    cast(null as float64) as benchmark_goal,
    cast(null as float64) as benchmark_goal_padded,
from {{ ref("int_assessments__academic_goals") }}
where state_assessment_code is not null

union all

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

    'internal' as goal_scope,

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
from internal_rules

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

    'dibels' as goal_scope,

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

    cast(null as string) as response_type_code,

    -- DIBELS test_type, an administration key input: keep in step across models
    'Benchmark' as test_type,

    cast(null as int64) as starting_score_goal,
    cast(null as int64) as round_growth_goal,
    cast(null as float64) as cumulative_growth_goal,
    cast(null as float64) as benchmark_goal,
    cast(null as float64) as benchmark_goal_padded,
from dibels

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

    'dibels_pm' as goal_scope,

    cast(null as float64) as quarterly_assessment_goal,

    location_key,
    code_location,

    cast(null as string) as module_type,

    administration_period,

    cast(null as float64) as grade_goal_differentiated,
    cast(null as float64) as school_goal_differentiated,
    cast(null as float64) as region_goal_differentiated,
    cast(null as int64) as school_students_needed_count,
    cast(null as int64) as school_students_needed_count_iep,
    cast(null as int64) as school_students_needed_count_mll,
    cast(null as int64) as region_students_needed_count,
    cast(null as int64) as region_students_needed_count_iep,
    cast(null as int64) as region_students_needed_count_mll,

    response_type_code,

    -- DIBELS test_type, an administration key input: keep in step across models
    'Progress Monitoring' as test_type,

    starting_score_goal,
    round_growth_goal,
    cumulative_growth_goal,
    benchmark_goal,
    benchmark_goal_padded,
from dibels_pm
