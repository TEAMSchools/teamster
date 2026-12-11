with
    grad_path as (
        select _dbt_source_project, student_number, discipline, final_grad_path_code,
        from {{ ref("int_students__graduation_path_codes") }}
    ),

    grad_path_pivot as (
        select
            _dbt_source_project,
            student_number,
            s_nj_stu_x__graduation_pathway_math,
            s_nj_stu_x__graduation_pathway_ela,
        from
            grad_path pivot (
                max(final_grad_path_code) for discipline in (
                    'Math' as `s_nj_stu_x__graduation_pathway_math`,
                    'ELA' as `s_nj_stu_x__graduation_pathway_ela`
                )
            )
    ),

    roster as (
        select
            *,

            {{
                student_enrollment_key(
                    "student_number",
                    "_dbt_source_project",
                    "academic_year",
                    "entrydate",
                )
            }} as student_enrollment_key,
        from {{ ref("int_extracts__student_enrollments") }}
        where
            academic_year = {{ var("current_academic_year") }}
            and rn_year = 1
            and grade_level != 99
    ),

    -- 1 row per stint: any current plan in force today sets the flag
    active_504_plans as (
        select student_enrollment_key, _dbt_source_project,
        from {{ ref("dim_student_504_status") }}
        where
            is_current_plan
            and effective_date_start_key <= current_date('{{ var("local_timezone") }}')
            and effective_date_end_key >= current_date('{{ var("local_timezone") }}')
        group by student_enrollment_key, _dbt_source_project
    ),

    edplan_504_regions as (
        select _dbt_source_project, from active_504_plans group by _dbt_source_project
    )

select
    se.student_number,
    se.student_web_id,
    se.advisory_name as team,
    se.lunch_status as eligibility_name,
    se.lunch_balance as total_balance,
    se.advisor_lastfirst as home_room,
    se.student_email as u_studentsuserfields__studentemail,
    se._dbt_source_project as code_location,

    ds.street_address as street,
    ds.city,
    ds.postal_code as zip,

    g.s_nj_stu_x__graduation_pathway_math,
    g.s_nj_stu_x__graduation_pathway_ela,

    se.student_web_id || '.fam' as web_id,
    se.academic_year + (13 - se.grade_level) as graduation_year,

    format_date('%m/%d/%Y', de.district_entry_date) as district_entry_date,
    format_date('%m/%d/%Y', de.district_entry_date) as school_entry_date,

    if(se.enroll_status = 0, 1, 0) as student_allowwebaccess,
    if(se.enroll_status = 0, 1, 0) as allowwebaccess,
    if(se.is_retained_year, 1, 0) as retained_tf,

    if(
        s.student_web_password is not null, null, se.student_web_password
    ) as student_web_password,

    if(
        s.student_web_password is not null, null, se.student_web_password
    ) as web_password,

    case
        when se.grade_level in (0, 5, 9)
        then 'A'
        when se.grade_level in (1, 6, 10)
        then 'B'
        when se.grade_level in (2, 7, 11)
        then 'C'
        when se.grade_level in (3, 8, 12)
        then 'D'
        when se.grade_level = 4
        then 'E'
    end as track,

    case
        when se.grade_level = 12 and pfs.fafsa = 'N'
        then pfs.fafsa
        when se.grade_level = 12 and se.overgrad_fafsa_opt_out = 'Yes'
        then 'E'
        when se.grade_level = 12 and se.has_fafsa = 'Yes'
        then 'C'
    end as s_stu_x__fafsa,

    case
        -- Newark is the only region with an EdPlan 504 report
        when se._dbt_source_project != 'kippnewark'
        then null
        when er._dbt_source_project is null
        then if(se.is_504, 1, 0)
        when se.enroll_status != 0
        then if(se.is_504, 1, 0)
        when ap.student_enrollment_key is not null
        then 1
        else 0
    end as s_nj_stu_x__pid_504_tf,

from roster as se
left join
    {{ ref("stg_powerschool__students") }} as s
    on se.student_number = s.student_number
    and se._dbt_source_project = s._dbt_source_project
left join
    {{ ref("int_powerschool__district_entry_date") }} as de
    on se.studentid = de.studentid
    and se._dbt_source_project = de._dbt_source_project
    and de.rn_entry = 1
left join
    grad_path_pivot as g
    on se.student_number = g.student_number
    and se._dbt_source_project = g._dbt_source_project
left join
    {{ ref("stg_powerschool__s_stu_x") }} as pfs
    on se.students_dcid = pfs.studentsdcid
    and se._dbt_source_project = pfs._dbt_source_project
left join
    active_504_plans as ap on se.student_enrollment_key = ap.student_enrollment_key
left join edplan_504_regions as er on se._dbt_source_project = er._dbt_source_project
left join
    {{ ref("dim_students") }} as ds on se.student_number = ds.lea_student_identifier
