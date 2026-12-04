{% set self_contained_specprog_names = [
    "Self-Contained Special Education",
    "Pathways ES",
    "Pathways MS",
] %}

select
    sp.dcid,
    sp.id,
    sp.studentid,
    sp.programid,
    sp.gradelevel,
    sp.sp_comment,
    sp.enter_date,
    sp.exit_date,
    sp.exitcode,
    sp.academic_year,
    sp.rn_student_program_year_desc,
    sp.is_current,

    gen.name as specprog_name,

    s.student_number,

    if(gen.name = 'Out of District', true, false) as is_out_of_district,

    if(
        gen.name in unnest({{ self_contained_specprog_names }}), true, false
    ) as is_self_contained,

    row_number() over (
        partition by sp.studentid, sp.programid, sp.academic_year
        order by sp.is_current desc, sp.enter_date desc, sp.dcid desc
    ) as rn_student_program_year_current,
from {{ ref("stg_powerschool__spenrollments") }} as sp
inner join
    {{ ref("stg_powerschool__gen") }} as gen
    on sp.programid = gen.id
    and gen.cat = 'specprog'
left join {{ ref("stg_powerschool__students") }} as s on sp.studentid = s.id
