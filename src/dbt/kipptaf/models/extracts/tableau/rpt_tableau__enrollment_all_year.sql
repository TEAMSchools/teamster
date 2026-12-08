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
            e.resident_district_code,

            s.is_self_contained,
            s.special_education_code,
            s.is_ell,
            s.meal_eligibility,
            s.is_out_of_district,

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

    -- 1 read of student_stints fanned out to the 4 levels, so the enrollment and
    -- status dimensions expand once instead of once per level
    level_stints as (
        select
            ss.academic_year,
            ss.is_self_contained,
            ss.special_education_code,
            ss.is_ell,
            ss.meal_eligibility,
            ss.is_out_of_district,
            ss.resident_district_code,
            ss.student_key,

            aggregation_level,

            if(aggregation_level != 'network', ss.region_name, null) as region_name,

            if(
                aggregation_level in ('school_grade', 'school'), ss.location_key, null
            ) as location_key,

            if(aggregation_level = 'school_grade', ss.grade_level, null) as grade_level,

            case
                aggregation_level
                when 'school_grade'
                then ss.rn_school_grade
                when 'school'
                then ss.rn_school
                when 'region'
                then ss.rn_region
                when 'network'
                then ss.rn_network
            end as rn_level,
        from student_stints as ss
        cross join
            unnest(['school_grade', 'school', 'region', 'network']) as aggregation_level
    ),

    level_students as (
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
            student_key,
        from level_stints
        where rn_level = 1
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
