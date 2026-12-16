select
    es.student_number,
    es._dbt_source_project,
    es.academic_year,
    es.entrydate,
    es.schoolid,

    if(
        es.region = 'Miami', fs.is_504, coalesce(njr.pid_504_tf, njs.is_504, false)
    ) as is_504,

    if(
        current_date('{{ var("local_timezone") }}')
        between tut.enter_date and tut.exit_date,
        true,
        false
    ) as is_tutoring,

    -- the student-level table is overwritten in place and has no re-enrollment
    -- copy, so only the current year's value is known
    if(
        es.academic_year = {{ var("current_academic_year") }},
        njs.is_graduation_iep_exempt_ela,
        null
    ) as is_graduation_iep_exempt_ela,

    if(
        es.academic_year = {{ var("current_academic_year") }},
        njs.is_graduation_iep_exempt_math,
        null
    ) as is_graduation_iep_exempt_math,
from {{ ref("int_students__enrollment_stints") }} as es
left join
    {{ ref("int_focus__students") }} as fs
    on es.student_number = fs.student_number
    and es._dbt_source_project = fs._dbt_source_project
left join
    {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
    on es.students_dcid = njs.studentsdcid
    and es._dbt_source_project = njs._dbt_source_project
left join
    {{ ref("stg_powerschool__s_nj_ren_x") }} as njr
    on es.reenrollments_dcid = njr.reenrollmentsdcid
    and es._dbt_source_project = njr._dbt_source_project
left join
    {{ ref("int_students__program_enrollments") }} as tut
    on es.studentid = tut.studentid
    and es.academic_year = tut.academic_year
    and es._dbt_source_project = tut._dbt_source_project
    and tut.specprog_name = 'Tutoring'
    and tut.rn_student_program_year_desc = 1
