with
    students_with_region as (
        select s.*, {{ extract_region("s") }} as region,
        from {{ ref("int_students__students") }} as s
    ),

    latest_grade as (
        select
            student_number,

            array_agg(
                grade_level ignore nulls
                order by academic_year desc, entrydate desc
                limit 1
            )[safe_offset(0)] as most_recent_grade_level,
        from {{ ref("int_students__student_enrollments") }}
        -- 99 is the NJ graduate placeholder, not a grade the student attended
        where grade_level != 99
        group by student_number
    ),

    latest_middle_school as (
        select
            e.student_number,

            array_agg(
                sch.location_key ignore nulls
                order by e.academic_year desc, e.entrydate desc
                limit 1
            )[safe_offset(0)] as middle_school_location_key,
        from {{ ref("int_students__student_enrollments") }} as e
        inner join
            {{ ref("int_students__schools") }} as sch
            on e.schoolid = sch.school_number
            and e._dbt_source_project = sch._dbt_source_project
        where e.school_level = 'MS'
        group by e.student_number
    )

select
    {{ dbt_utils.generate_surrogate_key(["s.student_number"]) }} as student_key,

    s.student_number as lea_student_identifier,

    if(
        s.region = 'Miami', s.state_studentnumber, cast(null as string)
    ) as district_student_identifier,

    if(
        s.region = 'Miami', suf.fleid, s.state_studentnumber
    ) as state_student_identifier,

    adb.id as salesforce_contact_id,

    lg.most_recent_grade_level,

    lms.middle_school_location_key,

    concat(s.last_name, ', ', s.first_name) as full_name,

    s.dob as birth_date,
    s.gender as gender_identity,

    coalesce(njs.gifted_and_talented, suf.gifted_and_talented, 'N') != 'N' as is_gifted,

    case
        when s.ethnicity = 'B'
        then 'Black/African American'
        when s.ethnicity = 'H'
        then 'Hispanic or Latino'
        when s.ethnicity = 'T'
        then 'Two or More Races'
        when s.ethnicity = 'W'
        then 'White'
        when s.ethnicity = 'I'
        then 'American Indian or Alaska Native'
        when s.ethnicity = 'A'
        then 'Asian'
        when s.ethnicity = 'P'
        then 'Native Hawaiian or Other Pacific Islander'
        when s.ethnicity = 'N'
        then 'Not Hispanic or Latino'
        else 'Not Listed'
    end as race,

    case
        s.enroll_status
        when -2
        then 'Inactive'
        when -1
        then 'Pre-registered'
        when 0
        then 'Currently Enrolled'
        when 1
        then 'Inactive'
        when 2
        then 'Transferred Out'
        when 3
        then 'Graduated'
        when 4
        then 'Imported as Historical'
    end as enrollment_status,

from students_with_region as s
left join
    {{ ref("stg_kippadb__contact") }} as adb
    on s.student_number = adb.school_specific_id
left join
    {{ ref("int_students__student_user_fields") }} as suf
    on s.student_number = suf.student_number
    and s._dbt_source_project = suf._dbt_source_project
left join
    {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
    on s.dcid = njs.studentsdcid
    and s._dbt_source_project = njs._dbt_source_project
left join latest_grade as lg on s.student_number = lg.student_number
left join latest_middle_school as lms on s.student_number = lms.student_number
