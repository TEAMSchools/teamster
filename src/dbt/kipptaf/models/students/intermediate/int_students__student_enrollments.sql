-- The powerschool package dropped the contact/emergency/pickup columns from
-- base_powerschool__student_enrollments; the contact surface now lives in
-- int_students__contacts_pivot, consumed downstream by int_extracts. This
-- comment also forces state:modified so CI rebuilds the wrapper against the
-- narrowed district schema.
{% set invalid_lunch_status = ["", "NoD", "1", "2"] %}

with
    union_relations as (
        {{
            dbt_utils.union_relations(
                relations=[
                    source(
                        "kippnewark_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                    source(
                        "kippcamden_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                    source(
                        "kipppaterson_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                ]
            )
        }}
    ),

    powerschool_conformed as (
        select
            *,

            regexp_extract(_dbt_source_relation, r'(kipp\w+)_') as _dbt_source_project,
        from union_relations
    ),

    focus_students as (
        select
            _dbt_source_project,
            ethnicity,
            fedethnicity,
            gender,
            gifted_and_talented,
            homeless_code,
            homeless_primary_nighttime_residence_code,
            is_504,
            is_homeless,
            lep_status,
            lunchstatus,
            middle_name,
            spedlep,
            state_studentnumber,
            student_number,

            florida_education_identifier as fleid,
        from {{ ref("int_focus__students") }}
    ),

    -- student attributes on the stint key; the stint model owns the stint
    student_attributes as (
        select
            pc._dbt_source_project,
            pc.student_number,
            pc.academic_year,
            pc.schoolid,
            pc.entrydate,
            pc.lunchstatus,
            pc.state_studentnumber,
            pc.first_name,
            pc.middle_name,
            pc.last_name,
            pc.lastfirst,
            pc.enroll_status,
            pc.dob,
            pc.fedethnicity,
            pc.gender,
            pc.ethnicity,
            pc.spedlep,
            pc.lep_status,
            pc.homeless_code,
            pc.is_homeless,
            pc.home_phone,

            -- the student spine owns the address pick (Finalsite over PowerSchool)
            ss.state,
            ss.street,
            ss.city,
            ss.zip,

            /* Focus only */
            cast(null as int64) as homeless_primary_nighttime_residence_code,
            cast(null as string) as gifted_and_talented,
            cast(null as string) as fleid,
            cast(null as bool) as is_504,
        from powerschool_conformed as pc
        left join
            {{ ref("int_students__students") }} as ss
            on pc.student_number = ss.student_number
            and pc._dbt_source_project = ss._dbt_source_project

        union all

        select
            enr._dbt_source_project,
            enr.network_student_number as student_number,
            enr.academic_year,
            enr.ps_schoolid as schoolid,
            enr.startdate as entrydate,
            stu.lunchstatus,
            stu.state_studentnumber,
            enr.student_first_name as first_name,
            stu.middle_name,
            enr.student_last_name as last_name,
            enr.student_name as lastfirst,
            enr.enroll_status,
            enr.dob,
            stu.fedethnicity,
            stu.gender,
            stu.ethnicity,
            stu.spedlep,
            stu.lep_status,
            stu.homeless_code,
            stu.is_homeless,
            -- PowerSchool only: no Focus source
            cast(null as string) as home_phone,
            enr.state,

            /* PowerSchool only: no Focus source */
            cast(null as string) as street,
            cast(null as string) as city,
            cast(null as string) as zip,

            /* Focus only */
            stu.homeless_primary_nighttime_residence_code,
            stu.gifted_and_talented,
            stu.fleid,
            stu.is_504,
        from {{ ref("int_focus__student_enrollment_roster") }} as enr
        left join
            focus_students as stu
            on enr.network_student_number = stu.student_number
            and enr._dbt_source_project = stu._dbt_source_project
    ),

    -- interleaved because ar.* below fixes the model's output column order
    stint_windows as (
        select
            es._dbt_source_relation,
            es._dbt_source_project,
            es.region,
            es.student_number,
            es.grade_level,
            es.schoolid,
            es.entrydate,
            es.exitdate,
            es.last_enrolled_date,
            es.entrycode,
            es.exitcode,
            sa.lunchstatus,
            sa.state_studentnumber,
            sa.first_name,
            sa.middle_name,
            sa.last_name,
            sa.lastfirst,
            sa.enroll_status,
            sa.dob,
            sa.state,
            sa.fedethnicity,
            sa.gender,
            sa.ethnicity,
            es.academic_year,
            es.cohort_primary,
            es.rn_all,
            es.rn_year,
            es.grade_level_prev,
            es.year_in_school,
            es.year_in_network,
            es.is_enrolled_y1,
            es.is_enrolled_recent,
            es.is_enrolled_fdos,
            es.is_retained_year,
            es.is_retained_ever,
            es.boy_status,
            es.cohort_secondary,
            es.entry_schoolid,
            es.entry_grade_level,
            es.school_name,
            es.school_abbreviation,
            sa.spedlep,
            sa.lep_status,
            sa.homeless_code,
            sa.is_homeless,
            es.advisory_section_number,
            es.advisory_name,
            es.advisor_lastfirst,
            es.is_out_of_district,
            es.reporting_schoolid,
            es.reporting_school_name,
            es.school_level,
            es.cohort,
            es.studentid,
            es.students_dcid,
            es.reenrollments_dcid,
            es.exitcomment,
            es.fteid,
            sa.street,
            sa.city,
            sa.zip,
            sa.home_phone,
            es.next_school,
            es.sched_nextyeargrade,
            es.highest_grade_level_achieved,
            es.yearid,
            es.track,
            es.rn_school,
            es.yearid_prev,
            es.rn_undergrad,
            es.cohort_graduated,
            es.prevstudentid,
            es.advisor_teachernumber,
            es.exit_code_kf,
            es.exit_code_ts,
            es.is_self_contained,
            sa.homeless_primary_nighttime_residence_code,
            sa.gifted_and_talented,
            sa.fleid,
            sa.is_504,
            es.is_enrolled_oct01_stint,
            es.is_enrolled_oct15_stint,
            es.is_enrolled_mar15_stint,
            es.rn_school_level,
            es.school_last_in_session_date,
            es.enrolled_window_start_date,
            es.enrolled_window_end_date,
            es.districtcoderesident_stint,
            es.code_location,
            es.pearson_local_student_identifier,
            es.has_enrolled_day,
            es.is_enrolled_oct01,
            es.is_enrolled_oct15,
            es.is_enrolled_mar15,
        from {{ ref("int_students__enrollment_stints") }} as es
        left join
            student_attributes as sa
            on es.student_number = sa.student_number
            and es._dbt_source_project = sa._dbt_source_project
            and es.academic_year = sa.academic_year
            -- graduate placeholders have no entrydate, and schoolid can be null
            and es.schoolid is not distinct from sa.schoolid
            and es.entrydate is not distinct from sa.entrydate
    )

select
    ar.* except (
        -- PowerSchool day-after date; consumers read last_enrolled_date
        exitdate,
        lep_status,
        lunchstatus,
        spedlep,
        prevstudentid,
        homeless_code,
        homeless_primary_nighttime_residence_code,
        gifted_and_talented,
        is_504,
        -- projected below in their output positions
        districtcoderesident_stint,
        code_location,
        pearson_local_student_identifier,
        has_enrolled_day,
        is_enrolled_oct01,
        is_enrolled_oct15,
        is_enrolled_mar15
    ),

    ar.code_location,
    ar.pearson_local_student_identifier,

    /* regional differences */
    -- fleid comes only from Focus (florida_education_identifier), via ar.*;
    -- the PowerSchool u_studentsuserfields copy is retired.
    suf.newark_enrollment_number,
    suf.infosnap_id,
    suf.infosnap_opt_in,
    suf.media_release,
    suf.rides_staff,

    njs.districtcoderesident,
    njs.referral_date,
    njs.parental_consent_eval_date,
    njs.eligibility_determ_date,
    njs.initial_iep_meeting_date,
    njs.parent_consent_intial_iep_date,
    njs.annual_iep_review_meeting_date,
    njs.reevaluation_date,
    njs.parent_consent_obtain_code,
    njs.initial_process_delay_reason,
    njs.special_education_placement,
    njs.time_in_regular_program,
    njs.early_intervention_yn,
    njs.determined_ineligible_yn,
    njs.counseling_services_yn,
    njs.occupational_therapy_serv_yn,
    njs.physical_therapy_services_yn,
    njs.speech_lang_theapy_services_yn,
    njs.other_related_services_yn,
    njs.lepbegindate,
    njs.lependdate,
    njs.lep_tf,
    njs.liep_parent_refusal_date,
    njs.programtypecode,
    njs.home_language,

    sr.mail as advisor_email,
    sr.work_cell as advisor_phone,

    tpd.total_balance as lunch_balance,

    adb.id as salesforce_contact_id,
    adb.college_match_display_gpa as salesforce_contact_college_match_display_gpa,
    adb.kipp_hs_class as salesforce_contact_kipp_hs_class,
    adb.owner_id as salesforce_contact_owner_id,
    adb.graduation_year,

    adbu.name as salesforce_contact_owner_name,
    adbu.phone as salesforce_contact_owner_phone,
    adbu.email as salesforce_contact_owner_email,

    ill.student_id as illuminate_student_id,

    -- gifted_and_talented only ever existed on the Miami relation of
    -- stg_powerschool__u_studentsuserfields, dropped from that union; suf
    -- never contributed a real value here. ar.gifted_and_talented (from
    -- int_focus__students, via focus_conformed) covers Miami instead.
    coalesce(
        njs.gifted_and_talented, ar.gifted_and_talented, 'N'
    ) as gifted_and_talented,

    -- NJ reads PID_504_TF: the past-enrollment copy (njr, joined on
    -- reenrollments_dcid) when one exists, else the student record (njs). Focus
    -- never populates those dcids, so Miami reads int_focus__students.is_504;
    -- null there means unset, not the fabricated negative false would imply.
    if(
        ar.region = 'Miami', ar.is_504, coalesce(njr.pid_504_tf, njs.is_504, false)
    ) as is_504,

    ar.districtcoderesident_stint,

    if(
        current_date('{{ var("local_timezone") }}')
        between tut.enter_date and tut.exit_date,
        true,
        false
    ) as is_tutoring,

    if(sip.students_student_number is not null, true, false) as is_sipps,

    coalesce(adb.kipp_hs_class, ar.cohort) as ktc_cohort,

    sl.google_email as student_email_google,

    /* Both Paterson carve-outs here went stale in 4e11acd72, which retired the
    PowerSchool student_email path they were withheld for -- Paterson's Google
    address is now the login generator's google_email like every other region,
    so the username and password behind it come from the same place. Leaving the
    password null failed every Paterson row of the Google Directory user sync
    (#4756). The Miami SPED exception below is NOT stale: Miami has no rows in
    the edplan njsmart union, so it must keep reading ar.spedlep or its IEP data
    drops to null. Paterson used to share that exception and no longer does --
    it now pulls EdPlan like Newark and Camden. */
    sl.username as student_web_id,
    sl.default_password as student_web_password,

    if(ar.region = 'Miami' and fte.survey_2 is not null, true, false) as is_fldoe_fte_2,
    if(ar.region = 'Miami' and fte.survey_3 is not null, true, false) as is_fldoe_fte_3,
    if(
        ar.region = 'Miami' and fte.survey_2 is not null and fte.survey_3 is not null,
        true,
        false
    ) as is_fldoe_fte_all,

    if(
        ar.region = 'Miami', ar.spedlep, sped.special_education_code
    ) as special_education_code,

    if(adb.latest_fafsa_date is null, 'No', 'Yes') as salesforce_contact_df_has_fafsa,

    /* The NJ re-enrollment extension records homelessness per enrollment stint,
    but is not written until well after year end -- it is empty for the current
    year. The student-level tables are maintained live yet overwritten in place,
    so they describe only current status. Reading the current year from the
    student-level tables and closed years from the re-enrollment extension keeps
    both the live value and the history accurate (#4814). */
    if(
        ar.academic_year = {{ var("current_academic_year") }},
        ar.homeless_code,
        njr.homeless_code
    ) as homeless_code,

    -- njs (stg_powerschool__s_nj_stu_x) only ever matches NJ, via
    -- students_dcid; ar.homeless_primary_nighttime_residence_code (from
    -- int_focus__students, via focus_conformed) is the Miami equivalent and is
    -- only ever populated there. The two never overlap, so coalescing is safe.
    if(
        ar.academic_year = {{ var("current_academic_year") }},
        coalesce(
            njs.homelessprimarynighttimeres,
            ar.homeless_primary_nighttime_residence_code
        ),
        njr.homelessprimarynighttimeres
    ) as homeless_primary_nighttime_residence_code,

    -- the student-level table is overwritten in place and has no re-enrollment
    -- copy, so only the current year's value is known
    if(
        ar.academic_year = {{ var("current_academic_year") }},
        njs.is_graduation_iep_exempt_ela,
        null
    ) as is_graduation_iep_exempt_ela,

    if(
        ar.academic_year = {{ var("current_academic_year") }},
        njs.is_graduation_iep_exempt_math,
        null
    ) as is_graduation_iep_exempt_math,

    coalesce(if(ar.region = 'Miami', ar.spedlep, sped.spedlep), 'No IEP') as spedlep,

    case
        when ar.region = 'Miami'
        then ar.lep_status
        when njs.lepbegindate is null
        then false
        when njs.lependdate < ar.entrydate
        then false
        when njs.lepbegindate <= ar.last_enrolled_date
        then true
        else false
    end as lep_status,

    case
        when ar.lunchstatus in unnest({{ invalid_lunch_status }})
        then null
        when ar.academic_year < {{ var("current_academic_year") }}
        then ar.lunchstatus
        when ar.region = 'Miami'
        then ar.lunchstatus
        when ar.rn_year = 1
        then tpd.eligibility_name
    end as lunch_status,

    case
        when ar.academic_year < {{ var("current_academic_year") }}
        then ar.lunchstatus
        when ar.region = 'Miami'
        then ar.lunchstatus
        when ar.rn_year = 1
        then
            case
                when tpd.is_directly_certified
                then 'Direct Certification'
                when tpd.eligibility_determination_reason is null
                then 'No Application'
                else tpd.eligibility || ' - ' || tpd.eligibility_determination_reason
            end
    end as lunch_application_status,

    case
        when adb.college_match_display_gpa >= 3.50
        then '3.50+'
        when adb.college_match_display_gpa >= 3.00
        then '3.00-3.49'
        when adb.college_match_display_gpa >= 2.50
        then '2.50-2.99'
        when adb.college_match_display_gpa >= 2.00
        then '2.00-2.49'
        when adb.college_match_display_gpa < 2.00
        then '<2.00'
        else 'No GPA'
    end as salesforce_contact_college_match_gpa_band,

    if(
        extract(
            month
            from coalesce(adb.actual_hs_graduation_date, adb.expected_hs_graduation)
        )
        < 10,
        extract(
            year
            from coalesce(adb.actual_hs_graduation_date, adb.expected_hs_graduation)
        ),
        extract(
            year
            from coalesce(adb.actual_hs_graduation_date, adb.expected_hs_graduation)
        )
        + 1
    ) as salesforce_graduation_year,

    ar.has_enrolled_day,
    ar.is_enrolled_oct01,
    ar.is_enrolled_oct15,
    ar.is_enrolled_mar15,

from stint_windows as ar
left join
    {{ ref("stg_powerschool__u_studentsuserfields") }} as suf
    on ar.students_dcid = suf.studentsdcid
    and ar._dbt_source_project = suf._dbt_source_project
left join
    {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
    on ar.students_dcid = njs.studentsdcid
    and ar._dbt_source_project = njs._dbt_source_project
left join
    {{ ref("stg_powerschool__s_nj_ren_x") }} as njr
    on ar.reenrollments_dcid = njr.reenrollmentsdcid
    and ar._dbt_source_project = njr._dbt_source_project
left join
    {{ ref("stg_people__student_logins") }} as sl
    on ar.student_number = sl.student_number
left join
    {{ ref("int_people__staff_roster") }} as sr
    on ar.advisor_teachernumber = sr.powerschool_teacher_number
left join
    {{ ref("int_edplan__njsmart_powerschool_union") }} as sped
    on ar.student_number = sped.student_number
    and ar.academic_year = sped.academic_year
    and ar._dbt_source_project = sped._dbt_source_project
    and sped.rn_student_year_desc = 1
left join
    {{ ref("stg_titan__person_data") }} as tpd
    on ar.student_number = tpd.person_identifier
    and ar.academic_year = tpd.academic_year
    and ar._dbt_source_project = tpd._dbt_source_project
left join
    {{ ref("int_fldoe__fte_pivot") }} as fte
    on ar.state_studentnumber = fte.student_id
    and ar.academic_year = fte.academic_year
    and ar._dbt_source_project = fte._dbt_source_project
left join
    {{ ref("stg_kippadb__contact") }} as adb
    on ar.student_number = adb.school_specific_id
left join {{ ref("stg_kippadb__user") }} as adbu on adb.owner_id = adbu.id
left join
    {{ ref("stg_illuminate__public__students") }} as ill
    on ar.student_number = ill.local_student_id
left join
    {{ ref("int_students__program_enrollments") }} as tut
    on ar.studentid = tut.studentid
    and ar.academic_year = tut.academic_year
    and ar._dbt_source_project = tut._dbt_source_project
    and tut.specprog_name = 'Tutoring'
    and tut.rn_student_program_year_desc = 1
left join
    {{ ref("int_students__course_enrollments") }} as sip
    on ar.student_number = sip.students_student_number
    and ar.academic_year = sip.cc_academic_year
    and ar._dbt_source_project = sip._dbt_source_project
    -- the SIPPS foundational reading intervention course
    and sip.courses_course_number = 'SEM01099G1'
    and sip.rn_course_number_year = 1
    and not sip.is_dropped_section
