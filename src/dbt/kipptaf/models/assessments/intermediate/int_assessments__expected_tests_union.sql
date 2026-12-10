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

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    a.module_type,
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

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    cast(null as string) as module_type,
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

    rs.section_enrollment_id,
    rs.section_enrollment_source_project,
    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    cast(null as string) as module_type,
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
where e.is_in_scores_fact_scope
