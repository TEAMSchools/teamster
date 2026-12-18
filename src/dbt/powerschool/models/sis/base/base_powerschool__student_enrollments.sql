with
    enr_bools as (
        select
            enr.*,

            if(enr.entrydate <= cr.min_calendardate, true, false) as is_enrolled_fdos,

            case
                when enr.exitdate >= cr.max_calendardate
                then true
                when
                    current_date('{{ var("local_timezone") }}')
                    between enr.entrydate and enr.exitdate
                then true
                else false
            end as is_enrolled_recent,
        from {{ ref("int_powerschool__student_enrollment_union") }} as enr
        left join
            {{ ref("int_powerschool__calendar_rollup") }} as cr
            on enr.schoolid = cr.schoolid
            and enr.yearid = cr.yearid
            and enr.track = cr.track
    ),

    enr_bools_window as (
        select
            * except (
                cohort_graduated,
                year_in_school,
                year_in_network,
                is_enrolled_y1,
                is_enrolled_recent,
                is_enrolled_fdos,
                is_retained_year
            ),

            max(year_in_school) over (partition by studentid, yearid) as year_in_school,

            max(year_in_network) over (
                partition by studentid, yearid
            ) as year_in_network,

            max(is_enrolled_y1) over (partition by studentid, yearid) as is_enrolled_y1,

            max(is_enrolled_recent) over (
                partition by studentid, yearid
            ) as is_enrolled_recent,

            max(is_enrolled_fdos) over (
                partition by studentid, yearid
            ) as is_enrolled_fdos,

            max(is_retained_year) over (
                partition by studentid, yearid
            ) as is_retained_year,

            max(cohort_graduated) over (partition by studentid) as cohort_graduated,

            max(is_retained_year) over (partition by studentid) as is_retained_ever,
        from enr_bools
    ),

    with_boy_status as (
        select
            *,

            if(year_in_school = 1, cohort_primary, null) as cohort_secondary,
            if(year_in_network = 1, schoolid, null) as entry_schoolid,
            if(year_in_network = 1, grade_level, null) as entry_grade_level,

            case
                when grade_level = 99
                then 'Graduated'
                when year_in_network = 1 or grade_level_prev is null
                then 'New'
                when yearid - yearid_prev > 1
                then 'Re-Enrolled'
                when grade_level_prev < grade_level
                then 'Promoted'
                when grade_level_prev = grade_level
                then 'Retained'
                when grade_level_prev > grade_level
                then 'Demoted'
            end as boy_status,
        from enr_bools_window
    ),

    with_boy_status_window as (
        select
            * except (cohort_secondary, entry_schoolid, entry_grade_level),

            max(cohort_secondary) over (
                partition by studentid, schoolid
            ) as cohort_secondary,

            max(entry_schoolid) over (partition by studentid) as entry_schoolid,

            max(entry_grade_level) over (partition by studentid) as entry_grade_level,
        from with_boy_status
    ),

    program_enrollments as (
        select
            studentid,
            academic_year,
            specprog_name,
            enter_date,
            exit_date,
            sp_comment,
            rn_student_program_year_desc,

            -- exit before entry is a blank exit date (stored as 1900-01-01) or a
            -- typo; treat it as still open
            if(exit_date < enter_date, null, exit_date) as exit_date_or_open,

            least(
                current_date('{{ var("local_timezone") }}'),
                date(academic_year + 1, 6, 30)
            ) as as_of_date,
        from {{ ref("int_powerschool__spenrollments") }}
        where
            specprog_name in (
                'Tutoring',
                'Counseling Services',
                'Student Athlete',
                'Home Instruction',
                'High School Honors Program'
            )
    ),

    -- 1 row per student-year: each program's latest enrollment of the year
    programs as (
        select
            studentid,
            academic_year,

            max(
                if(
                    specprog_name = 'Tutoring' and rn_student_program_year_desc = 1,
                    enter_date,
                    null
                )
            ) as tutoring_enter_date,
            max(
                if(
                    specprog_name = 'Tutoring' and rn_student_program_year_desc = 1,
                    exit_date,
                    null
                )
            ) as tutoring_exit_date,
            max(
                if(
                    specprog_name = 'Counseling Services'
                    and rn_student_program_year_desc = 1,
                    enter_date,
                    null
                )
            ) as counseling_services_enter_date,
            max(
                if(
                    specprog_name = 'Counseling Services'
                    and rn_student_program_year_desc = 1,
                    exit_date,
                    null
                )
            ) as counseling_services_exit_date,
            max(
                if(
                    specprog_name = 'Student Athlete'
                    and rn_student_program_year_desc = 1,
                    enter_date,
                    null
                )
            ) as student_athlete_enter_date,
            max(
                if(
                    specprog_name = 'Student Athlete'
                    and rn_student_program_year_desc = 1,
                    exit_date,
                    null
                )
            ) as student_athlete_exit_date,
            max(
                if(
                    specprog_name = 'Home Instruction'
                    and rn_student_program_year_desc = 1,
                    enter_date,
                    null
                )
            ) as home_instruction_enter_date,
            max(
                if(
                    specprog_name = 'Home Instruction'
                    and rn_student_program_year_desc = 1,
                    exit_date,
                    null
                )
            ) as home_instruction_exit_date,
            max(
                if(
                    specprog_name = 'Home Instruction'
                    and rn_student_program_year_desc = 1,
                    sp_comment,
                    null
                )
            ) as home_instruction_sp_comment,

            -- enrolled in the honors program as of today, or as of June 30 for
            -- a past year
            logical_or(
                specprog_name = 'High School Honors Program'
                and enter_date <= as_of_date
                and (exit_date_or_open is null or exit_date_or_open >= as_of_date)
            ) as is_hs_honors_enrolled,
        from program_enrollments
        group by studentid, academic_year
    )

