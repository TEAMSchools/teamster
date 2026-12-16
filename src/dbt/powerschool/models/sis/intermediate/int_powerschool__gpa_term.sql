with
    term_ends as (
        -- a few term bins repeat at the district level (school 0)
        select schoolid, termid, storecode, max(date2) as term_end_date,
        from {{ ref("stg_powerschool__termbins") }}
        group by schoolid, termid, storecode
    ),

    grade_detail as (
        /* current year */
        select
            studentid,
            schoolid,
            yearid,
            termbin_end_date as term_end_date,
            storecode,
            term_percent_grade,
            term_grade_points,
            y1_letter_grade,
            y1_percent_grade_adjusted,
            y1_grade_points,
            y1_grade_points_unweighted,
            potential_credit_hours as potential_credit_hours_default,
            termbin_is_current as is_current,

            if(
                term_percent_grade is null, null, potential_credit_hours
            ) as potential_credit_hours_term,

            if(
                y1_percent_grade_adjusted is null, null, potential_credit_hours
            ) as potential_credit_hours_y1,
        from {{ ref("base_powerschool__final_grades") }}
        where exclude_from_gpa = 0 and potential_credit_hours > 0

        union all

        /* previous years */
        select
            y1.studentid,
            y1.schoolid,
            y1.yearid,
            te.term_end_date,

            storecode,

            sg.percent as term_percent_grade,
            sg.gpa_points as term_grade_points,

            y1.grade as y1_letter_grade,
            y1.percent as y1_percent_grade_adjusted,
            y1.gpa_points as y1_grade_points,

            su.grade_points as y1_grade_points_unweighted,

            if(
                sg.potentialcrhrs != 0.0, sg.potentialcrhrs, c.credit_hours
            ) as potential_credit_hours_default,

            if(storecode in ('Q4', 'T3'), true, false) as is_current,

            if(sg.percent is null, null, c.credit_hours) as potential_credit_hours_term,

            if(y1.percent is null, null, c.credit_hours) as potential_credit_hours_y1,
        from {{ ref("stg_powerschool__storedgrades") }} as y1
        cross join unnest(["Q1", "Q2", "Q3", "Q4"]) as storecode
        inner join
            {{ ref("stg_powerschool__courses") }} as c
            on y1.course_number = c.course_number
            and c.credit_hours > 0
        left join
            {{ ref("stg_powerschool__storedgrades") }} as sg
            on y1.studentid = sg.studentid
            and y1.yearid = sg.yearid
            and y1.course_number = sg.course_number
            and storecode = sg.storecode
        left join
            term_ends as te
            on sg.schoolid = te.schoolid
            and sg.termid = te.termid
            and sg.storecode = te.storecode
        left join
            {{ ref("int_powerschool__gradescaleitem_lookup") }} as su
            on y1.percent between su.min_cutoffpercentage and su.max_cutoffpercentage
            and y1.gradescale_name_unweighted = su.gradescale_name
        where
            y1.storecode = 'Y1'
            and y1.excludefromgpa = 0
            and y1.yearid < {{ var("current_academic_year") - 1990 }}
    ),

    grade_schools as (
        -- latest graded term first: the school the student was at most recently
        select
            studentid,
            yearid,
            schoolid,

            row_number() over (
                partition by studentid, yearid
                order by
                    max(term_end_date) desc,
                    sum(potential_credit_hours_default) desc,
                    schoolid desc
            ) as rn_latest,
        from grade_detail
        group by studentid, yearid, schoolid
    ),

    current_school as (
        select studentid, yearid, schoolid,
        from {{ ref("int_powerschool__student_enrollment_union") }}
        -- a graduate placeholder is not a school; fall back to grade_schools
        where rn_year = 1 and schoolid != 999999
    ),

    with_weighted_points as (
        /* numeric sums exactly, so grade_rollup gives the same total in any
           row order and the 2-decimal GPA rounding never flips between runs */
        select
            studentid,
            yearid,
            storecode,
            is_current,
            y1_letter_grade,

            cast(term_percent_grade as numeric) as term_percent_grade,
            cast(y1_percent_grade_adjusted as numeric) as y1_percent_grade_adjusted,
            cast(term_grade_points as numeric) as term_grade_points,
            cast(y1_grade_points as numeric) as y1_grade_points,
            cast(potential_credit_hours_term as numeric) as potential_credit_hours_term,
            cast(potential_credit_hours_y1 as numeric) as potential_credit_hours_y1,
            cast(
                potential_credit_hours_default * term_grade_points as numeric
            ) as weighted_points_term,
            cast(
                potential_credit_hours_default * y1_grade_points as numeric
            ) as weighted_points_y1,
            cast(
                potential_credit_hours_default * y1_grade_points_unweighted as numeric
            ) as weighted_points_y1_unweighted,
        from grade_detail
    ),

    grade_rollup as (
        select
            studentid,
            yearid,
            storecode,

            logical_or(is_current) as is_current,

            case
                when storecode in ('Q1', 'Q2')
                then 'S1'
                when storecode in ('Q3', 'Q4')
                then 'S2'
            end as semester,

            sum(potential_credit_hours_term) as total_credit_hours_term,
            sum(potential_credit_hours_y1) as total_credit_hours_y1,

            sum(term_grade_points) as gpa_points_total_term,
            sum(y1_grade_points) as gpa_points_total_y1,

            avg(term_percent_grade) as grade_avg_term,
            avg(y1_percent_grade_adjusted) as grade_avg_y1,

            sum(weighted_points_term) as weighted_gpa_points_term,
            sum(weighted_points_y1) as weighted_gpa_points_y1,
            sum(weighted_points_y1_unweighted) as weighted_gpa_points_y1_unweighted,

            sum(if(y1_letter_grade like 'F%', 1, 0)) as n_failing_y1,
        from with_weighted_points
        group by studentid, yearid, storecode
    ),

    gpa_calcs as (
        select
            gr.*,

            gr.yearid + 1990 as academic_year,

            coalesce(cs.schoolid, sc.schoolid) as schoolid,

            -- cumulative GPA keys on the school grades are stored under
            if(
                gr.yearid < {{ var("current_academic_year") - 1990 }},
                coalesce(scc.schoolid, sc.schoolid),
                coalesce(cs.schoolid, sc.schoolid)
            ) as cumulative_gpa_schoolid,

            round(
                safe_divide(weighted_gpa_points_term, total_credit_hours_term), 2
            ) as gpa_term,

            round(
                safe_divide(weighted_gpa_points_y1, total_credit_hours_y1), 2
            ) as gpa_y1,

            round(
                safe_divide(weighted_gpa_points_y1_unweighted, total_credit_hours_y1), 2
            ) as gpa_y1_unweighted,
        from grade_rollup as gr
        inner join
            grade_schools as sc
            on gr.studentid = sc.studentid
            and gr.yearid = sc.yearid
            and sc.rn_latest = 1
        left join
            current_school as cs
            on gr.studentid = cs.studentid
            and gr.yearid = cs.yearid
        left join
            grade_schools as scc
            on gr.studentid = scc.studentid
            and gr.yearid = scc.yearid
            and cs.schoolid = scc.schoolid
    ),

    gpa_rounded as (
        select
            gc.studentid,
            gc.schoolid,
            gc.cumulative_gpa_schoolid,
            gc.yearid,
            gc.academic_year,
            gc.storecode as term_name,
            gc.semester,
            gc.is_current,
            gc.gpa_points_total_term,
            gc.gpa_term,
            gc.gpa_points_total_y1,
            gc.gpa_y1,
            gc.gpa_y1_unweighted,
            gc.n_failing_y1,
            gc.total_credit_hours_term,
            gc.total_credit_hours_y1,

            s.dcid as students_dcid,
            s.student_number as students_student_number,

            sch.name as school_name,
            sch.abbreviation as school_abbreviation,
            sch.school_level,

            round(gc.grade_avg_term, 0) as grade_avg_term,
            round(gc.grade_avg_y1, 0) as grade_avg_y1,
            round(gc.weighted_gpa_points_term, 2) as weighted_gpa_points_term,
            round(gc.weighted_gpa_points_y1, 2) as weighted_gpa_points_y1,
            round(
                gc.weighted_gpa_points_y1_unweighted, 2
            ) as weighted_gpa_points_y1_unweighted,

            /* gpa semester */
            sum(gc.gpa_points_total_term) over (
                partition by gc.studentid, gc.yearid, gc.semester
            ) as gpa_points_total_semester,

            round(
                sum(gc.weighted_gpa_points_term) over (
                    partition by gc.studentid, gc.yearid, gc.semester
                ),
                2
            ) as weighted_gpa_points_semester,

            round(
                sum(gc.total_credit_hours_y1) over (
                    partition by gc.studentid, gc.yearid, gc.semester
                ),
                2
            ) as total_credit_hours_semester,

            round(
                avg(gc.grade_avg_term) over (
                    partition by gc.studentid, gc.yearid, gc.semester
                ),
                0
            ) as grade_avg_semester,

            round(
                safe_divide(
                    sum(gc.weighted_gpa_points_term) over (
                        partition by gc.studentid, gc.yearid, gc.semester
                    ),
                    sum(gc.total_credit_hours_term) over (
                        partition by gc.studentid, gc.yearid, gc.semester
                    )
                ),
                2
            ) as gpa_semester,
        from gpa_calcs as gc
        inner join {{ ref("stg_powerschool__students") }} as s on gc.studentid = s.id
        left join
            {{ ref("stg_powerschool__schools") }} as sch
            on gc.schoolid = sch.school_number
    )

