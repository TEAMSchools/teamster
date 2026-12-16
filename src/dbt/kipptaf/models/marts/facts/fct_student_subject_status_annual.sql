with
    subjects as (
        select
            discipline,

            case
                discipline when 'ELA' then 'Text Study' when 'Math' then 'Mathematics'
            end as illuminate_subject_area,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as bucket_subject,
        from unnest(['ELA', 'Math']) as discipline
    ),

    -- the primary stint: one row per student and year
    enrollments as (
        select
            es.student_number,
            es.academic_year,
            es._dbt_source_project,

            -- Florida state scores are keyed on the Florida Education Identifier
            if(
                es._dbt_source_project = 'kippmiami',
                ss.florida_education_identifier,
                ss.state_studentnumber
            ) as state_test_student_id,

            -- the student record keeps only the current value, so past years
            -- are unknown
            if(
                es.academic_year = {{ var("current_academic_year") }},
                ss.is_graduation_iep_exempt_ela,
                null
            ) as is_graduation_iep_exempt_ela,

            if(
                es.academic_year = {{ var("current_academic_year") }},
                ss.is_graduation_iep_exempt_math,
                null
            ) as is_graduation_iep_exempt_math,
        from {{ ref("int_students__enrollment_stints") }} as es
        left join
            {{ ref("int_students__students") }} as ss
            on es.student_number = ss.student_number
            and es._dbt_source_project = ss._dbt_source_project
        -- grade 99 marks a graduate placeholder row, not an enrollment
        where es.rn_year = 1 and es.grade_level != 99
    ),

    dibels_composite as (
        select student_number, academic_year, _dbt_source_project, proficiency_level,
        from {{ ref("int_assessments__benchmark_scores") }}
        where
            is_latest_in_year
            and module_code = 'Composite'
            and response_type = 'overall'
    )

select
    enr.academic_year,

    sj.discipline,

    {{
        dbt_utils.generate_surrogate_key(
            ["enr.student_number", "enr.academic_year", "sj.discipline"]
        )
    }} as student_subject_annual_key,

    {{ student_key("enr.student_number") }} as student_key,

    coalesce(py.aggregated_proficiency, 'No Test') as prior_year_state_test_proficiency,

    -- DIBELS is an ELA measure
    if(
        sj.discipline = 'ELA', db.proficiency_level, null
    ) as latest_dibels_composite_level,

    -- 2025 is the first year of the 4-bucket model; no assignment means Bucket 4
    if(enr.academic_year >= 2025, coalesce(ba.bucket, 'Bucket 4'), null) as bucket,

    -- Low 25: below the 25.5th percentile on last spring's FAST PM3
    if(fp.fldoe_dynamic_percentile_rank < .255, true, false) as is_prior_year_low_25,

    case
        sj.discipline
        when 'ELA'
        then enr.is_graduation_iep_exempt_ela
        when 'Math'
        then enr.is_graduation_iep_exempt_math
    end as is_graduation_iep_exempt,
from enrollments as enr
cross join subjects as sj
left join
    {{ ref("int_assessments__state_scores") }} as py
    on enr.state_test_student_id = py.state_student_id
    and enr.academic_year = py.benchmark_academic_year
    and enr._dbt_source_project = py._dbt_source_project
    and sj.illuminate_subject_area = py.illuminate_subject_area
    and py.is_annual_state_test
left join
    {{ ref("int_assessments__fast_previous_year") }} as fp
    on enr.student_number = fp.student_number
    and enr.academic_year = fp.academic_year
    and enr._dbt_source_project = fp._dbt_source_project
    and sj.discipline = fp.discipline
left join
    {{ ref("int_students__bucket_assignments") }} as ba
    on enr.student_number = ba.student_number
    and enr.academic_year = ba.academic_year
    and enr._dbt_source_project = ba._dbt_source_project
    and sj.bucket_subject = ba.`subject`
    and ba.rn_assignment_year_desc = 1
left join
    dibels_composite as db
    on enr.student_number = db.student_number
    and enr.academic_year = db.academic_year
    and enr._dbt_source_project = db._dbt_source_project
