with
    enrollments as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            grade_level,

            coalesce(last_enrolled_date, cast('9999-12-31' as date)) as enrollment_end,

            -- a stint that exits on its entry date binds no bucket span
            if(
                entrydate > last_enrolled_date,
                null,
                coalesce(last_enrolled_date, cast('9999-12-31' as date))
            ) as bucket_bind_end,
        from {{ ref("int_students__enrollment_stints") }}
    ),

    bucket_spans as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            `subject`,
            bucket,
            assignment_date,

            -- exit_date is half-open, like the enrollment exit
            coalesce(
                date_sub(exit_date, interval 1 day), cast('9999-12-31' as date)
            ) as span_end,
        from {{ ref("int_students__bucket_assignments") }}
    ),

    spans as (
        select
            student_number,
            _dbt_source_project,
            'ell' as status_type,
            cast(null as string) as `subject`,
            effective_date_start as span_start,
            effective_date_end as span_end,
            cast(null as int64) as bind_academic_year,
            is_ell,
            cast(null as string) as iep_classification,
            cast(null as string) as special_education_code,
            cast(null as string) as special_education_name,
            cast(null as string) as special_education_placement,
            cast(null as boolean) as is_iep,
            cast(null as string) as meal_eligibility,
            cast(null as boolean) as is_meal_eligible,
            cast(null as string) as bucket,
        from {{ ref("int_students__ell_status") }}

        union all

        select
            student_number,
            _dbt_source_project,
            'iep' as status_type,
            cast(null as string) as `subject`,
            effective_date_start as span_start,
            effective_date_end as span_end,
            cast(null as int64) as bind_academic_year,
            cast(null as boolean) as is_ell,
            iep_classification,
            special_education_code,
            special_education_name,
            special_education_placement,
            is_iep,
            cast(null as string) as meal_eligibility,
            cast(null as boolean) as is_meal_eligible,
            cast(null as string) as bucket,
        from {{ ref("int_students__iep_status") }}

        union all

        select
            student_number,
            _dbt_source_project,
            'meal' as status_type,
            cast(null as string) as `subject`,
            effective_date_start as span_start,
            effective_date_end as span_end,
            cast(null as int64) as bind_academic_year,
            cast(null as boolean) as is_ell,
            cast(null as string) as iep_classification,
            cast(null as string) as special_education_code,
            cast(null as string) as special_education_name,
            cast(null as string) as special_education_placement,
            cast(null as boolean) as is_iep,
            meal_eligibility,
            is_meal_eligible,
            cast(null as string) as bucket,
        from {{ ref("int_students__meal_eligibility_status") }}

        union all

        select
            student_number,
            _dbt_source_project,
            'bucket' as status_type,
            `subject`,
            assignment_date as span_start,
            span_end,
            academic_year as bind_academic_year,
            cast(null as boolean) as is_ell,
            cast(null as string) as iep_classification,
            cast(null as string) as special_education_code,
            cast(null as string) as special_education_name,
            cast(null as string) as special_education_placement,
            cast(null as boolean) as is_iep,
            cast(null as string) as meal_eligibility,
            cast(null as boolean) as is_meal_eligible,
            bucket,
        from bucket_spans
        -- an assignment entered and exited on the same day covers no date
        where assignment_date <= span_end
    ),

    bound as (
        select
            e.student_number,
            e._dbt_source_project,
            e.academic_year,
            e.entrydate,
            e.grade_level,

            sp.status_type,
            sp.`subject`,
            sp.span_start,
            sp.is_ell,
            sp.iep_classification,
            sp.special_education_code,
            sp.special_education_name,
            sp.special_education_placement,
            sp.is_iep,
            sp.meal_eligibility,
            sp.is_meal_eligible,
            sp.bucket,

            greatest(sp.span_start, e.entrydate) as effective_date_start,
            least(sp.span_end, e.enrollment_end) as effective_date_end,

            sp.status_type = 'meal'
            and e._dbt_source_project != 'kippmiami' as is_nj_meal,
        from enrollments as e
        -- a stint no span binds, including the graduate placeholder, keeps 1 row
        left join
            spans as sp
            on e.student_number = sp.student_number
            and e._dbt_source_project = sp._dbt_source_project
            -- bind_academic_year keeps a bucket with no exit date out of later years
            and coalesce(sp.bind_academic_year, e.academic_year) = e.academic_year
            and sp.span_start
            <= if(sp.status_type = 'bucket', e.bucket_bind_end, e.enrollment_end)
            and e.entrydate <= sp.span_end
    ),

    sorted as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            grade_level,
            status_type,
            `subject`,
            span_start,
            effective_date_start,
            effective_date_end,
            is_ell,
            iep_classification,
            special_education_code,
            special_education_name,
            special_education_placement,
            is_iep,
            meal_eligibility,
            is_meal_eligible,
            bucket,

            -- NJ meal takes the earliest span, every other type the latest
            if(
                is_nj_meal,
                unix_date(effective_date_start),
                -1 * unix_date(effective_date_start)
            ) as span_sort,

            -- NJ meal prefers the span covering Oct 15 of the academic year
            is_nj_meal
            and date(academic_year, 10, 15)
            between effective_date_start and effective_date_end as is_oct15_span,
        from bound
    )

select
    student_number,
    _dbt_source_project,
    academic_year,
    entrydate,
    grade_level,
    status_type,
    `subject`,
    span_start,
    effective_date_start,
    effective_date_end,
    is_ell,
    iep_classification,
    special_education_code,
    special_education_name,
    special_education_placement,
    is_iep,
    meal_eligibility,
    is_meal_eligible,
    bucket,

    row_number() over (
        partition by
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            status_type,
            `subject`
        order by is_oct15_span desc, span_sort asc, span_start desc
    ) as rn_status,
from sorted
