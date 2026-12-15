with
    lookup_key_counts as (
        select
            academic_year, schoolid, grade_level, is_self_contained, count(*) as n_rows,
        from {{ ref("stg_google_sheets__finance__enrollment_targets_lookup") }}
        group by academic_year, schoolid, grade_level, is_self_contained
    ),

    lookup_years as (
        select academic_year, count(*) as n_rows,
        from {{ ref("stg_google_sheets__finance__enrollment_targets_lookup") }}
        group by academic_year
    ),

    lookup_targets as (
        select
            lu.academic_year,
            lu.grade_level,
            lu.is_self_contained,
            lu.target_enrollment,
            lu.financial_model_enrollment,

            sch.location_key,
        from {{ ref("stg_google_sheets__finance__enrollment_targets_lookup") }} as lu
        -- a key the hand-kept sheet repeats drops out; the staging test warns
        inner join
            lookup_key_counts as kc
            on lu.academic_year = kc.academic_year
            and lu.schoolid = kc.schoolid
            and lu.grade_level = kc.grade_level
            and lu.is_self_contained = kc.is_self_contained
            and kc.n_rows = 1
        -- drops rows with an unknown school id; the staging test warns
        inner join
            {{ ref("int_students__schools") }} as sch on lu.schoolid = sch.school_number
        -- a blank Self Contained cell drops out; the staging test warns
        where lu.is_self_contained is not null
    ),

    finance_targets as (
        select
            et.academic_year,
            et.location_key,
            et.grade_level,
            et.target_enrollment,
            et.financial_model_enrollment,

            false as is_self_contained,
        from {{ ref("int_finance__enrollment_targets") }} as et
        -- years the lookup sheet covers come from the lookup instead
        left join lookup_years as ly on et.academic_year = ly.academic_year
        where ly.academic_year is null
    )

select
    academic_year,
    location_key,
    grade_level,
    is_self_contained,
    target_enrollment,
    financial_model_enrollment,
from lookup_targets

union all

select
    academic_year,
    location_key,
    grade_level,
    is_self_contained,
    target_enrollment,
    financial_model_enrollment,
from finance_targets
