with
    enrollments as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,
            grade_level,

            coalesce(last_enrolled_date, cast('9999-12-31' as date)) as enrollment_end,
        from {{ ref("int_students__enrollment_stints") }}
    ),

    spans as (
        select
            student_number,
            _dbt_source_project,
            'ell' as status_type,
            effective_date_start as span_start,
            effective_date_end as span_end,
            is_ell,
            cast(null as string) as iep_classification,
            cast(null as string) as special_education_code,
            cast(null as string) as special_education_name,
            cast(null as string) as special_education_placement,
            cast(null as boolean) as is_iep,
            cast(null as string) as meal_eligibility,
            cast(null as boolean) as is_meal_eligible,
        from {{ ref("int_students__ell_status") }}

        union all

        select
            student_number,
            _dbt_source_project,
            'iep' as status_type,
            effective_date_start as span_start,
            effective_date_end as span_end,
            cast(null as boolean) as is_ell,
            iep_classification,
            special_education_code,
            special_education_name,
            special_education_placement,
            is_iep,
            cast(null as string) as meal_eligibility,
            cast(null as boolean) as is_meal_eligible,
        from {{ ref("int_students__iep_status") }}

        union all

        select
            student_number,
            _dbt_source_project,
            'meal' as status_type,
            effective_date_start as span_start,
            effective_date_end as span_end,
            cast(null as boolean) as is_ell,
            cast(null as string) as iep_classification,
            cast(null as string) as special_education_code,
            cast(null as string) as special_education_name,
            cast(null as string) as special_education_placement,
            cast(null as boolean) as is_iep,
            meal_eligibility,
            is_meal_eligible,
        from {{ ref("int_students__meal_eligibility_status") }}
    ),

    bound as (
        select
            e.student_number,
            e._dbt_source_project,
            e.academic_year,
            e.entrydate,
            e.grade_level,

            sp.status_type,
            sp.span_start,
            sp.is_ell,
            sp.iep_classification,
            sp.special_education_code,
            sp.special_education_name,
            sp.special_education_placement,
            sp.is_iep,
            sp.meal_eligibility,
            sp.is_meal_eligible,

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
            and e.enrollment_end >= sp.span_start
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

    row_number() over (
        partition by
            student_number, _dbt_source_project, academic_year, entrydate, status_type
        order by is_oct15_span desc, span_sort asc, span_start desc
    ) as rn_status,
from sorted