-- numeric through the rounding, float out, so consumers see no type change
select
    studentid,
    schoolid,
    cumulative_gpa_schoolid,
    yearid,
    academic_year,
    term_name,
    semester,
    is_current,
    n_failing_y1,
    students_dcid,
    students_student_number,
    school_name,
    school_abbreviation,
    school_level,

    cast(gpa_points_total_term as float64) as gpa_points_total_term,
    cast(gpa_term as float64) as gpa_term,
    cast(gpa_points_total_y1 as float64) as gpa_points_total_y1,
    cast(gpa_y1 as float64) as gpa_y1,
    cast(gpa_y1_unweighted as float64) as gpa_y1_unweighted,
    cast(total_credit_hours_term as float64) as total_credit_hours_term,
    cast(total_credit_hours_y1 as float64) as total_credit_hours_y1,
    cast(grade_avg_term as float64) as grade_avg_term,
    cast(grade_avg_y1 as float64) as grade_avg_y1,
    cast(weighted_gpa_points_term as float64) as weighted_gpa_points_term,
    cast(weighted_gpa_points_y1 as float64) as weighted_gpa_points_y1,
    cast(
        weighted_gpa_points_y1_unweighted as float64
    ) as weighted_gpa_points_y1_unweighted,
    cast(gpa_points_total_semester as float64) as gpa_points_total_semester,
    cast(weighted_gpa_points_semester as float64) as weighted_gpa_points_semester,
    cast(total_credit_hours_semester as float64) as total_credit_hours_semester,
    cast(grade_avg_semester as float64) as grade_avg_semester,
    cast(gpa_semester as float64) as gpa_semester,
from gpa_rounded
