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

    focus_students as (
        select
            _dbt_source_project,
            ethnicity,
            fedethnicity,
            gifted_and_talented,
            homeless_code,
            homeless_primary_nighttime_residence_code,
            is_homeless,
            lep_status,
            lunchstatus,
            spedlep,
            student_number,
        from {{ ref("int_focus__students") }}
    ),

    -- per-stint attributes int_students__students does not reproduce
    stint_attributes as (
        select
            student_number,
            academic_year,
            schoolid,
            entrydate,
            lunchstatus,
            lastfirst,
            fedethnicity,
            ethnicity,
            spedlep,
            lep_status,
            homeless_code,
            is_homeless,

            regexp_extract(_dbt_source_relation, r'(kipp\w+)_') as _dbt_source_project,

            /* Focus only */
            cast(null as int64) as homeless_primary_nighttime_residence_code,
            cast(null as string) as gifted_and_talented,
            cast(null as string) as `state`,
        from union_relations

        union all

        select
            enr.network_student_number as student_number,
            enr.academic_year,
            enr.ps_schoolid as schoolid,
            enr.startdate as entrydate,
            stu.lunchstatus,
            enr.student_name as lastfirst,
            stu.fedethnicity,
            stu.ethnicity,
            stu.spedlep,
            stu.lep_status,
            stu.homeless_code,
            stu.is_homeless,
            enr._dbt_source_project,

            /* Focus only */
            stu.homeless_primary_nighttime_residence_code,
            stu.gifted_and_talented,
            enr.state,
        from {{ ref("int_focus__student_enrollment_roster") }} as enr
        left join
            focus_students as stu
            on enr.network_student_number = stu.student_number
            and enr._dbt_source_project = stu._dbt_source_project
    ),

    program_enrollments as (
        select
            studentid,
            academic_year,
            _dbt_source_project,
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
        from {{ ref("int_students__program_enrollments") }}
        where
            specprog_name in (
                'Tutoring',
                'Counseling Services',
                'Student Athlete',
                'Home Instruction',
                'High School Honors Program'
            )
    ),

    -- 1 row per student-year: each program's latest enrollment of the year, so
    -- the extract reads the program view once instead of once per program
    programs as (
        select
            studentid,
            academic_year,
            _dbt_source_project,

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
        group by studentid, academic_year, _dbt_source_project
    ),

    stints as (
        select
            es.*,

            sa.lunchstatus,
            sa.lastfirst,
            sa.fedethnicity,
            sa.ethnicity,
            sa.spedlep,
            sa.lep_status,
            sa.homeless_code,
            sa.is_homeless,
            sa.homeless_primary_nighttime_residence_code,
            sa.gifted_and_talented,

            ss.first_name,
            ss.middle_name,
            ss.last_name,
            ss.enroll_status,
            ss.dob,
            ss.gender,
            ss.state_studentnumber,
            ss.home_phone,
            ss.street,
            ss.city,
            ss.zip,

            ss.florida_education_identifier as fleid,

            syr.school_last_in_session_date,

            pgm.counseling_services_enter_date,
            pgm.counseling_services_exit_date,
            pgm.student_athlete_enter_date,
            pgm.student_athlete_exit_date,
            pgm.home_instruction_enter_date,
            pgm.home_instruction_exit_date,
            pgm.home_instruction_sp_comment,
            pgm.is_hs_honors_enrolled,

            -- the address state: Focus's for Miami, the student spine's elsewhere
            if(es.region = 'Miami', sa.state, ss.state) as address_state,

            -- PowerSchool keeps only the current value, so past years are unknown
            if(
                es.academic_year = {{ var("current_academic_year") }},
                nji.is_graduation_iep_exempt_ela,
                null
            ) as is_graduation_iep_exempt_ela,

            if(
                es.academic_year = {{ var("current_academic_year") }},
                nji.is_graduation_iep_exempt_math,
                null
            ) as is_graduation_iep_exempt_math,

            {{
                enrolled_window_start_date(
                    "es.entrydate", "syr.school_first_in_session_date"
                )
            }} as enrolled_window_start_date,

            {{
                enrolled_window_end_date(
                    "es.last_enrolled_date", "syr.school_last_in_session_date"
                )
            }} as enrolled_window_end_date,

            {{
                has_enrolled_day(
                    "es.entrydate",
                    "es.last_enrolled_date",
                    "syr.school_first_in_session_date",
                    "syr.school_last_in_session_date",
                )
            }} as has_enrolled_day,

            {{ is_tutoring("pgm.tutoring_enter_date", "pgm.tutoring_exit_date") }}
            as is_tutoring,
        from {{ ref("int_students__enrollment_stints") }} as es
        left join
            stint_attributes as sa
            on es.student_number = sa.student_number
            and es._dbt_source_project = sa._dbt_source_project
            and es.academic_year = sa.academic_year
            -- graduate placeholders have no entrydate, and schoolid can be null
            and es.schoolid is not distinct from sa.schoolid
            and es.entrydate is not distinct from sa.entrydate
        left join
            {{ ref("int_students__students") }} as ss
            on es.student_number = ss.student_number
            and es._dbt_source_project = ss._dbt_source_project
        left join
            {{ ref("stg_powerschool__s_nj_stu_x") }} as nji
            on ss.dcid = nji.studentsdcid
            and ss._dbt_source_project = nji._dbt_source_project
        left join
            {{ ref("int_students__school_year_rollup") }} as syr
            on es.schoolid = syr.schoolid
            and es._dbt_source_project = syr._dbt_source_project
            and es.academic_year = syr.academic_year
        left join
            programs as pgm
            on es.studentid = pgm.studentid
            and es.academic_year = pgm.academic_year
            and es._dbt_source_project = pgm._dbt_source_project
    ),

    student_enrollments as (
        select
            ar.* except (
                gifted_and_talented,
                homeless_code,
                homeless_primary_nighttime_residence_code,
                spedlep,
                lep_status
            ),

            /* regional differences */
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
            adb.college_match_display_gpa
            as salesforce_contact_college_match_display_gpa,
            adb.kipp_hs_class as salesforce_contact_kipp_hs_class,
            adb.owner_id as salesforce_contact_owner_id,
            adb.graduation_year,

            adbu.name as salesforce_contact_owner_name,
            adbu.phone as salesforce_contact_owner_phone,
            adbu.email as salesforce_contact_owner_email,

            ill.student_id as illuminate_student_id,

            -- ar.gifted_and_talented (stint_attributes) is the Miami source
            coalesce(
                njs.gifted_and_talented, ar.gifted_and_talented, 'N'
            ) as gifted_and_talented,

            if(sip.students_student_number is not null, true, false) as is_sipps,

            coalesce(adb.kipp_hs_class, ar.cohort) as ktc_cohort,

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
            sl.google_email as student_email_google,

            if(
                ar.region = 'Miami' and fte.survey_2 is not null, true, false
            ) as is_fldoe_fte_2,
            if(
                ar.region = 'Miami' and fte.survey_3 is not null, true, false
            ) as is_fldoe_fte_3,
            if(
                ar.region = 'Miami'
                and fte.survey_2 is not null
                and fte.survey_3 is not null,
                true,
                false
            ) as is_fldoe_fte_all,

            if(
                ar.region = 'Miami', ar.spedlep, sped.special_education_code
            ) as special_education_code,

            if(
                adb.latest_fafsa_date is null, 'No', 'Yes'
            ) as salesforce_contact_df_has_fafsa,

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
            -- students_dcid; ar.homeless_primary_nighttime_residence_code
            -- (stint_attributes) is the Miami equivalent and is only ever populated
            -- there. The two never overlap, so coalescing is safe.
            if(
                ar.academic_year = {{ var("current_academic_year") }},
                coalesce(
                    njs.homelessprimarynighttimeres,
                    ar.homeless_primary_nighttime_residence_code
                ),
                njr.homelessprimarynighttimeres
            ) as homeless_primary_nighttime_residence_code,

            coalesce(
                if(ar.region = 'Miami', ar.spedlep, sped.spedlep), 'No IEP'
            ) as spedlep,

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
                        else
                            tpd.eligibility
                            || ' - '
                            || tpd.eligibility_determination_reason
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
                    from
                        coalesce(
                            adb.actual_hs_graduation_date, adb.expected_hs_graduation
                        )
                )
                < 10,
                extract(
                    year
                    from
                        coalesce(
                            adb.actual_hs_graduation_date, adb.expected_hs_graduation
                        )
                ),
                extract(
                    year
                    from
                        coalesce(
                            adb.actual_hs_graduation_date, adb.expected_hs_graduation
                        )
                )
                + 1
            ) as salesforce_graduation_year,

        from stints as ar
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
            {{ ref("int_students__course_enrollments") }} as sip
            on ar.student_number = sip.students_student_number
            and ar.academic_year = sip.cc_academic_year
            and ar._dbt_source_project = sip._dbt_source_project
            -- the SIPPS foundational reading intervention course
            and sip.courses_course_number = 'SEM01099G1'
            and sip.rn_course_number_year = 1
            and not sip.is_dropped_section
    ),

    school_year_start as (
        select distinct
            _dbt_source_project, academic_year, schoolid, first_day_school_year,
        from {{ ref("int_students__calendar_week") }}
    ),

    enrollments as (
        select
            *,

            if(
                school_level = 'MS', school_abbreviation, null
            ) as ms_school_abbreviation,
            if(
                school_level = 'ES', school_abbreviation, null
            ) as es_school_abbreviation,
            -- + 1: the last enrolled day counts
            if(
                grade_level != 99,
                date_diff(last_enrolled_date, entrydate, day) + 1,
                null
            ) as days_enrolled,

            -- finished grade 4: enrolled through at least June 1 of the spring
            if(
                grade_level = 4
                and last_enrolled_date >= date(academic_year + 1, 6, 1)
                and last_enrolled_date < current_date('{{ var("local_timezone") }}'),
                school_abbreviation,
                null
            ) as es_grad_school_abbreviation,
        from student_enrollments
    ),

    windowed as (
        select
            * except (
                ms_school_abbreviation,
                es_school_abbreviation,
                es_grad_school_abbreviation,
                days_enrolled
            ),

            first_value(ms_school_abbreviation ignore nulls) over (
                partition by _dbt_source_project, student_number
                order by rn_all asc
                rows between unbounded preceding and unbounded following
            ) as ms_attended,

            first_value(es_school_abbreviation ignore nulls) over (
                partition by _dbt_source_project, student_number
                order by rn_all asc
                rows between unbounded preceding and unbounded following
            ) as es_attended,

            first_value(es_grad_school_abbreviation ignore nulls) over (
                partition by _dbt_source_project, student_number
                order by rn_all asc
                rows between unbounded preceding and unbounded following
            ) as es_graduated,

            sum(days_enrolled) over (
                partition by _dbt_source_project, academic_year, student_number
            ) as days_enrolled_year,
        from enrollments
    ),

    -- keyed on the year BEFORE its own, so the join below matches
    -- academic_year + 1 and nothing else
    next_year as (
        select
            student_number,
            schoolid,
            school_abbreviation,

            academic_year - 1 as prior_academic_year,
        from enrollments
        where rn_year = 1
    ),

    mia_territory as (
        select
            _dbt_source_project,
            roster_name as territory,
            student_school_id,

            row_number() over (
                partition by student_school_id order by roster_id asc
            ) as rn_territory,

        from {{ ref("int_deanslist__roster_assignments") }}
        where school_id = 472 and roster_type = 'House' and active = 'Y'
    ),

    graduation_pathway_m as (
        select
            _dbt_source_project,
            studentsdcid,

            case
                when is_graduation_iep_exempt_math and is_graduation_iep_exempt_ela
                then 'Yes'
                when is_graduation_iep_exempt_math
                then 'Math only. No ELA match.'
                when is_graduation_iep_exempt_ela
                then 'ELA only. No Math match.'
            end as grad_iep_exempt_overall,

        from {{ ref("stg_powerschool__s_nj_stu_x") }}
        where is_graduation_iep_exempt_math or is_graduation_iep_exempt_ela
    )

