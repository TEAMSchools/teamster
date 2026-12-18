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

    -- int_assessments__goals' rows, keyed as dim_assessment_goals keys them. A
    -- lookup_ column a scope does not match on holds 0, '' or null (module_type,
    -- matched with is not distinct from), as the expectations' lookup_ columns
    -- do for that scope, so it always matches. Change these if() calls and that
    -- family's lookup_ columns in expectations together.
    goals as (
        select
            goal_scope,
            academic_year,

            if(goal_scope = 'dibels_pm', 0, school_id) as lookup_school_id,
            if(goal_scope = 'state', 0, grade_level) as lookup_grade_level,
            if(
                goal_scope = 'internal', illuminate_subject_area, ''
            ) as lookup_subject_area,
            if(goal_scope = 'internal', module_type, null) as lookup_module_type,
            if(
                goal_scope in ('dibels', 'dibels_pm'), administration_period, ''
            ) as lookup_administration_period,
            if(
                goal_scope = 'state', state_assessment_code, ''
            ) as lookup_state_assessment_code,
            if(goal_scope = 'dibels_pm', region, '') as lookup_region,
            if(
                goal_scope = 'dibels_pm', response_type_code, ''
            ) as lookup_response_type_code,

            {{
                assessment_goal_key(
                    "goal_scope",
                    "academic_year",
                    "region",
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
            aimline_cohort_level,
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
            aimline_cohort_level,
            expected_measure_standard

        union all

        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            expected_round_label,
            aimline_cohort_level,

            cast(null as string) as response_type_code,

            logical_or(model_type = 'Internal') as is_internal_expected,
            logical_or(model_type = 'Aimline') as is_aimline_expected,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        group by
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            expected_round_label,
            aimline_cohort_level
    ),

    -- each family's rows with the goal inputs its rule matches on (lookup_)
    expectations as (
        -- The expected internal tests are the score anchors' internal rows: 1
        -- per student and canonical test, replacements and undated tests
        -- excluded. The administration key's module_code and
        -- academic_year_clean match the scores fact's read of members on the
        -- canonical id: canonical takes them from that same member row (marts
        -- CLAUDE.md, hash-change discipline).
        select
            'internal' as expectation_family,

            s.student_number,
            s._dbt_source_project,

            {{ extract_region("s") }} as region,

            c.academic_year_clean as academic_year,

            s.source as admin_source,

            c.module_code as admin_module_code,

            c.administered_date as admin_administered_date,

            c.academic_year_clean as admin_academic_year,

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

            c.module_type,

            cast(null as bool) as is_internal_expected,
            cast(null as bool) as is_aimline_expected,
            cast(null as string) as aimline_cohort_level,

            -- the goal for the student's grade and the test's module type; a
            -- module with no type takes the goal row with no module type
            true as is_goal_expected,
            rs.enrollment_academic_year as lookup_academic_year,
            rs.powerschool_school_id as lookup_school_id,
            rs.grade_level as lookup_grade_level,
            rs.subject_area as lookup_subject_area,
            c.module_type as lookup_module_type,
            '' as lookup_administration_period,
            '' as lookup_state_assessment_code,
            '' as lookup_region,
            '' as lookup_response_type_code,
        from {{ ref("int_assessments__score_anchors") }} as s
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
            -- DIBELS test_type, an administration key input: keep in step
            -- across models
            'Benchmark' as admin_test_type,

            cast(null as string) as response_type_code,

            rs.section_enrollment_id,
            rs.section_enrollment_source_project,
            rs.powerschool_school_id,
            rs.grade_level,
            rs.enrollment_academic_year,
            rs.subject_area,

            cast(null as string) as module_type,
            cast(null as bool) as is_internal_expected,
            cast(null as bool) as is_aimline_expected,
            cast(null as string) as aimline_cohort_level,

            -- DIBELS goals are set per school, grade and benchmark window
            true as is_goal_expected,
            w.academic_year as lookup_academic_year,
            rs.powerschool_school_id as lookup_school_id,
            rs.grade_level as lookup_grade_level,
            '' as lookup_subject_area,
            cast(null as string) as lookup_module_type,
            w.expected_test as lookup_administration_period,
            '' as lookup_state_assessment_code,
            '' as lookup_region,
            '' as lookup_response_type_code,
        from {{ ref("int_assessments__benchmark_expected_tests") }} as w
        left join
            {{ ref("int_assessments__resolved_section_enrollments") }} as rs
            on w.student_number = rs.student_number
            and w.academic_year = rs.academic_year
            and w.expected_test = rs.administration_period
            and w._dbt_source_project = rs._dbt_source_project
            and rs.source_type = 'dibels'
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
            cast(null as bool) as is_internal_expected,
            cast(null as bool) as is_aimline_expected,
            cast(null as string) as aimline_cohort_level,

            -- state goals are keyed on the state test code, not on subject and
            -- grade
            true as is_goal_expected,
            rs.enrollment_academic_year as lookup_academic_year,
            rs.powerschool_school_id as lookup_school_id,
            0 as lookup_grade_level,
            '' as lookup_subject_area,
            cast(null as string) as lookup_module_type,
            '' as lookup_administration_period,
            e.module_code as lookup_state_assessment_code,
            '' as lookup_region,
            '' as lookup_response_type_code,
        from state_tests as e
        -- the resolver keys state scores on the Illuminate subject, not module
        -- code
        left join
            {{ ref("int_assessments__resolved_section_enrollments") }} as rs
            on e.student_number = rs.student_number
            and e._dbt_source_project = rs._dbt_source_project
            and e.academic_year = rs.academic_year
            and e.administration_period = rs.administration_period
            and e.illuminate_subject = rs.subject_area
            and rs.source_type in ('state_nj', 'state_fl')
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
            -- DIBELS test_type, an administration key input: keep in step
            -- across models
            'Progress Monitoring' as admin_test_type,

            p.response_type_code,

            rs.section_enrollment_id,
            rs.section_enrollment_source_project,
            rs.powerschool_school_id,
            rs.grade_level,
            rs.enrollment_academic_year,
            rs.subject_area,

            cast(null as string) as module_type,

            p.is_internal_expected,
            p.is_aimline_expected,
            p.aimline_cohort_level,

            -- PM goals are set per region, grade, round and measure, and only
            -- the internal method sets them
            p.is_internal_expected as is_goal_expected,
            p.academic_year as lookup_academic_year,
            0 as lookup_school_id,
            rs.grade_level as lookup_grade_level,
            '' as lookup_subject_area,
            cast(null as string) as lookup_module_type,
            p.expected_round_label as lookup_administration_period,
            '' as lookup_state_assessment_code,
            p.region as lookup_region,
            p.response_type_code as lookup_response_type_code,
        from dibels_pm as p
        -- a round with no resolved section is dropped, not sent to the
        -- student-scoped bridge
        inner join
            {{ ref("int_assessments__resolved_section_enrollments") }} as rs
            on p.student_number = rs.student_number
            and p.academic_year = rs.academic_year
            and p.expected_round_label = rs.administration_period
            and p._dbt_source_project = rs._dbt_source_project
            and rs.source_type = 'dibels_pm'
    )

select
    e.expectation_family,
    e.student_number,
    e._dbt_source_project,
    e.region,
    e.academic_year,
    e.admin_source,
    e.admin_module_code,
    e.admin_administered_date,
    e.admin_academic_year,
    e.admin_source_project,
    e.admin_period,
    e.admin_source_assessment_id,
    e.admin_test_type,
    e.response_type_code,
    e.section_enrollment_id,
    e.section_enrollment_source_project,
    e.powerschool_school_id,
    e.grade_level,
    e.enrollment_academic_year,
    e.subject_area,
    e.module_type,

    if(e.is_goal_expected, g.assessment_goal_key, null) as assessment_goal_key,

    e.is_internal_expected,
    e.is_aimline_expected,
    e.aimline_cohort_level,
from expectations as e
-- goals read once for all 4 families: each family matches on its lookup_
-- columns, and the rest hold the same constant on both sides
left join
    goals as g
    on e.expectation_family = g.goal_scope
    and e.lookup_academic_year = g.academic_year
    and e.lookup_school_id = g.lookup_school_id
    and e.lookup_grade_level = g.lookup_grade_level
    and e.lookup_subject_area = g.lookup_subject_area
    and e.lookup_module_type is not distinct from g.lookup_module_type
    and e.lookup_administration_period = g.lookup_administration_period
    and e.lookup_state_assessment_code = g.lookup_state_assessment_code
    and e.lookup_region = g.lookup_region
    and e.lookup_response_type_code = g.lookup_response_type_code
