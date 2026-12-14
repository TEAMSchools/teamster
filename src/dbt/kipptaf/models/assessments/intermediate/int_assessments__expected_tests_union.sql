with
    state_tests as (
        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            assessment_type,
            module_code,
            administration_period,
            illuminate_subject,
            score_source,

            -- twin of fct_assessment_scores_enrollment_scoped's state_union filter
            score_source = 'state_fl'
            or academic_year
            >= {{ var("current_academic_year") - 7 }} as is_in_scores_fact_scope,
        from {{ ref("int_assessments__state_expected_tests") }}
    ),

    -- int_assessments__goals' rows, keyed as dim_assessment_goals keys them
    goals as (
        select
            goal_scope,
            academic_year,
            school_id,
            grade_level,
            state_assessment_code,
            illuminate_subject_area,
            module_type,
            administration_period,
            response_type_code,

            {{
                assessment_goal_key(
                    "goal_scope",
                    "academic_year",
                    "school_id",
                    "state_assessment_code",
                    "grade_level",
                    "illuminate_subject_area",
                    "module_type",
                    "administration_period",
                    "response_type_code",
                )
            }} as assessment_goal_key,
        from {{ ref("int_assessments__goals") }}
    ),

    -- 1 row per expected measure, and 1 round row with a null level
    dibels_pm as (
        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            expected_round_label,
            expected_measure_standard as response_type_code,

            logical_or(model_type = 'Internal') as is_internal_expected,
            logical_or(model_type = 'Aimline') as is_aimline_expected,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        group by
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            expected_round_label,
            expected_measure_standard

        union all

        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            expected_round_label,

            cast(null as string) as response_type_code,

            logical_or(model_type = 'Internal') as is_internal_expected,
            logical_or(model_type = 'Aimline') as is_aimline_expected,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        group by
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            expected_round_label
    ),

    -- the aimline cohort is set per student and season on Aimline rows only;
    -- rn_round = 1 gives 1 Aimline row per student and round
    dibels_pm_aimline_cohorts as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            expected_round_label,
            aimline_cohort_level,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        where model_type = 'Aimline' and rn_round = 1
    )

-- The expected internal tests are the score anchors' internal rows: 1 per
-- student and canonical test, replacements and undated tests excluded. The
-- administration key reads module_code and academic_year_clean from the
-- members model on the canonical id, as the scores fact does (marts
-- CLAUDE.md, hash-change discipline).
select
    'internal' as expectation_family,

    s.student_number,
    s._dbt_source_project,

    {{ extract_region("s") }} as region,

    a.academic_year_clean as academic_year,

    s.source as admin_source,

    a.module_code as admin_module_code,

    c.administered_date as admin_administered_date,

    a.academic_year_clean as admin_academic_year,

    s._dbt_source_project as admin_source_project,

    cast(null as string) as admin_period,

    s.canonical_assessment_id as admin_source_assessment_id,

    cast(null as string) as admin_test_type,
    cast(null as string) as response_type_code,

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    a.module_type,

    g.assessment_goal_key,

    cast(null as bool) as is_internal_expected,
    cast(null as bool) as is_aimline_expected,
    cast(null as string) as aimline_cohort_level,
from {{ ref("int_assessments__score_anchors") }} as s
inner join
    {{ ref("int_assessments__assessments_members") }} as a
    on s.source = a.source
    and s.canonical_assessment_id = a.assessment_id
inner join
    {{ ref("int_assessments__assessments_canonical") }} as c
    on s.source = c.source
    and s.canonical_assessment_id = c.canonical_assessment_id
left join
    {{ ref("int_assessments__resolved_section_enrollments") }} as rs
    on s.student_number = rs.student_number
    and s.source = rs.source
    and s.canonical_assessment_id = rs.canonical_assessment_id
    and s._dbt_source_project = rs._dbt_source_project
    and rs.source_type = 'internal'
-- the goal for the student's grade and the test's module type; a module with
-- no type takes the goal row with no module type
left join
    goals as g
    on a.module_type is not distinct from g.module_type
    and rs.powerschool_school_id = g.school_id
    and rs.enrollment_academic_year = g.academic_year
    and rs.grade_level = g.grade_level
    and rs.subject_area = g.illuminate_subject_area
    and g.goal_scope = 'internal'
where s.source_type = 'internal'

union all