select
    e._dbt_source_relation,
    e._dbt_source_project,
    e.region,
    e.student_number,
    e.grade_level,
    e.schoolid,
    e.entrydate,
    e.last_enrolled_date,
    e.entrycode,
    e.exitcode,
    e.enroll_status,
    e.dob,
    e.fedethnicity,
    e.gender,
    e.ethnicity,
    e.academic_year,
    e.cohort_primary,
    e.rn_all,
    e.rn_year,
    e.grade_level_prev,
    e.year_in_school,
    e.year_in_network,
    e.is_enrolled_y1,
    e.is_enrolled_recent,
    e.is_enrolled_fdos,
    e.is_retained_year,
    e.is_retained_ever,
    e.boy_status,
    e.cohort_secondary,
    e.entry_schoolid,
    e.entry_grade_level,
    e.school_name,
    e.is_homeless,
    e.homeless_code,
    e.homeless_primary_nighttime_residence_code,
    e.advisory_name,
    e.advisor_lastfirst,
    e.is_out_of_district,
    e.reporting_schoolid,
    e.reporting_school_name,
    e.school_level,
    e.cohort,
    e.studentid,
    e.students_dcid,
    e.reenrollments_dcid,
    e.exitcomment,
    e.fteid,
    e.street,
    e.city,
    e.zip,
    e.address_state,
    e.home_phone,
    e.next_school,
    e.sched_nextyeargrade,
    e.highest_grade_level_achieved,
    e.yearid,
    e.track,
    e.rn_school,
    e.yearid_prev,
    e.rn_undergrad,
    e.cohort_graduated,
    e.advisor_teachernumber,
    e.exit_code_kf,
    e.exit_code_ts,
    e.is_self_contained,
    e.fleid,
    e.is_enrolled_oct01_stint,
    e.is_enrolled_oct15_stint,
    e.is_enrolled_mar15_stint,
    e.rn_school_level,
    e.school_last_in_session_date,
    e.enrolled_window_start_date,
    e.enrolled_window_end_date,
    e.code_location,
    e.pearson_local_student_identifier,
    e.newark_enrollment_number,
    e.infosnap_id,
    e.infosnap_opt_in,
    e.media_release,
    e.rides_staff,
    e.districtcoderesident,
    e.referral_date,
    e.parental_consent_eval_date,
    e.eligibility_determ_date,
    e.initial_iep_meeting_date,
    e.parent_consent_intial_iep_date,
    e.annual_iep_review_meeting_date,
    e.reevaluation_date,
    e.parent_consent_obtain_code,
    e.initial_process_delay_reason,
    e.special_education_placement,
    e.time_in_regular_program,
    e.early_intervention_yn,
    e.determined_ineligible_yn,
    e.counseling_services_yn,
    e.occupational_therapy_serv_yn,
    e.physical_therapy_services_yn,
    e.speech_lang_theapy_services_yn,
    e.other_related_services_yn,
    e.lepbegindate,
    e.lependdate,
    e.lep_tf,
    e.liep_parent_refusal_date,
    e.programtypecode,
    e.home_language,
    e.advisor_email,
    e.advisor_phone,
    e.lunch_balance,
    e.salesforce_contact_kipp_hs_class,
    e.salesforce_contact_owner_id,
    e.graduation_year,
    e.salesforce_contact_owner_phone,
    e.salesforce_contact_owner_email,
    e.illuminate_student_id,
    e.gifted_and_talented,
    e.is_504,
    e.districtcoderesident_stint,
    e.is_tutoring,
    e.is_sipps,
    e.ktc_cohort,
    e.student_web_id,
    e.student_web_password,
    e.is_fldoe_fte_2,
    e.is_fldoe_fte_3,
    e.is_fldoe_fte_all,
    e.special_education_code,
    e.is_graduation_iep_exempt_ela,
    e.is_graduation_iep_exempt_math,
    e.spedlep,
    e.lep_status,
    e.lunch_status,
    e.lunch_application_status,
    e.salesforce_graduation_year,
    e.has_enrolled_day,
    e.is_enrolled_oct01,
    e.is_enrolled_oct15,
    e.is_enrolled_mar15,
    e.ms_attended,
    e.es_attended,
    e.es_graduated,

    sc.contact_1_name,
    sc.contact_1_relationship,
    sc.contact_1_email_current,
    sc.contact_1_phone_mobile,
    sc.contact_1_phone_home,
    sc.contact_1_phone_daytime,
    sc.contact_1_phone_work,
    sc.contact_1_phone_primary,
    sc.contact_1_address_home,
    sc.contact_2_name,
    sc.contact_2_relationship,
    sc.contact_2_email_current,
    sc.contact_2_phone_mobile,
    sc.contact_2_phone_home,
    sc.contact_2_phone_daytime,
    sc.contact_2_phone_work,
    sc.contact_2_phone_primary,
    sc.contact_2_address_home,
    sc.emergency_1_name,
    sc.emergency_1_relationship,
    sc.emergency_1_email_current,
    sc.emergency_1_phone_mobile,
    sc.emergency_1_phone_home,
    sc.emergency_1_phone_daytime,
    sc.emergency_1_phone_work,
    sc.emergency_1_phone_primary,
    sc.emergency_1_address_home,
    sc.emergency_2_name,
    sc.emergency_2_relationship,
    sc.emergency_2_email_current,
    sc.emergency_2_phone_mobile,
    sc.emergency_2_phone_home,
    sc.emergency_2_phone_daytime,
    sc.emergency_2_phone_work,
    sc.emergency_2_phone_primary,
    sc.emergency_2_address_home,
    sc.emergency_3_name,
    sc.emergency_3_relationship,
    sc.emergency_3_email_current,
    sc.emergency_3_phone_mobile,
    sc.emergency_3_phone_home,
    sc.emergency_3_phone_daytime,
    sc.emergency_3_phone_work,
    sc.emergency_3_phone_primary,
    sc.emergency_3_address_home,
    sc.emergency_4_name,
    sc.emergency_4_relationship,
    sc.emergency_4_email_current,
    sc.emergency_4_phone_mobile,
    sc.emergency_4_phone_home,
    sc.emergency_4_phone_daytime,
    sc.emergency_4_phone_work,
    sc.emergency_4_phone_primary,
    sc.emergency_4_address_home,
    sc.pickup_1_name,
    sc.pickup_1_relationship,
    sc.pickup_1_email_current,
    sc.pickup_1_phone_mobile,
    sc.pickup_1_phone_home,
    sc.pickup_1_phone_daytime,
    sc.pickup_1_phone_work,
    sc.pickup_1_phone_primary,
    sc.pickup_1_address_home,
    sc.pickup_2_name,
    sc.pickup_2_relationship,
    sc.pickup_2_email_current,
    sc.pickup_2_phone_mobile,
    sc.pickup_2_phone_home,
    sc.pickup_2_phone_daytime,
    sc.pickup_2_phone_work,
    sc.pickup_2_phone_primary,
    sc.pickup_2_address_home,
    sc.pickup_3_name,
    sc.pickup_3_relationship,
    sc.pickup_3_email_current,
    sc.pickup_3_phone_mobile,
    sc.pickup_3_phone_home,
    sc.pickup_3_phone_daytime,
    sc.pickup_3_phone_work,
    sc.pickup_3_phone_primary,
    sc.pickup_3_address_home,

    e.lastfirst as student_name,
    e.last_name as student_last_name,
    e.first_name as student_first_name,
    e.middle_name as student_middle_name,
    e.school_abbreviation as school,
    e.advisory_section_number as team,
    e.student_email_google as student_email,
    e.salesforce_contact_id as salesforce_id,
    e.salesforce_contact_df_has_fafsa as has_fafsa,
    e.salesforce_contact_college_match_display_gpa as college_match_gpa,
    e.salesforce_contact_college_match_gpa_band as college_match_gpa_bands,
    e.salesforce_contact_owner_name as contact_owner_name,

    lc.location_region as region_official_name,
    lc.location_deanslist_school_id as deanslist_school_id,

    mt.territory,

    e.home_instruction_enter_date,
    e.home_instruction_exit_date,
    e.home_instruction_sp_comment,

    hos.head_of_school_preferred_name_lastfirst as hos,
    hos.school_leader_preferred_name_lastfirst as school_leader,
    hos.school_leader_sam_account_name as school_leader_tableau_username,

    ovg.best_guess_pathway,

    ada.ada_term_q1 as ada_unweighted_term_q1,
    ada.ada_semester_s1 as ada_unweighted_semester_s1,
    ada.ada_year as unweighted_ada,
    ada.ada_weighted_term_q1,
    ada.ada_weighted_semester_s1,
    ada.ada_weighted_year as weighted_ada,
    ada.sum_absences_year as absences_unexcused_year,

    adapy.ada_year as ada_unweighted_year_prev,
    adapy.ada_weighted_year as ada_weighted_year_prev,

    gc.cumulative_y1_gpa,
    gc.cumulative_y1_gpa_unweighted,
    gc.cumulative_y1_gpa_projected,
    gc.cumulative_y1_gpa_projected_s1,
    gc.cumulative_y1_gpa_projected_s1_unweighted,
    gc.cumulative_y1_gpa_projected_unweighted,
    gc.core_cumulative_y1_gpa,
    gc.earned_credits_cum,
    gc.earned_credits_cum_projected,
    gc.potential_credits_cum,

    nxt.school_abbreviation as next_year_school,
    nxt.schoolid as next_year_schoolid,

    'KTAF' as district,

    concat(e.region, e.school_level) as region_school_level,

    coalesce(sc.contact_1_email_current, sc.contact_2_email_current) as guardian_email,

    cast(e.academic_year as string)
    || '-'
    || right(cast(e.academic_year + 1 as string), 2) as academic_year_display,

    if(ovg.fafsa_opt_out is not null, 'Yes', 'No') as overgrad_fafsa_opt_out,

    if(
        e.enroll_status = 0 and mc.grad_iep_exempt_overall is not null,
        mc.grad_iep_exempt_overall,
        'Not Grad IEP Exempt'
    ) as grad_iep_exempt_status_overall,

    if(e.spedlep like 'SPED%', 'Has IEP', 'No IEP') as iep_status,
    if(e.lep_status, 'ML', 'Not ML') as ml_status,
    if(e.is_504, 'Has 504', 'No 504') as status_504,
    if(
        e.is_self_contained, 'Self-contained', 'Not self-contained'
    ) as self_contained_status,

    if(e.region = 'Miami', e.fleid, e.state_studentnumber) as state_studentnumber,
    /* temporary: Miami uses a different ID field until we have alignment on ids */
    if(
        e.region = 'Miami', e.state_studentnumber, null
    ) as secondary_state_studentnumber,

    /* starting SY26, HS uses weighted ADA */
    if(
        e.school_level = 'HS' and e.academic_year >= 2025,
        ada.ada_weighted_year,
        ada.ada_year
    ) as `ada`,

    if(
        e.salesforce_contact_df_has_fafsa = 'Yes' or ovg.fafsa_opt_out is not null,
        true,
        false
    ) as met_fafsa_requirement,

    if(
        current_date('{{ var("local_timezone") }}')
        between e.counseling_services_enter_date and e.counseling_services_exit_date,
        1,
        null
    ) as is_counseling_services,

    if(
        current_date('{{ var("local_timezone") }}')
        between e.student_athlete_enter_date and e.student_athlete_exit_date,
        1,
        null
    ) as is_student_athlete,

    if(
        gc.cumulative_y1_gpa_projected_unweighted_band
        < gc.cumulative_y1_gpa_unweighted_band,
        true,
        false
    ) as student_slideback,

    if(
        (
            (
                e.school_level = 'HS'
                and e.academic_year >= 2025
                and ada.ada_weighted_year >= 0.80
            )
            or ada.ada_year >= 0.80
        )
        and gc.cumulative_y1_gpa < 2.0,
        true,
        false
    ) as is_ada_above_or_at_80_cum_gpa_less_2,

    if(
        e.last_enrolled_date < cal.first_day_school_year, true, false
    ) as is_pre_year_withdrawal,

    e.academic_year = {{ var("current_academic_year") }} as is_current_academic_year,

    case
        when e.region = 'Miami'
        then null
        when e.is_hs_honors_enrolled
        then true
        else false
    end as is_hs_honors_program,

    case
        when e.grade_level = 99
        then null
        when e.days_enrolled_year >= 7
        then 'Previously Enrolled'
        else 'NTK'
    end as next_year_enrollment_history,

    case
        e.gender when 'F' then 'Female' when 'M' then 'Male' when 'X' then 'Non-Binary'
    end as aligned_gender,

    case
        e.enroll_status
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
    end as enroll_status_string,

    if(e.exitcode = 'G1', 'Y', 'N') as exited_hs,

    case
        e.ethnicity when 'T' then 'T' when 'H' then 'H' else e.ethnicity
    end as race_ethnicity,

    /* Labels come from the PowerSchool dropdown definitions; the two Y labels are
    shortened. Codes outside the mapped set decode to null rather than being
    guessed at -- a small number of dirty values exist upstream, and the
    accepted_values tests on the raw codes surface anything new (#4814). */
    case
        e.homeless_code
        when 'N'
        then 'Not Homeless'
        when 'Y1'
        then 'Homeless - With Guardian'
        when 'Y2'
        then 'Homeless - Unaccompanied'
    end as homeless_status,

    case
        e.homeless_primary_nighttime_residence_code
        when 1
        then 'Shelters, transitional housing'
        when 2
        then 'Doubled-up'
        when 3
        then 'Unsheltered'
        when 4
        then 'Hotels or Motels'
    end as homeless_primary_nighttime_residence,

    -- TODO: figure out a better way to track these
    case
        when
            e.academic_year >= 2025
            and e.school_abbreviation = 'Sumner'
            and e.grade_level >= 5
        then 'MS'
        else e.school_level
    end as school_level_alt,

    case
        when e.school_level in ('ES', 'MS')
        then e.advisory_name
        when e.school_level = 'HS'
        then e.advisor_lastfirst
    end as advisory,

    case
        when e.region in ('Camden', 'Newark', 'Paterson')
        then 'NJ'
        when e.region = 'Miami'
        then 'FL'
    end as `state`,

    case
        /* starting SY26, HS uses weighted ADA */
        when
            e.school_level = 'HS'
            and e.academic_year >= 2025
            and ada.ada_weighted_year >= 0.80
        then true
        when e.school_level = 'HS' and e.academic_year <= 2024 and ada.ada_year >= 0.80
        then true
        when ada.ada_year >= 0.80
        then true
    end as ada_above_or_at_80,

    case
        when
            e.academic_year >= 2024  /* 1st year tracking this */
            and e.grade_level = 12
            and e.salesforce_contact_df_has_fafsa = 'Yes'
            and ovg.fafsa_opt_out is not null
        then 'Salesforce/Overgrad has FAFSA opt-out mismatch'
        else 'No issues'
    end as fafsa_status_mismatch_category,

