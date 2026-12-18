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

    -- int_assessments__goals' rows, keyed as dim_assessment_goals keys them,
    -- with the lookup key each family's expectations join on
    goals as (
        select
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

            case
                goal_scope
                when 'internal'
                then
                    {{
                        assessment_goal_lookup_key(
                            "internal",
                            "academic_year",
                            school_id="school_id",
                            grade_level="grade_level",
                            subject_area="illuminate_subject_area",
                            module_type="module_type",
                        )
                    }}
                when 'dibels'
                then
                    {{
                        assessment_goal_lookup_key(
                            "dibels",
                            "academic_year",
                            school_id="school_id",
                            grade_level="grade_level",
                            administration_period="administration_period",
                        )
                    }}
                when 'state'
                then
                    {{
                        assessment_goal_lookup_key(
                            "state",
                            "academic_year",
                            school_id="school_id",
                            state_assessment_code="state_assessment_code",
                        )
                    }}
                when 'dibels_pm'
                then
                    {{
                        assessment_goal_lookup_key(
                            "dibels_pm",
                            "academic_year",
                            region="region",
                            grade_level="grade_level",
                            administration_period="administration_period",
                            response_type_code="response_type_code",
                        )
                    }}
            end as goal_lookup_key,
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

    -- each family's rows with the goal lookup key its rule matches on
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

            {{
                assessment_goal_lookup_key(
                    "internal",
                    "rs.enrollment_academic_year",
                    school_id="rs.powerschool_school_id",
                    grade_level="rs.grade_level",
                    subject_area="rs.subject_area",
                    module_type="c.module_type",
                )
            }} as goal_lookup_key,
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

            {{
                assessment_goal_lookup_key(
                    "dibels",
                    "w.academic_year",
                    school_id="rs.powerschool_school_id",
                    grade_level="rs.grade_level",
                    administration_period="w.expected_test",
                )
            }} as goal_lookup_key,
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

            {{
                assessment_goal_lookup_key(
                    "state",
                    "rs.enrollment_academic_year",
                    school_id="rs.powerschool_school_id",
                    state_assessment_code="e.module_code",
                )
            }} as goal_lookup_key,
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

            {{
                assessment_goal_lookup_key(
                    "dibels_pm",
                    "p.academic_year",
                    region="p.region",
                    grade_level="rs.grade_level",
                    administration_period="p.expected_round_label",
                    response_type_code="p.response_type_code",
                )
            }} as goal_lookup_key,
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
-- goals read once for all 4 families; the key hashes the family name
left join goals as g on e.goal_lookup_key = g.goal_lookup_key
