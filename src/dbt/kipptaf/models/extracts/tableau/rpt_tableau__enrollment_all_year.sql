with
    stints as (
        -- grain projection, not dup-masking: 1 row per stint on student_enrollment_key
        select distinct student_enrollment_key,
        from {{ ref("fct_student_attendance_enrollment_daily") }}
        -- 5-year trend window: the current academic year and the 4 before it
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

            row_number() over (
                partition by
                    e.academic_year, e.location_key, e.grade_level, e.student_key
                order by e.entry_date_key desc, e.student_enrollment_key desc
            ) as rn_school_grade,

            row_number() over (
                partition by e.academic_year, e.location_key, e.student_key
                order by e.entry_date_key desc, e.student_enrollment_key desc
            ) as rn_school,

            row_number() over (
                partition by e.academic_year, r.`name`, e.student_key
                order by e.entry_date_key desc, e.student_enrollment_key desc
            ) as rn_region,

            row_number() over (
                partition by e.academic_year, e.student_key
                order by e.entry_date_key desc, e.student_enrollment_key desc
            ) as rn_network,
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

    level_students as (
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
            student_key,

            'school_grade' as aggregation_level,
        from student_stints
        where rn_school_grade = 1

        union all

        select
            academic_year,
            region_name,
            location_key,
            cast(null as int64) as grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district_code,
            student_key,

            'school' as aggregation_level,
        from student_stints
        where rn_school = 1

        union all

        select
            academic_year,
            region_name,
            cast(null as string) as location_key,
            cast(null as int64) as grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district_code,
            student_key,

            'region' as aggregation_level,
        from student_stints
        where rn_region = 1

        union all

        select
            academic_year,
            cast(null as string) as region_name,
            cast(null as string) as location_key,
            cast(null as int64) as grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district_code,
            student_key,

            'network' as aggregation_level,
        from student_stints
        where rn_network = 1
    ),

    counts as (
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

            count(student_key) as n_students,
        from level_students
        group by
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
            resident_district_code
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