select
    'dibels' as expectation_family,

    w.student_number,
    w._dbt_source_project,
    w.region,
    w.academic_year,

    -- DIBELS administrations are keyed on the benchmark Composite
    'dibels' as admin_source,
    'Composite' as admin_module_code,

    cast(null as date) as admin_administered_date,

    w.academic_year as admin_academic_year,
    w._dbt_source_project as admin_source_project,
    w.expected_test as admin_period,

    cast(null as int64) as admin_source_assessment_id,
    -- DIBELS test_type, an administration key input: keep in step across models
    'Benchmark' as admin_test_type,

    cast(null as string) as response_type_code,

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    cast(null as string) as module_type,

    g.assessment_goal_key,

    cast(null as bool) as is_internal_expected,
    cast(null as bool) as is_aimline_expected,
    cast(null as string) as aimline_cohort_level,
from {{ ref("int_assessments__benchmark_expected_tests") }} as w
left join
    {{ ref("int_assessments__resolved_section_enrollments") }} as rs
    on w.student_number = rs.student_number
    and w.academic_year = rs.academic_year
    and w.expected_test = rs.administration_period
    and w._dbt_source_project = rs._dbt_source_project
    and rs.source_type = 'dibels'
-- DIBELS goals are set per school, grade and benchmark window
left join
    goals as g
    on w.academic_year = g.academic_year
    and w.expected_test = g.administration_period
    and rs.powerschool_school_id = g.school_id
    and rs.grade_level = g.grade_level
    and g.goal_scope = 'dibels'
where w.rn_student_window = 1

union all

select
    'state' as expectation_family,

    e.student_number,
    e._dbt_source_project,
    e.region,
    e.academic_year,
    e.assessment_type as admin_source,
    e.module_code as admin_module_code,

    cast(null as date) as admin_administered_date,

    e.academic_year as admin_academic_year,
    e._dbt_source_project as admin_source_project,
    e.administration_period as admin_period,

    cast(null as int64) as admin_source_assessment_id,
    cast(null as string) as admin_test_type,
    cast(null as string) as response_type_code,

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    cast(null as string) as module_type,

    g.assessment_goal_key,

    cast(null as bool) as is_internal_expected,
    cast(null as bool) as is_aimline_expected,
    cast(null as string) as aimline_cohort_level,
from state_tests as e
-- the resolver keys state scores on the Illuminate subject, not module code
left join
    {{ ref("int_assessments__resolved_section_enrollments") }} as rs
    on e.student_number = rs.student_number
    and e._dbt_source_project = rs._dbt_source_project
    and e.academic_year = rs.academic_year
    and e.administration_period = rs.administration_period
    and e.illuminate_subject = rs.subject_area
    and rs.source_type in ('state_nj', 'state_fl')
-- state goals are keyed on the state test code, not on subject and grade
left join
    goals as g
    on e.module_code = g.state_assessment_code
    and rs.powerschool_school_id = g.school_id
    and rs.enrollment_academic_year = g.academic_year
    and g.goal_scope = 'state'
where e.is_in_scores_fact_scope

union all

select
    'dibels_pm' as expectation_family,

    p.student_number,
    p._dbt_source_project,
    p.region,
    p.academic_year,

    -- DIBELS administrations are keyed on the benchmark Composite
    'dibels' as admin_source,
    'Composite' as admin_module_code,

    cast(null as date) as admin_administered_date,

    p.academic_year as admin_academic_year,
    p._dbt_source_project as admin_source_project,
    p.expected_round_label as admin_period,

    cast(null as int64) as admin_source_assessment_id,
    -- DIBELS test_type, an administration key input: keep in step across models
    'Progress Monitoring' as admin_test_type,

    p.response_type_code,

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    cast(null as string) as module_type,

    -- only the internal method sets PM goals
    if(p.is_internal_expected, g.assessment_goal_key, null) as assessment_goal_key,

    p.is_internal_expected,
    p.is_aimline_expected,
    ac.aimline_cohort_level,
from dibels_pm as p
-- a round with no resolved section is dropped, not sent to the student-scoped
-- bridge
inner join
    {{ ref("int_assessments__resolved_section_enrollments") }} as rs
    on p.student_number = rs.student_number
    and p.academic_year = rs.academic_year
    and p.expected_round_label = rs.administration_period
    and p._dbt_source_project = rs._dbt_source_project
    and rs.source_type = 'dibels_pm'
-- PM goals are set per school, grade, round and measure
left join
    goals as g
    on p.academic_year = g.academic_year
    and p.expected_round_label = g.administration_period
    and p.response_type_code = g.response_type_code
    and rs.powerschool_school_id = g.school_id
    and rs.grade_level = g.grade_level
    and g.goal_scope = 'dibels_pm'
left join
    dibels_pm_aimline_cohorts as ac
    on p.student_number = ac.student_number
    and p._dbt_source_project = ac._dbt_source_project
    and p.academic_year = ac.academic_year
    and p.expected_round_label = ac.expected_round_label
