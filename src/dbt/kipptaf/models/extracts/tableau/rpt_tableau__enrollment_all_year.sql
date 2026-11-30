with
    stints as (
        -- grain projection, not dup-masking: 1 row per stint on student_enrollment_key
        select distinct student_enrollment_key,
        from {{ ref("fct_student_attendance_enrollment_daily") }}
        where academic_year >= {{ var("current_academic_year") }} - 4
    ),

    student_stints as (
        select
            e.student_key,
            e.location_key,
            e.academic_year,
            e.grade_level,
            e.is_out_of_district,
            e.resident_district_code,

            s.is_self_contained,
            s.special_education_code,
            s.is_ell,
            s.meal_eligibility,

            r.`name` as region_name,
        from stints as st
        inner join
            {{ ref("dim_student_enrollments") }} as e
            on st.student_enrollment_key = e.student_enrollment_key
        inner join
            {{ ref("dim_student_enrollment_status") }} as s
            on st.student_enrollment_key = s.student_enrollment_key
        inner join {{ ref("dim_locations") }} as l on e.location_key = l.location_key
        inner join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
    ),

    counts as (
        select
            academic_year,
            region_name,
            location_key,
            grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district_code,

            count(distinct student_key) as n_students,

            case
                when grouping(grade_level) = 0
                then 'school_grade'
                when grouping(location_key) = 0
                then 'school'
                when grouping(region_name) = 0
                then 'region'
                else 'network'
            end as aggregation_level,
        from student_stints
        group by
            grouping sets (
                (
                    academic_year,
                    region_name,
                    location_key,
                    grade_level,
                    is_self_contained,
                    special_education_code,
                    is_ell,
                    meal_eligibility,
                    is_out_of_district,
                    resident_district_code
                ),
                (
                    academic_year,
                    region_name,
                    location_key,
                    is_self_contained,
                    special_education_code,
                    is_ell,
                    meal_eligibility,
                    is_out_of_district,
                    resident_district_code
                ),
                (
                    academic_year,
                    region_name,
                    is_self_contained,
                    special_education_code,
                    is_ell,
                    meal_eligibility,
                    is_out_of_district,
                    resident_district_code
                ),
                (
                    academic_year,
                    is_self_contained,
                    special_education_code,
                    is_ell,
                    meal_eligibility,
                    is_out_of_district,
                    resident_district_code
                )
            )
    )

select
    academic_year,
    aggregation_level,
    region_name,
    location_key,
    grade_level,
    is_self_contained,
    special_education_code,
    is_ell,
    meal_eligibility,
    is_out_of_district,
    resident_district_code,
    n_students,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "aggregation_level",
                "academic_year",
                "region_name",
                "location_key",
                "grade_level",
                "is_self_contained",
                "special_education_code",
                "is_ell",
                "meal_eligibility",
                "is_out_of_district",
                "resident_district_code",
            ]
        )
    }} as enrollment_all_year_key,
from counts
