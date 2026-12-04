with
    stints as (
        -- grain projection, not dup-masking: 1 row per stint on student_enrollment_key
        select distinct student_enrollment_key,
        from {{ ref("fct_student_attendance_enrollment_daily") }}
        -- 5-year trend window: the current academic year and the 4 before it
        where academic_year >= {{ var("current_academic_year") }} - 4
    )

select
    st.student_enrollment_key,

    e.academic_year,
    e.location_key,
    e.grade_level,
    e.entry_date_key as entry_date,
    e.is_out_of_district,
    e.resident_district_code,

    s.is_self_contained,
    s.special_education_code,
    s.is_iep,
    s.is_ell,
    s.is_504,
    s.meal_eligibility,

    l.`name` as school_name,

    r.`name` as region_name,

    d.lea_student_identifier as student_number,
    d.full_name as student_name,

    ds.active_directory_username as school_leader_tableau_username,

    date_sub(e.exit_date_key, interval 1 day) as exit_date,
from stints as st
inner join
    {{ ref("dim_student_enrollments") }} as e
    on st.student_enrollment_key = e.student_enrollment_key
inner join
    {{ ref("dim_student_enrollment_status") }} as s
    on st.student_enrollment_key = s.student_enrollment_key
inner join {{ ref("dim_locations") }} as l on e.location_key = l.location_key
inner join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
left join {{ ref("dim_students") }} as d on e.student_key = d.student_key
left join {{ ref("dim_staff") }} as ds on l.school_leader_staff_key = ds.staff_key
