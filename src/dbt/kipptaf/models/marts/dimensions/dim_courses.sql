select
    {{ dbt_utils.generate_surrogate_key(["c.course_number", "c._dbt_source_project"]) }}
    as course_key,

    c.course_number as course_code,
    c.course_name as course_title,
    c.credittype as credit_type,
    c.credit_hours as credits,

    csc.discipline as academic_subject,
    csc.is_foundations,

    -- SEM01099G1 is the SIPPS foundational reading intervention course
    c.course_number = 'SEM01099G1' as is_sipps,

    -- Camden and Miami reuse the i-Ready course numbers for other courses
    coalesce(c.course_name like 'i-Ready%', false) as is_iready,

from {{ ref("int_students__courses") }} as c
left join
    {{ ref("stg_google_sheets__assessments__course_subject_crosswalk") }} as csc
    on c.course_number = csc.powerschool_course_number
    and c.sis = csc.sis
