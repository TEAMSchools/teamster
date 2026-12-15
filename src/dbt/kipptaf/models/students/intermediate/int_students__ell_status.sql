with
    nj_primary as (
        select
            s.student_number,
            njs._dbt_source_project,

            njs.lepbegindate as effective_date_start,

            coalesce(njs.lependdate, cast('9999-12-31' as date)) as effective_date_end,
        from {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
        inner join
            {{ ref("stg_powerschool__students") }} as s
            on njs.studentsdcid = s.dcid
            and njs._dbt_source_project = s._dbt_source_project
        where njs.lepbegindate is not null
    ),

    nj_secondary as (
        select
            s.student_number,
            njs._dbt_source_project,

            njs.lepbegindate2 as effective_date_start,

            coalesce(
                njs.liependdate2, cast('9999-12-31' as date)
            ) as effective_date_end,
        from {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
        inner join
            {{ ref("stg_powerschool__students") }} as s
            on njs.studentsdcid = s.dcid
            and njs._dbt_source_project = s._dbt_source_project
        where njs.lepbegindate2 is not null
    ),

    nj_leg as (
        select
            student_number,
            _dbt_source_project,
            effective_date_start,
            effective_date_end,
        from nj_primary
        union all
        select
            student_number,
            _dbt_source_project,
            effective_date_start,
            effective_date_end,
        from nj_secondary
    ),

    pm_leg as (
        select
            student_number,
            _dbt_source_project,

            cast('1900-01-01' as date) as effective_date_start,
            cast('9999-12-31' as date) as effective_date_end,
        from {{ ref("int_students__student_core_fields") }}
        -- Miami only: Paterson is already covered by stg_powerschool__s_nj_stu_x
        -- (NJ leg). Including Paterson here double-counts ELL spans.
        where _dbt_source_project = 'kippmiami' and lep_status is true
    ),

    unioned as (
        select
            student_number,
            _dbt_source_project,
            effective_date_start,
            effective_date_end,
        from nj_leg
        union all
        select
            student_number,
            _dbt_source_project,
            effective_date_start,
            effective_date_end,
        from pm_leg
    )

select
    student_number,
    _dbt_source_project,
    effective_date_start,
    effective_date_end,

    true as is_ell,
    effective_date_end = '9999-12-31' as is_current,
from unioned
