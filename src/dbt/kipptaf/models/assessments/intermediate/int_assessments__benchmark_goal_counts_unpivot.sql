with
    goals as (
        select
            g.academic_year,
            g.region,
            g.school,
            g.assessment_grade_int as grade_level,
            g.period as administration_period,
            g.n_admin_season_school_gl_at_above_expected as school_all,
            g.n_admin_season_school_gl_at_above_expected_iep as school_iep,
            g.n_admin_season_school_gl_at_above_expected_mll as school_mll,
            g.n_admin_season_region_gl_at_above_expected as region_all,
            g.n_admin_season_region_gl_at_above_expected_iep as region_iep,
            g.n_admin_season_region_gl_at_above_expected_mll as region_mll,

            l.location_key,
            l.business_unit_code,
            l.dagster_code_location as _dbt_source_project,
        from {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
        -- a left join keeps a school the locations sheet lacks, so its null
        -- location_key fails the fact's not_null test instead of vanishing
        left join
            {{ ref("stg_google_sheets__people__locations") }} as l
            on g.school = l.abbreviation
    ),

    -- unpivot drops null counts, so a blank goal on the sheet gives no row
    counts as (
        select
            academic_year,
            region,
            school,
            location_key,
            business_unit_code,
            _dbt_source_project,
            grade_level,
            administration_period,
            students_needed_count,

            if(starts_with(count_column, 'school'), 'school', 'region') as goal_level,

            case
                when count_column in ('school_all', 'region_all')
                then 'All Students'
                when count_column in ('school_iep', 'region_iep')
                then 'IEP'
                when count_column in ('school_mll', 'region_mll')
                then 'MLL'
            end as student_group,
        from
            goals unpivot (
                students_needed_count for count_column in (
                    school_all,
                    school_iep,
                    school_mll,
                    region_all,
                    region_iep,
                    region_mll
                )
            )
    )

select
    academic_year,
    region,
    school,
    location_key,
    business_unit_code,
    _dbt_source_project,
    grade_level,
    administration_period,
    goal_level,
    student_group,
    students_needed_count,
from counts
where goal_level = 'school'

union all

-- grain projection, not dup-masking: every school row of a region, grade and
-- administration repeats the region's count
select distinct
    academic_year,
    region,
    cast(null as string) as school,
    cast(null as string) as location_key,
    business_unit_code,
    _dbt_source_project,
    grade_level,
    administration_period,
    goal_level,
    student_group,
    students_needed_count,
from counts
where goal_level = 'region'
