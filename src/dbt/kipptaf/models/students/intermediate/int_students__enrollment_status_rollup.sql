with
    -- a stint can hold 2 ELL spans (exit, then re-identification)
    ell_stint as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,

            logical_or(is_ell) as is_ell,
        from {{ ref("int_students__ell_status") }}
        group by student_number, _dbt_source_project, academic_year, entrydate
    ),

    iep_ranked as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            is_iep,
            iep_classification,
            special_education_code,
            special_education_name,
            special_education_placement,

            row_number() over (
                partition by
                    student_number, _dbt_source_project, academic_year, entrydate
                order by effective_date_start desc
            ) as rn_iep,
        from {{ ref("int_students__iep_status") }}
    ),

    meal_sorted as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            is_meal_eligible,
            meal_eligibility,

            -- Miami takes the latest span, NJ the earliest
            if(
                _dbt_source_project = 'kippmiami',
                -1 * unix_date(effective_date_start),
                unix_date(effective_date_start)
            ) as span_sort,

            -- NJ prefers the span covering Oct 15 of the academic year
            _dbt_source_project != 'kippmiami'
            and date(academic_year, 10, 15)
            between effective_date_start and effective_date_end as is_oct15_span,
        from {{ ref("int_students__meal_eligibility_status") }}
    ),

    meal_ranked as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            is_meal_eligible,
            meal_eligibility,

            row_number() over (
                partition by
                    student_number, _dbt_source_project, academic_year, entrydate
                order by is_oct15_span desc, span_sort asc
            ) as rn_meal,
        from meal_sorted
    )

select
    es.student_number,
    es._dbt_source_project,
    es.academic_year,
    es.entrydate,

    iep.iep_classification,
    iep.special_education_code,
    iep.special_education_name,
    iep.special_education_placement,

    meal.meal_eligibility,

    coalesce(ell.is_ell, false) as is_ell,
    coalesce(iep.is_iep, false) as is_iep,
    coalesce(meal.is_meal_eligible, false) as is_meal_eligible,

    -- both buckets: 2025-26 is the first year of the 4-bucket model, and grade
    -- 99 is the graduate placeholder row, which gets no bucket
    if(
        es.academic_year >= 2025 and es.grade_level != 99,
        coalesce(rb.bucket, 'Bucket 4'),
        null
    ) as ela_bucket,

    if(
        es.academic_year >= 2025 and es.grade_level != 99,
        coalesce(mb.bucket, 'Bucket 4'),
        null
    ) as math_bucket,
from {{ ref("int_students__enrollment_stints") }} as es
left join
    ell_stint as ell
    on es.student_number = ell.student_number
    and es._dbt_source_project = ell._dbt_source_project
    and es.academic_year = ell.academic_year
    and es.entrydate = ell.entrydate
left join
    iep_ranked as iep
    on es.student_number = iep.student_number
    and es._dbt_source_project = iep._dbt_source_project
    and es.academic_year = iep.academic_year
    and es.entrydate = iep.entrydate
    and iep.rn_iep = 1
left join
    meal_ranked as meal
    on es.student_number = meal.student_number
    and es._dbt_source_project = meal._dbt_source_project
    and es.academic_year = meal.academic_year
    and es.entrydate = meal.entrydate
    and meal.rn_meal = 1
left join
    {{ ref("int_students__bucket_status") }} as rb
    on es.student_number = rb.student_number
    and es._dbt_source_project = rb._dbt_source_project
    and es.academic_year = rb.academic_year
    and es.entrydate = rb.entrydate
    and rb.subject = 'Reading'
    and rb.is_latest_in_enrollment
left join
    {{ ref("int_students__bucket_status") }} as mb
    on es.student_number = mb.student_number
    and es._dbt_source_project = mb._dbt_source_project
    and es.academic_year = mb.academic_year
    and es.entrydate = mb.entrydate
    and mb.subject = 'Math'
    and mb.is_latest_in_enrollment