from windowed as e
left join
    school_year_start as cal
    on e.schoolid = cal.schoolid
    and e.academic_year = cal.academic_year
    and e._dbt_source_project = cal._dbt_source_project
left join
    {{ ref("int_people__location_crosswalk") }} as lc
    on e.school_name = lc.location_name
left join
    mia_territory as mt
    on e.student_number = mt.student_school_id
    and e._dbt_source_project = mt._dbt_source_project
    and mt.rn_territory = 1
left join
    {{ ref("int_people__leadership_crosswalk") }} as hos
    on e.schoolid = hos.home_work_location_powerschool_school_id
left join
    {{ ref("int_overgrad__students") }} as ovg
    on e.salesforce_contact_id = ovg.external_student_id
    and e._dbt_source_project = ovg._dbt_source_project
left join
    -- Keyed on student_number, not studentid: studentid is a PowerSchool-
    -- internal id and is null for every Focus-sourced (Miami) row.
    {{ ref("int_powerschool__ada_term_pivot") }} as ada
    on e.student_number = ada.student_number
    and e.academic_year = ada.academic_year
    and e._dbt_source_project = ada._dbt_source_project
left join
    {{ ref("int_powerschool__ada_term_pivot") }} as adapy
    on e.student_number = adapy.student_number
    and e.academic_year = (adapy.academic_year + 1)
    and e._dbt_source_project = adapy._dbt_source_project
left join
    {{ ref("int_students__gpa_cumulative") }} as gc
    on e.student_number = gc.student_number
    and e.schoolid = gc.schoolid
    and e._dbt_source_project = gc._dbt_source_project
left join
    graduation_pathway_m as mc
    on e.students_dcid = mc.studentsdcid
    and e._dbt_source_project = mc._dbt_source_project
left join
    {{ ref("int_students__contacts_pivot") }} as sc
    on e.student_number = sc.student_number
    and e._dbt_source_project = sc._dbt_source_project
left join
    next_year as nxt
    on e.student_number = nxt.student_number
    and e.academic_year = nxt.prior_academic_year
