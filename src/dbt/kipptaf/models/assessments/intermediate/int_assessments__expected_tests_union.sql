with
    -- grain projection, not dup-masking: 1 row per student, project, source,
    -- canonical, cc_dcid, cc_source_project; every other column is constant
    -- within it. The administration key reads academic_year_clean from the
    -- members model, never the scaffold's copy (marts CLAUDE.md, hash-change
    -- discipline).
    internal_tests as (
        select
            sc.student_number,
            sc._dbt_source_project,
            sc.region,
            sc.source,
            sc.canonical_assessment_id,
            sc.cc_dcid,
            sc.cc_source_project,
            sc.module_type,
            sc.is_replacement,

            a.module_code,
            a.academic_year_clean,

            c.administered_date,
        from {{ ref("int_assessments__scaffold") }} as sc
        inner join
            {{ ref("int_assessments__assessments_members") }} as a
            on sc.source = a.source
            and sc.assessment_id = a.assessment_id
        inner join
            {{ ref("int_assessments__assessments_canonical") }} as c
            on sc.source = c.source
            and sc.canonical_assessment_id = c.canonical_assessment_id
        where sc.is_internal_assessment
        group by
            sc.student_number,
            sc._dbt_source_project,
            sc.region,
            sc.source,
            sc.canonical_assessment_id,
            sc.cc_dcid,
            sc.cc_source_project,
            sc.module_type,
            sc.is_replacement,
            a.module_code,
            a.academic_year_clean,
            c.administered_date
    ),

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

select
    'internal' as expectation_family,

    it.student_number,
    it._dbt_source_project,
    it.region,
    it.academic_year_clean as academic_year,
    it.source as admin_source,
    it.module_code as admin_module_code,
    it.administered_date as admin_administered_date,
    it.academic_year_clean as admin_academic_year,
    it._dbt_source_project as admin_source_project,

    cast(null as string) as admin_period,

    it.canonical_assessment_id as admin_source_assessment_id,
    it.cc_dcid as section_enrollment_id,
    it.cc_source_project as section_enrollment_source_project,

    rs.powerschool_school_id,
    rs.grade_level,
    rs.enrollment_academic_year,
    rs.subject_area,

    it.module_type,
    it.is_replacement,
from internal_tests as it
left join
    {{ ref("int_assessments__resolved_section_enrollments") }} as rs
    on it.student_number = rs.student_number
    and it.source = rs.source
    and it.canonical_assessment_id = rs.canonical_assessment_id
    and it._dbt_source_project = rs._dbt_source_project
    and rs.source_type = 'internal'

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

    false as is_replacement,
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

    false as is_replacement,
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
