with
    suspension as (
        select
            _dbt_source_relation,
            _dbt_source_project,
            student_school_id,
            create_ts_academic_year,

            count(incident_penalty_id) as suspension_count,
            sum(num_days) as suspension_days,
        from {{ ref("int_deanslist__incidents__penalties") }}
        where is_suspension
        group by
            student_school_id,
            create_ts_academic_year,
            _dbt_source_relation,
            _dbt_source_project
    )

select
    co.studentid,
    co.student_number,
    co.student_name,
    co.dob,
    co.academic_year,
    co.region,
    co.school_level,
    co.schoolid,
    co.school_name,
    co.school,
    co.grade_level,
    co.cohort,
    co.advisory,
    co.iep_status,
    co.lep_status,
    co.is_504 as c_504_status,
    co.gender,
    co.ethnicity,
    co.enroll_status,
    co.is_retained_year,
    co.is_retained_ever,
    co.year_in_network,
    co.code_location as `db_name`,
    co.boy_status,
    co.`ada`,
    co.cumulative_y1_gpa,
    co.cumulative_y1_gpa_projected,
    co.earned_credits_cum,
    co.earned_credits_cum_projected,
    co.potential_credits_cum,

    dt.name as term_name,
    dt.code as reporting_term,
    dt.start_date as term_start_date,
    dt.end_date as term_end_date,
    dt.is_current as is_curterm,

    gr.course_number,
    gr.potential_credit_hours as credit_hours,
    gr.term_percent_grade_adjusted as term_grade_percent_adjusted,
    gr.term_letter_grade_adjusted as term_grade_letter_adjusted,
    gr.y1_percent_grade_adjusted as y1_grade_percent_adjusted,
    gr.y1_letter_grade as y1_grade_letter,
    gr.need_60,

    si.courses_credittype as credittype,
    si.courses_course_name as course_name,
    si.teacher_lastfirst as teacher_name,

    gpa.gpa_y1,
    gpa.gpa_y1_unweighted,
    gpa.gpa_term,

    sus.suspension_count,
    sus.suspension_days,

from {{ ref("int_extracts__student_enrollments") }} as co
inner join
    {{ ref("stg_google_sheets__reporting__terms") }} as dt
    on co.academic_year = dt.academic_year
    and co.schoolid = dt.school_id
    and dt.type = 'RT'
    and dt.name not in ('Summer School', 'Y1')
left join
    {{ ref("base_powerschool__final_grades") }} as gr
    on co.studentid = gr.studentid
    and co.yearid = gr.yearid
    and co._dbt_source_project = gr._dbt_source_project
    and dt.name = gr.storecode
    and gr.exclude_from_gpa = 0
left join
    {{ ref("base_powerschool__sections") }} as si
    on gr.sectionid = si.sections_id
    and gr._dbt_source_project = si._dbt_source_project
left join
    {{ ref("int_powerschool__gpa_term") }} as gpa
    on co.studentid = gpa.studentid
    and co.yearid = gpa.yearid
    and co._dbt_source_project = gpa._dbt_source_project
    and dt.name = gpa.term_name
    and gpa.rn_student_year_term = 1
left join
    suspension as sus
    on co.student_number = sus.student_school_id
    and co.academic_year = sus.create_ts_academic_year
    and co._dbt_source_project = sus._dbt_source_project
where
    co.academic_year = {{ var("current_academic_year") }}
    and co.rn_year = 1
    and co.school_level = 'HS'
    and co.is_enrolled_recent
