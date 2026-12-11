with
    -- Keyed on student_number, not studentid: studentid is a PowerSchool-
    -- internal id and is null for every Focus-sourced (Miami) row, so
    -- grouping on it would collapse every Miami student into one row per
    -- (yearid, _dbt_source_project). student_number is populated on both
    -- branches.
    att_mem as (
        select
            _dbt_source_project,
            student_number,
            yearid,

            sum(attendancevalue) as n_attendance,
            sum(membershipvalue) as n_membership,
        from {{ ref("int_students__attendance_daily") }}
        where membershipvalue = 1
        group by student_number, yearid, _dbt_source_project
    ),

    target_union as (
        select
            academic_year,
            schoolid,
            false as is_self_contained,
            grade_level,
            target_enrollment,
            financial_model_enrollment as target_enrollment_finance,
            grade_band_ratio,
            at_risk_only_ratio,
            at_risk_and_lep_ratio,
            lep_only_ratio,
            sped_ratio,
            _dbt_source_project,
        from {{ ref("int_finance__enrollment_targets") }}

        union all

        /* Newark/Miami SC & OOD students */
        select
            academic_year,
            reporting_schoolid,
            is_self_contained,
            grade_level,

            1 as target_enrollment,
            1 as target_enrollment_finance,

            /* union all is positional — keep these five in the same order as
               the targets branch above, or the values cross under each other's
               aliases with no error */
            null as grade_band_ratio,
            null as at_risk_only_ratio,
            null as at_risk_and_lep_ratio,
            null as lep_only_ratio,
            null as sped_ratio,

            _dbt_source_project,
        from {{ ref("int_extracts__student_enrollments") }}
        where
            (is_self_contained or is_out_of_district)
            and rn_year = 1
            and _dbt_source_project in ('kippnewark', 'kippmiami')
    ),

    targets as (
        select
            _dbt_source_project,
            academic_year,
            schoolid,
            is_self_contained,
            grade_level,

            sum(target_enrollment) as target_enrollment,
            sum(target_enrollment_finance) as target_enrollment_finance,
            max(grade_band_ratio) as grade_band_ratio,
            max(at_risk_and_lep_ratio) as at_risk_and_lep_ratio,
            max(at_risk_only_ratio) as at_risk_only_ratio,
            max(lep_only_ratio) as lep_only_ratio,
            max(sped_ratio) as sped_ratio,
        from target_union
        group by
            academic_year, schoolid, grade_level, is_self_contained, _dbt_source_project
    ),

    -- keyed on the year BEFORE its own, so the join below matches
    -- academic_year + 1 and nothing else
    next_year as (
        select
            student_number,
            schoolid,
            last_enrolled_date,
            exitcode,
            exit_code_kf,
            exit_code_ts,
            exitcomment,
            is_enrolled_oct01,
            is_enrolled_oct15,

            academic_year - 1 as prior_academic_year,
        from {{ ref("int_extracts__student_enrollments") }}
        where rn_year = 1
    )

select
    se.student_number,
    se.student_name as lastfirst,
    se.academic_year,
    se.region,
    se.school_level,
    se.schoolid,
    se.reporting_schoolid,
    se.school_name,
    se.school as school_abbreviation,
    se.grade_level,
    se.enroll_status,
    se.entrydate,
    -- the workbook field keeps its old name; the value is the last enrolled day
    se.last_enrolled_date as exitdate,
    se.exitcode,
    se.exitcomment,
    se.spedlep as iep_status,
    se.special_education_code as specialed_classification,
    se.lep_status,
    se.is_504 as c_504_status,
    se.is_self_contained as is_pathways,
    se.lunch_status as lunchstatus,
    se.lunch_application_status as lunch_app_status,
    se.ethnicity,
    se.gender,
    se.is_enrolled_y1,
    se.is_enrolled_oct01,
    se.is_enrolled_oct15,
    se.is_enrolled_mar15,
    se.is_enrolled_recent,
    se.track,
    se.exit_code_kf,
    se.exit_code_ts,
    se.districtcoderesident,
    se.referral_date,
    se.parental_consent_eval_date,
    se.eligibility_determ_date,
    se.initial_iep_meeting_date,
    se.parent_consent_intial_iep_date,
    se.annual_iep_review_meeting_date,
    se.reevaluation_date,
    se.parent_consent_obtain_code,
    se.initial_process_delay_reason,
    se.special_education_placement,
    se.time_in_regular_program,
    se.early_intervention_yn,
    se.determined_ineligible_yn,
    se.counseling_services_yn,
    se.occupational_therapy_serv_yn,
    se.physical_therapy_services_yn,
    se.speech_lang_theapy_services_yn,
    se.other_related_services_yn,
    se.is_retained_year,
    se.is_retained_ever,

    cal.days_remaining,
    cal.days_total,

    t.target_enrollment,
    t.target_enrollment_finance,
    t.grade_band_ratio,
    t.at_risk_and_lep_ratio,
    t.at_risk_only_ratio,
    t.lep_only_ratio,
    t.sped_ratio,

    nxt.schoolid as next_schoolid,
    nxt.last_enrolled_date as next_exitdate,
    nxt.exitcode as next_exitcode,
    nxt.exit_code_kf as next_exit_code_kf,
    nxt.exit_code_ts as next_exit_code_ts,
    nxt.exitcomment as next_exitcomment,

    null as is_enrolled_oct15_week,
    null as is_enrolled_jan15_week,

    coalesce(att_mem.n_attendance, 0) as n_attendance,
    coalesce(att_mem.n_membership, 0) as n_membership,
    coalesce(nxt.is_enrolled_oct01, false) as is_enrolled_oct01_next,
    coalesce(nxt.is_enrolled_oct15, false) as is_enrolled_oct15_next,
from {{ ref("int_extracts__student_enrollments") }} as se
left join
    {{ ref("int_students__calendar_rollup") }} as cal
    on se.schoolid = cal.schoolid
    and se.yearid = cal.yearid
    and se.track is not distinct from cal.track
    and se._dbt_source_project = cal._dbt_source_project
left join
    att_mem
    on se.student_number = att_mem.student_number
    and se.yearid = att_mem.yearid
    and se._dbt_source_project = att_mem._dbt_source_project
left join
    targets as t
    on se.academic_year = t.academic_year
    and se.reporting_schoolid = t.schoolid
    and se.grade_level = t.grade_level
    and se.is_self_contained = t.is_self_contained
    and se._dbt_source_project = t._dbt_source_project
left join
    next_year as nxt
    on se.student_number = nxt.student_number
    and se.academic_year = nxt.prior_academic_year
where se.rn_year = 1 and se.enroll_status in (0, 2, 3)
