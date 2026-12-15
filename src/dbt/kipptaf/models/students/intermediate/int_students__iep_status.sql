with
    nj_unioned as (
        select
            student_number,
            _dbt_source_project,
            special_education_code,
            effective_date,

            special_education as special_education_name,

            cast(nj_se_placement as string) as special_education_placement,

            -- edplan ships NULL spedlep; coalesce so NULL and 'No IEP'
            -- rows group into one island instead of splitting on the lag().
            coalesce(spedlep, 'No IEP') as iep_classification,

            -- pre-coalesce the open-ended span sentinel so nj_leg can use a
            -- plain max() without re-handling NULL.
            coalesce(
                effective_end_date, cast('9999-12-31' as date)
            ) as effective_end_date,

            -- fingerprint for island detection in nj_flagged
            format(
                '%T|%T|%T|%T',
                coalesce(spedlep, 'No IEP'),
                special_education_code,
                special_education,
                nj_se_placement
            ) as island_fingerprint,
        from {{ ref("int_edplan__njsmart_powerschool_union") }}
        -- edplan emits rows with NULL student_number that would otherwise
        -- collapse into one phantom partition (NULL=NULL in window functions).
        where student_number is not null
    ),

    nj_flagged as (
        select
            *,

            if(
                island_fingerprint = lag(island_fingerprint) over (
                    partition by student_number, _dbt_source_project
                    order by effective_date
                ),
                0,
                1
            ) as is_island_start,
        from nj_unioned
    ),

    nj_islanded as (
        select
            *,

            sum(is_island_start) over (
                partition by student_number, _dbt_source_project order by effective_date
            ) as island_id,
        from nj_flagged
    ),

    nj_leg_raw as (
        select
            student_number,
            _dbt_source_project,
            iep_classification,
            special_education_code,
            special_education_name,
            special_education_placement,

            min(effective_date) as effective_date_start,
            max(effective_end_date) as effective_date_end,
        from nj_islanded
        group by
            student_number,
            _dbt_source_project,
            iep_classification,
            special_education_code,
            special_education_name,
            special_education_placement,
            island_id
    ),

    pm_leg as (
        select
            student_number,
            _dbt_source_project,

            cast('1900-01-01' as date) as effective_date_start,
            cast('9999-12-31' as date) as effective_date_end,

            coalesce(spedlep, 'No IEP') as iep_classification,
        from {{ ref("int_students__student_core_fields") }}
        -- Miami only. Every NJ region, Paterson included, gets its IEP
        -- legs from the edplan union in nj_leg_raw above; listing a region
        -- here as well would emit two rows per student and collide on the
        -- grain key.
        where _dbt_source_project = 'kippmiami'
    ),

    unioned as (
        select
            student_number,
            _dbt_source_project,
            iep_classification,
            effective_date_start,
            effective_date_end,
            special_education_code,
            special_education_name,
            special_education_placement,
        from nj_leg_raw

        union all

        select
            student_number,
            _dbt_source_project,
            iep_classification,
            effective_date_start,
            effective_date_end,

            cast(null as string) as special_education_code,
            cast(null as string) as special_education_name,
            cast(null as string) as special_education_placement,
        from pm_leg
    )

select
    student_number,
    _dbt_source_project,
    iep_classification,
    special_education_code,
    special_education_name,
    special_education_placement,
    effective_date_start,
    effective_date_end,

    iep_classification != 'No IEP' as is_iep,
    effective_date_end = '9999-12-31' as is_current,
from unioned
