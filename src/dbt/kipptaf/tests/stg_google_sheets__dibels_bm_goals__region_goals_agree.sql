with
    region_rows as (
        select
            academic_year,
            region,
            assessment_grade_int,
            `period`,

            to_json_string(
                struct(
                    benchmark_goal_season,
                    grade_goal,
                    grade_range_goal,
                    n_admin_season_region_gl_all,
                    n_admin_season_region_gl_at_above,
                    n_admin_season_region_gl_bl_wb,
                    n_admin_season_region_gl_at_above_expected,
                    n_admin_season_region_gl_at_above_gap
                )
            ) as region_figures,
        from {{ ref("stg_google_sheets__dibels_bm_goals") }}
    )

select
    academic_year,
    region,
    assessment_grade_int,
    `period`,

    count(distinct region_figures) as n_versions,
from region_rows
group by academic_year, region, assessment_grade_int, `period`
having count(distinct region_figures) > 1
