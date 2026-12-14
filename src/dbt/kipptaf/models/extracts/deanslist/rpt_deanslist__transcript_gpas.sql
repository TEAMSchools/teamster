with
    storedgrades_points as (
        select
            sg.academic_year,

            s.student_number,

            cast(sg.potentialcrhrs as numeric) as potentialcrhrs,
            cast(sg.potentialcrhrs as numeric)
            * cast(sg.gpa_points as numeric) as weighted_points,

            cast(sg.potentialcrhrs as numeric)
            * cast(suw.grade_points as numeric) as unweighted_points,
        from {{ ref("stg_powerschool__storedgrades") }} as sg
        inner join
            {{ ref("stg_powerschool__students") }} as s
            on sg.studentid = s.id
            and sg._dbt_source_project = s._dbt_source_project
        left outer join
            {{ ref("int_powerschool__gradescaleitem_lookup") }} as suw
            on sg._dbt_source_project = suw._dbt_source_project
            and sg.percent between suw.min_cutoffpercentage and suw.max_cutoffpercentage
            and sg.gradescale_name_unweighted = suw.gradescale_name
        where sg.storecode = 'Y1' and sg.excludefromgpa = 0
    ),

    points_rollup as (
        select
            student_number,
            academic_year,
            sum(weighted_points) as weighted_points,
            sum(unweighted_points) as unweighted_points,
            nullif(sum(potentialcrhrs), 0) as credit_hours,
        from storedgrades_points
        group by student_number, academic_year
    )

select
    student_number,
    academic_year,

    cast(null as float64) as `GPA_mid_year_projected_weighted`,
    cast(null as float64) as `GPA_mid_year_projected_unweighted`,

    round(weighted_points / credit_hours, 2) as `GPA_Y1_weighted`,
    round(unweighted_points / credit_hours, 2) as `GPA_Y1_unweighted`,
from points_rollup

union all

select
    student_number,

    null as academic_year,

    cumulative_y1_gpa_projected_s1 as `GPA_mid_year_projected_weighted`,
    cumulative_y1_gpa_projected_s1_unweighted as `GPA_mid_year_projected_unweighted`,
    cumulative_y1_gpa as `GPA_Y1_weighted`,
    cumulative_y1_gpa_unweighted as `GPA_Y1_unweighted`,
from {{ ref("int_extracts__student_enrollments") }}
-- TODO(#5181): Miami stays out until this DeansList feed is reviewed for it.
where rn_undergrad = 1 and region != 'Miami'
