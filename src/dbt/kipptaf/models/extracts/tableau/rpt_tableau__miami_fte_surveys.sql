with
    survey_counts as (
        select
            academic_year,
            survey_number,
            location_key,
            grade_level,

            count(*) as n_students,
            sum(fte_capped) as fte_capped_total,
        from {{ ref("int_tableau__miami_fte_surveys_unpivot") }}
        -- 5-year trend window: the current academic year and the 4 before it
        where academic_year >= {{ var("current_academic_year") }} - 4
        group by academic_year, survey_number, location_key, grade_level
    )

select
    sc.academic_year,
    sc.survey_number,
    sc.location_key,
    sc.grade_level,
    sc.n_students,
    sc.fte_capped_total,

    l.`name` as school_name,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "sc.academic_year",
                "sc.survey_number",
                "sc.location_key",
                "sc.grade_level",
            ]
        )
    }} as miami_fte_survey_key,
from survey_counts as sc
left join {{ ref("dim_locations") }} as l on sc.location_key = l.location_key
