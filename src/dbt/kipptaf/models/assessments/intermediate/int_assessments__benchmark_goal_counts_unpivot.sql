with
    school_goals as (
        select
            g.academic_year,
            g.region,
            g.school,
            g.assessment_grade_int as grade_level,
            g.period as administration_period,
            g.n_admin_season_school_gl_at_above_expected as school_all,
            g.n_admin_season_school_gl_at_above_expected_iep as school_iep,
            g.n_admin_season_school_gl_at_above_expected_mll as school_mll,

            l.location_key,
            l.business_unit_code,
            l.dagster_code_location as _dbt_source_project,
        from {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
        -- drops a school the locations sheet lacks on purpose; the goals
        -- sheet's school relationships test names it
        inner join
            {{ ref("stg_google_sheets__people__locations") }} as l
            on g.school = l.abbreviation
    )

-- unpivot drops null counts, so a blank goal on the sheet gives no row
select
    academic_year,
    region,
    school,
    location_key,
    business_unit_code,
    _dbt_source_project,
    grade_level,
    administration_period,
    student_group,
    students_needed_count,

    'school' as goal_level,
from
    school_goals unpivot (
        students_needed_count for student_group
        in (school_all as 'All Students', school_iep as 'IEP', school_mll as 'MLL')
    )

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
    student_group,
    students_needed_count,

    'region' as goal_level,
from
    {{ ref("int_google_sheets__dibels_bm_goals_region_rollup") }} unpivot (
        students_needed_count for student_group
        in (region_all as 'All Students', region_iep as 'IEP', region_mll as 'MLL')
    )
