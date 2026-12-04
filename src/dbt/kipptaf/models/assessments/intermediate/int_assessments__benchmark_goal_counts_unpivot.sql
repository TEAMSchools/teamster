with
    goals as (
        select
            g.academic_year,
            g.region,
            g.school,
            g.assessment_grade_int as grade_level,
            g.period as administration_period,
            g.benchmark_goal_season as target_administration_period,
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
        -- drops a school the locations sheet lacks on purpose; the goals
        -- sheet's school relationships test names it
        inner join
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
            target_administration_period,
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
    ),

    -- every school row of a region, grade and administration repeats the
    -- region's count and target window; school rows that disagree on either
    -- drop that region goal on purpose, and the sheet's region_counts_disagree
    -- test names them
    region_counts as (
        select
            academic_year,
            region,
            business_unit_code,
            _dbt_source_project,
            grade_level,
            administration_period,
            goal_level,
            student_group,

            any_value(students_needed_count) as students_needed_count,
            any_value(target_administration_period) as target_administration_period,
            count(distinct students_needed_count) as n_values,
            -- a blank on some rows is a disagreement too
            count(
                distinct coalesce(target_administration_period, '')
            ) as n_target_values,
        from counts
        where goal_level = 'region'
        group by
            academic_year,
            region,
            business_unit_code,
            _dbt_source_project,
            grade_level,
            administration_period,
            goal_level,
            student_group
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
    target_administration_period,
    goal_level,
    student_group,
    students_needed_count,
from counts
where goal_level = 'school'

union all

select
    academic_year,
    region,
    cast(null as string) as school,
    cast(null as string) as location_key,
    business_unit_code,
    _dbt_source_project,
    grade_level,
    administration_period,
    target_administration_period,
    goal_level,
    student_group,
    students_needed_count,
from region_counts
where n_values = 1 and n_target_values = 1
