with
    enrollment_terms as (
        select
            ce._dbt_source_project,
            ce.student_number,
            ce.studentid,
            ce.academic_year,
            ce.schoolid,
            ce.course_number,
            ce.section_number,
            ce.sectionid,
            ce.section_or_period,
            ce.course_name,
            ce.credit_type,
            ce.grade_level,
            ce.is_self_contained,
            ce.semester,
        from {{ ref("int_extracts__course_enrollments_by_term") }} as ce
        inner join
            {{ ref("int_ignite__student_years") }} as sy
            on ce.student_number = sy.student_number
            and ce.academic_year = sy.academic_year
        where
            ce.state = 'NJ'
            and ce.grade_level between 9 and 12
            and ce.credit_type in ('ENG', 'MATH', 'SCI', 'SOC')
    ),

    /* A section spanning both semesters is a year-long course, for which
     Mathematica's fall/spring semester field does not apply and is left null.
     Keyed on sectionid: PowerSchool can reuse a section_number for a
     different section in the other semester. */
    section_span as (
        select
            student_number,
            academic_year,
            sectionid,
            count(distinct semester) as semester_count,
            min(semester) as first_semester,
        from enrollment_terms
        group by student_number, academic_year, sectionid
    ),

    /* grain projection: the upstream is student-course-term grain and every
     column here is functionally determined by (student_number, academic_year,
     sectionid). Not a mask for upstream duplicates. */
    enrollments as (
        select distinct
            _dbt_source_project,
            student_number,
            studentid,
            academic_year,
            schoolid,
            course_number,
            section_number,
            sectionid,
            section_or_period,
            course_name,
            credit_type,
            grade_level,
            is_self_contained,
        from enrollment_terms
    ),

    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    year_grades as (
        select
            sg._dbt_source_project,
            sg.studentid,
            sg.sectionid,
            sg.academic_year,
            sg.grade,
            sg.percent,
        from {{ ref("stg_powerschool__storedgrades") }} as sg
        inner join
            enrollments as e
            on sg.studentid = e.studentid
            and sg.sectionid = e.sectionid
            and sg.academic_year = e.academic_year
            and sg._dbt_source_project = e._dbt_source_project
        where sg.storecode = 'Y1' and not sg.is_transfer_grade
    ),

    -- unique among NCES rows, tested on stg_google_sheets__people__locations
    nces_schools as (
        select powerschool_school_id, nces_school_id,
        from {{ ref("stg_google_sheets__people__locations") }}
        where nces_school_id is not null
    ),

    /* TODO: one student-section-year carries seven non-transfer Y1 grade rows
     upstream. Deduplicate so the outbound file holds one row per student per
     course; the highest percent wins. */
    course_grades as (
        {{
            dbt_utils.deduplicate(
                relation="year_grades",
                partition_by="_dbt_source_project, studentid, sectionid, academic_year",
                order_by="percent desc",
            )
        }}
    ),

    assembled as (
        select
            e.academic_year,
            e.course_number,
            e.section_number,
            e.section_or_period,
            e.course_name,
            e.credit_type,
            e.grade_level,
            e.is_self_contained,
            e.sectionid,

            x.stu_id,

            n.nces_school_id,

            s.semester_count,
            s.first_semester,

            g.grade,

            t.cls_treatment_cp,
            t.cls_treatment_rdc,
            t.cls_treatment_rr,

            st.treatment_cp,
            st.treatment_rdc,
            st.treatment_rr,
        from enrollments as e
        inner join
            {{ ref("int_ignite__student_id_crosswalk") }} as x
            on e.student_number = x.student_number
        left join nces_schools as n on e.schoolid = n.powerschool_school_id
        left join
            section_span as s
            on e.student_number = s.student_number
            and e.academic_year = s.academic_year
            and e.sectionid = s.sectionid
        left join
            course_grades as g
            on e.studentid = g.studentid
            and e.sectionid = g.sectionid
            and e.academic_year = g.academic_year
            and e._dbt_source_project = g._dbt_source_project
        left join
            {{ ref("int_ignite__treatment_assignment") }} as t
            on e.student_number = t.student_number
            and e.academic_year = t.academic_year
            and e.course_number = t.course_number
            and e.section_number = t.section_number
        left join
            {{ ref("int_ignite__student_treatment") }} as st
            on e.student_number = st.student_number
            and e.academic_year = st.academic_year
    ),

    graded as (
        select
            academic_year,
            course_number,
            section_number,
            course_name,
            grade_level,
            stu_id,
            nces_school_id,
            semester_count,
            first_semester,
            cls_treatment_cp,
            cls_treatment_rdc,
            cls_treatment_rr,
            treatment_cp,
            treatment_rdc,
            treatment_rr,

            cast(sectionid as string) as classid,
            cast(section_or_period as string) as course_period,

            left(grade, 1) as course_grade,

            if(is_self_contained, 1, 0) as course_selfcont,

            case
                credit_type
                when 'ENG'
                then 'English'
                when 'MATH'
                then 'Mathematics'
                when 'SCI'
                then 'Science'
                when 'SOC'
                then 'History'
            end as subject,

            case
                when semester_count > 1
                then null
                when first_semester = 'S1'
                then 1
                when first_semester = 'S2'
                then 2
            end as semester,
        from assembled
    )

select
    stu_id,
    course_number,
    section_number,
    course_period,
    subject,
    grade_level,
    semester,
    course_name,
    course_selfcont,
    course_grade,
    classid,

    nces_school_id as school_id,

    academic_year + 1 as school_year,

    coalesce(treatment_cp, 0) as treatment_cp,
    coalesce(treatment_rdc, 0) as treatment_rdc,
    coalesce(treatment_rr, 0) as treatment_rr,
    coalesce(cls_treatment_cp, 0) as cls_treatment_cp,
    coalesce(cls_treatment_rdc, 0) as cls_treatment_rdc,
    coalesce(cls_treatment_rr, 0) as cls_treatment_rr,

    case
        when course_grade is null
        then null
        when course_grade in ('A', 'B', 'C', 'D')
        then 1
        else 0
    end as passed,
    case
        when course_grade is null
        then null
        when course_grade in ('A', 'B', 'C')
        then 1
        else 0
    end as passed_c,
from graded