select
    enr.*,

    sch.name as school_name,
    sch.abbreviation as school_abbreviation,

    entry_sch.abbreviation as entry_school_abbreviation,

    scf.spedlep,
    scf.lep_status,
    scf.homeless_code,
    scf.is_homeless,
    scf.prevstudentid,

    adv.advisory_section_number,
    adv.advisory_name,
    adv.advisor_teachernumber,
    adv.advisor_lastfirst,

    pgm.tutoring_enter_date,
    pgm.tutoring_exit_date,
    pgm.counseling_services_enter_date,
    pgm.counseling_services_exit_date,
    pgm.student_athlete_enter_date,
    pgm.student_athlete_exit_date,
    pgm.home_instruction_enter_date,
    pgm.home_instruction_exit_date,
    pgm.home_instruction_sp_comment,

    {% if project_name != "kipppaterson" %}
        x1.exit_code as exit_code_kf, x2.exit_code as exit_code_ts,
    {% else %} null as exit_code_kf, null as exit_code_ts,
    {% endif %}

    coalesce(sp.is_self_contained, false) as is_self_contained,

    coalesce(ood.is_out_of_district, false) as is_out_of_district,

    coalesce(pgm.is_hs_honors_enrolled, false) as is_hs_honors_enrolled,

    {% if project_name != "kippmiami" %}
        coalesce(njr.pid_504_tf, njs.is_504, false) as is_504,
    {% else %} cast(null as bool) as is_504,
    {% endif %}

    if(ood.dcid is not null, ood.programid, enr.schoolid) as reporting_schoolid,

    if(ood.dcid is not null, ood.specprog_name, sch.name) as reporting_school_name,

    if(ood.dcid is not null, 'OD', sch.school_level) as school_level,

    {% if project_name != "kippmiami" %}
        if(
            enr.reenrollments_dcid is not null,
            njr.districtcoderesident,
            njs.districtcoderesident
        ) as districtcoderesident_stint,
    {% else %} cast(null as string) as districtcoderesident_stint,
    {% endif %}

    case
        when enr.grade_level = 99
        then enr.cohort_graduated
        when enr.grade_level >= 9
        then enr.cohort_secondary
        else enr.cohort_primary
    end as cohort,

from with_boy_status_window as enr
inner join
    {{ ref("stg_powerschool__schools") }} as sch on enr.schoolid = sch.school_number
left join
    {{ ref("stg_powerschool__schools") }} as entry_sch
    on enr.entry_schoolid = entry_sch.school_number
left join
    {{ ref("stg_powerschool__studentcorefields") }} as scf
    on enr.students_dcid = scf.studentsdcid
left join
    {{ ref("int_powerschool__advisory") }} as adv
    on enr.studentid = adv.studentid
    and enr.yearid = adv.yearid
    and enr.schoolid = adv.schoolid
left join
    {{ ref("int_powerschool__spenrollments") }} as sp
    on enr.studentid = sp.studentid
    and enr.academic_year = sp.academic_year
    and sp.is_self_contained
    and sp.rn_student_program_year_desc = 1
left join
    {{ ref("int_powerschool__spenrollments") }} as ood
    on enr.studentid = ood.studentid
    and enr.academic_year = ood.academic_year
    and ood.is_out_of_district
    and ood.rn_student_program_year_desc = 1
left join
    programs as pgm
    on enr.studentid = pgm.studentid
    and enr.academic_year = pgm.academic_year
{#- the Miami archive rebuild disables the NJ extension tables -#}
{% if project_name != "kippmiami" %}
    left join
        {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
        on enr.students_dcid = njs.studentsdcid
    left join
        {{ ref("stg_powerschool__s_nj_ren_x") }} as njr
        on enr.reenrollments_dcid = njr.reenrollmentsdcid
{% endif %}
{% if project_name != "kipppaterson" %}
    left join
        {{ ref("stg_powerschool__u_clg_et_stu") }} as x1
        on enr.students_dcid = x1.studentsdcid
        and enr.exitdate = x1.exit_date
    left join
        {{ ref("stg_powerschool__u_clg_et_stu_alt") }} as x2
        on enr.students_dcid = x2.studentsdcid
        and enr.exitdate = x2.exit_date
{% endif %}
