with
    enrollments as (
        select
            academic_year,
            student_number,
            _dbt_source_project,
            entrydate,
            exitdate,
            region,
            schoolid,
            school,
            grade_level,
        from {{ ref("int_extracts__student_enrollments_subjects") }}
        where
            iready_subject = 'Reading'
            and is_self_contained is not true
            and not is_out_of_district
            and enroll_status in (0, 2, 3)
    ),

    -- every stint overlapping an expected window, with the date that decides
    -- which stint owns the row: the test date, else the window's last day
    stint_candidates as (
        select
            s.academic_year,
            s.student_number,
            s.entrydate,
            s.exitdate,

            a.admin_season,
            a.round_number,
            a.expected_measure_standard,

            coalesce(b.client_date, a.end_date) as anchor_date,
        from enrollments as s
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as a
            on s.academic_year = a.academic_year
            and s.region = a.region
            and s.grade_level = a.grade
            and (
                a.start_date between s.entrydate and s.exitdate
                or a.end_date between s.entrydate and s.exitdate
            )
            and a.assessment_type = 'Benchmark'
            and a.assessment_include is null
        left join
            {{ ref("int_amplify__all_assessments") }} as b
            on a.academic_year = b.academic_year
            and a.admin_season = b.period
            and a.expected_measure_standard = b.measure_standard
            and s.student_number = b.student_number
            and b.model_type = 'BM'
    ),

    -- inclusive on exitdate: Focus stores the last enrolled day, PowerSchool
    -- the first day out; on a shared boundary day the later stint wins below
    stint_anchors as (
        select
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,
            entrydate,

            if(
                entrydate <= anchor_date and exitdate >= anchor_date, entrydate, null
            ) as anchor_entrydate,
        from stint_candidates
    ),

    -- the latest stint holding the anchor date; when none does (left before the
    -- window closed, or tested outside their dates), the latest overlapping one
    picked_stints as (
        select
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,

            coalesce(max(anchor_entrydate), max(entrydate)) as entrydate,
        from stint_anchors
        group by
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard
    ),

    -- ranked before the section and roster joins, so a fan-out from either one
    -- reaches the grain test
    sittings as (
        select
            s.academic_year,
            s.student_number,
            s._dbt_source_project,
            s.entrydate,
            s.region,
            s.schoolid,
            s.school,
            s.grade_level,

            a.grade as expected_grade_level_int,
            a.admin_season as expected_test,
            a.round_number as expected_round_number,
            a.expected_measure_standard,
            a.expected_measure_name_code,
            a.expected_measure_name,
            a.grade_level_text as expected_grade_level,
            a.month_round as expected_month_round,
            a.start_date as expected_start_date,
            a.end_date as expected_end_date,

            b.assessment_grade,
            b.client_date,
            b.start_date as assessment_start_date,
            b.end_date as assessment_end_date,
            b.measure_name,
            b.measure_name_code,
            b.measure_standard,
            b.measure_standard_score,
            b.measure_standard_level,
            b.measure_standard_level_int,
            b.measure_percentile,
            b.measure_semester_growth,
            b.measure_year_growth,
            b.boy_composite,
            b.moy_composite,
            b.eoy_composite,
            b.aggregated_measure_standard_level,
            b.foundation_measure_standard_level,

            if(
                b.measure_standard is null, 'Not Tested', 'Tested'
            ) as measure_test_status,

            if(
                a.round_number = max(
                    if(
                        a.start_date <= current_date('{{ var("local_timezone") }}'),
                        a.round_number,
                        null
                    )
                ) over (partition by s.academic_year, s.region, a.grade)
                and a.end_date >= current_date('{{ var("local_timezone") }}'),
                'Current',
                a.admin_season
            ) as expected_round_selection,

            -- a student can sit one measure at two grades in one administration;
            -- the sitting at the enrolled grade wins
            row_number() over (
                partition by
                    s.academic_year,
                    s.student_number,
                    a.admin_season,
                    a.round_number,
                    a.expected_measure_standard
                order by
                    if(b.assessment_grade_int = s.grade_level, 1, 0) desc,
                    b.client_date desc
            ) as rn_sitting,
        from enrollments as s
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as a
            on s.academic_year = a.academic_year
            and s.region = a.region
            and s.grade_level = a.grade
            and (
                a.start_date between s.entrydate and s.exitdate
                or a.end_date between s.entrydate and s.exitdate
            )
            and a.assessment_type = 'Benchmark'
            and a.assessment_include is null
        inner join
            picked_stints as p
            on s.academic_year = p.academic_year
            and s.student_number = p.student_number
            and s.entrydate = p.entrydate
            and a.admin_season = p.admin_season
            and a.round_number = p.round_number
            and a.expected_measure_standard = p.expected_measure_standard
        left join
            {{ ref("int_amplify__all_assessments") }} as b
            on a.academic_year = b.academic_year
            and a.admin_season = b.period
            and a.expected_measure_standard = b.measure_standard
            and s.student_number = b.student_number
            and b.model_type = 'BM'
    )

select
    t.academic_year,
    t.student_number,
    t._dbt_source_project,
    t.entrydate,
    t.region,
    t.schoolid,
    t.school,
    t.grade_level,
    t.expected_test,
    t.expected_round_number,
    t.expected_measure_standard,
    t.expected_measure_name_code,
    t.expected_measure_name,
    t.expected_grade_level,
    t.expected_month_round,
    t.expected_start_date,
    t.expected_end_date,
    t.expected_round_selection,
    t.assessment_grade,
    t.client_date,
    t.assessment_start_date,
    t.assessment_end_date,
    t.measure_name,
    t.measure_name_code,
    t.measure_standard,
    t.measure_standard_score,
    t.measure_standard_level,
    t.measure_standard_level_int,
    t.measure_percentile,
    t.measure_semester_growth,
    t.measure_year_growth,
    t.boy_composite,
    t.moy_composite,
    t.eoy_composite,
    t.aggregated_measure_standard_level,
    t.foundation_measure_standard_level,
    t.measure_test_status,

    c.cc_dcid as ela_section_cc_dcid,

    r.expected_row_count,
    r.actual_row_count,
    r.completed_test_round,
    r.completed_test_round_int,
    r.participation_group,
    r.round_test_status,

    'dibels' as score_source,

    c.students_student_number is not null as is_scheduled,
from sittings as t
left join
    {{ ref("int_students__course_enrollments") }} as c
    on t.academic_year = c.cc_academic_year
    and t.schoolid = c.cc_schoolid
    and t.student_number = c.students_student_number
    and t._dbt_source_project = c._dbt_source_project
    and c.core_subject = 'ELA'
    and c.rn_core_subject_year = 1
    and c.cc_section_number not like '%SC%'
left join
    {{ ref("int_students__dibels_participation_roster") }} as r
    on t.academic_year = r.academic_year
    and t.expected_grade_level_int = r.grade_level
    and t.expected_test = r.admin_season
    and t.expected_round_number = r.round_number
    and t.student_number = r.student_number
where t.rn_sitting = 1
