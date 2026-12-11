with
    administrations as (
        select
            _dbt_source_project,
            academic_year,
            assessment_type,
            module_code,
            administration_period,
            illuminate_subject_area,
            score_source,

            min(test_date) as window_start_date,
            max(test_date) as window_end_date,
        from {{ ref("int_assessments__state_scores") }}
        where test_date is not null
        group by
            _dbt_source_project,
            academic_year,
            assessment_type,
            module_code,
            administration_period,
            illuminate_subject_area,
            score_source
    ),

    -- same district only: a sitting in another region is not seen
    test_history as (
        select
            student_number,
            _dbt_source_project,

            min(
                if(module_code = 'ELAGP' and is_proficient, academic_year, null)
            ) as elagp_first_pass_year,
            min(
                if(module_code = 'MATGP' and is_proficient, academic_year, null)
            ) as matgp_first_pass_year,
            min(
                if(module_code = 'ALG01' and is_proficient, academic_year, null)
            ) as alg01_first_pass_year,
            min(
                if(module_code = 'GEO01' and is_proficient, academic_year, null)
            ) as geo01_first_pass_year,
            min(
                if(module_code = 'ALG02' and is_proficient, academic_year, null)
            ) as alg02_first_pass_year,
            min(
                if(
                    module_code = 'ALG01' and grade_level_when_assessed <= 8,
                    academic_year,
                    null
                )
            ) as alg01_first_ms_year,
            min(
                if(
                    module_code = 'GEO01' and grade_level_when_assessed <= 8,
                    academic_year,
                    null
                )
            ) as geo01_first_ms_year,
            min(
                if(
                    module_code = 'ALG02' and grade_level_when_assessed <= 8,
                    academic_year,
                    null
                )
            ) as alg02_first_ms_year,
            min(
                if(
                    module_code in ('ALG01', 'GEO01', 'ALG02')
                    and grade_level_when_assessed >= 9,
                    academic_year,
                    null
                )
            ) as hs_math_first_year,
        from {{ ref("int_assessments__state_scores") }}
        where student_number is not null
        group by student_number, _dbt_source_project
    ),

    -- the student's first enrolled day in the window, from any stint that
    -- overlaps it
    enrolled_windows as (
        select
            e.student_number,
            e._dbt_source_project,
            e.academic_year,

            a.assessment_type,
            a.module_code,
            a.administration_period,
            a.illuminate_subject_area,
            a.score_source,
            a.window_start_date,

            min(greatest(a.window_start_date, e.entrydate)) as anchor_date,
        from {{ ref("int_students__student_enrollments") }} as e
        inner join
            administrations as a
            on e._dbt_source_project = a._dbt_source_project
            and e.academic_year = a.academic_year
            and e.entrydate <= a.window_end_date
            and e.last_enrolled_date >= a.window_start_date
        group by
            e.student_number,
            e._dbt_source_project,
            e.academic_year,
            a.assessment_type,
            a.module_code,
            a.administration_period,
            a.illuminate_subject_area,
            a.score_source,
            a.window_start_date
    ),

    candidates as (
        select
            w.student_number,
            w._dbt_source_project,
            w.academic_year,
            w.assessment_type,
            w.module_code,
            w.administration_period,
            w.score_source,
            w.window_start_date,
            w.anchor_date,

            e.region,
            e.grade_level,

            h.elagp_first_pass_year,
            h.matgp_first_pass_year,
            h.alg01_first_pass_year,
            h.geo01_first_pass_year,
            h.alg02_first_pass_year,
            h.alg01_first_ms_year,
            h.geo01_first_ms_year,
            h.alg02_first_ms_year,
            h.hs_math_first_year,

            w.illuminate_subject_area as illuminate_subject,

            safe_cast(right(w.module_code, 2) as int64) as code_grade_level,

            -- the tests whose rule reads a course
            w.module_code in (
                'ALG01', 'ALG02', 'GEO01', 'MAT07', 'MAT08', 'SOC08'
            ) as is_course_rule_test,
        from enrolled_windows as w
        -- stints never overlap, so 1 stint holds the anchor date
        inner join
            {{ ref("int_students__student_enrollments") }} as e
            on w.student_number = e.student_number
            and w._dbt_source_project = e._dbt_source_project
            and w.academic_year = e.academic_year
            and w.anchor_date between e.entrydate and e.last_enrolled_date
        left join
            test_history as h
            on w.student_number = h.student_number
            and w._dbt_source_project = h._dbt_source_project
    ),

    course_flags as (
        select
            c.student_number,
            c._dbt_source_project,
            c.academic_year,
            c.assessment_type,
            c.module_code,
            c.administration_period,

            -- ALG01 courses
            logical_or(
                ce.illuminate_subject_area in ('Algebra I', 'Algebra I MS')
            ) as is_in_algebra_i,
            -- ALG02 courses
            logical_or(
                ce.illuminate_subject_area in ('Algebra II', 'Algebra II Honors')
            ) as is_in_algebra_ii,
            -- GEO01 courses
            logical_or(
                ce.illuminate_subject_area in ('Geometry', 'Geometry Honors')
            ) as is_in_geometry,
            -- SOC08 courses: Miami files civics under Social Studies
            logical_or(
                ce.illuminate_subject_area = 'Social Studies'
            ) as is_in_social_studies,
        from candidates as c
        inner join
            {{ ref("int_students__course_enrollments") }} as ce
            on c.student_number = ce.students_student_number
            and c._dbt_source_project = ce._dbt_source_project
            and c.academic_year = ce.cc_academic_year
            and c.anchor_date between ce.cc_dateenrolled and ce.last_enrolled_date
        where c.is_course_rule_test
        group by
            c.student_number,
            c._dbt_source_project,
            c.academic_year,
            c.assessment_type,
            c.module_code,
            c.administration_period
    ),

    -- end-of-course math: a passed test is not retaken, and a high school
    -- student need not retake a test first sat in middle school
    math_status as (
        select
            c.*,

            coalesce(f.is_in_algebra_i, false) as is_in_algebra_i,
            coalesce(f.is_in_geometry, false) as is_in_geometry,
            coalesce(f.is_in_algebra_ii, false) as is_in_algebra_ii,
            coalesce(f.is_in_social_studies, false) as is_in_social_studies,

            coalesce(
                c.alg01_first_pass_year < c.academic_year, false
            ) as has_passed_alg01,
            coalesce(
                c.geo01_first_pass_year < c.academic_year, false
            ) as has_passed_geo01,
            coalesce(
                c.alg02_first_pass_year < c.academic_year, false
            ) as has_passed_alg02,
            coalesce(c.alg01_first_ms_year < c.academic_year, false) as has_ms_alg01,
            coalesce(c.geo01_first_ms_year < c.academic_year, false) as has_ms_geo01,
            coalesce(c.alg02_first_ms_year < c.academic_year, false) as has_ms_alg02,
            coalesce(
                c.hs_math_first_year < c.academic_year, false
            ) as has_hs_math_sitting,
            coalesce(
                c.elagp_first_pass_year < c.academic_year, false
            ) as has_passed_elagp,
            coalesce(
                c.matgp_first_pass_year < c.academic_year, false
            ) as has_passed_matgp,

            c.grade_level >= 9 as is_high_school,
        from candidates as c
        left join
            course_flags as f
            on c.student_number = f.student_number
            and c._dbt_source_project = f._dbt_source_project
            and c.academic_year = f.academic_year
            and c.assessment_type = f.assessment_type
            and c.module_code = f.module_code
            and c.administration_period = f.administration_period
    ),

    -- a student owes 1 end-of-course math test a window: Algebra I first, then
    -- Geometry, then Algebra II. In high school, Geometry and Algebra II are
    -- owed only until the first high school math test.
    math_eligibility as (
        select
            *,

            is_in_algebra_i
            and not has_passed_alg01
            and not (is_high_school and has_ms_alg01) as is_alg01_eligible,

            is_in_geometry
            and not has_passed_geo01
            and not (is_high_school and has_ms_geo01)
            and not (is_high_school and has_hs_math_sitting) as is_geo01_eligible,

            is_in_algebra_ii
            and not has_passed_alg02
            and not (is_high_school and has_ms_alg02)
            and not (is_high_school and has_hs_math_sitting) as is_alg02_eligible,

            is_in_algebra_i or is_in_geometry or is_in_algebra_ii as is_in_hs_math,
        from math_status
    ),

    owed as (
        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            assessment_type,
            module_code,
            administration_period,
            illuminate_subject,
            score_source,
            window_start_date,
            anchor_date,
            grade_level,

            case
                -- grade-coded tests: owed by the grade in the code's last 2
                -- digits (ELA10 and ELA11 exist only in past PARCC years)
                when
                    module_code in (
                        'ELA03',
                        'ELA04',
                        'ELA05',
                        'ELA06',
                        'ELA07',
                        'ELA08',
                        'ELA09',
                        'ELA10',
                        'ELA11',
                        'MAT03',
                        'MAT04',
                        'MAT05',
                        'MAT06',
                        'SCI05',
                        'SCI08',
                        'SCI11'
                    )
                then grade_level = code_grade_level
                -- MAT07 and MAT08: the grade, unless in a high school math
                -- course, which owes its end-of-course test instead
                when module_code in ('MAT07', 'MAT08')
                then grade_level = code_grade_level and not is_in_hs_math
                when module_code = 'ALG01'
                then is_alg01_eligible
                when module_code = 'GEO01'
                then is_geo01_eligible and not is_alg01_eligible
                when module_code = 'ALG02'
                then
                    is_alg02_eligible
                    and not is_alg01_eligible
                    and not is_geo01_eligible
                -- SOC08 (FL civics EOC): grade 7 in a Social Studies course
                when module_code = 'SOC08'
                then grade_level = 7 and is_in_social_studies
                -- NJGPA Spring: the grade 11 sitting
                when
                    module_code in ('ELAGP', 'MATGP')
                    and administration_period = 'Spring'
                then grade_level = 11
                -- NJGPA Fall: grade 12 students with no passing score in that subject
                when module_code = 'ELAGP' and administration_period = 'Fall'
                then grade_level = 12 and not has_passed_elagp
                when module_code = 'MATGP' and administration_period = 'Fall'
                then grade_level = 12 and not has_passed_matgp
                else false
            end as is_owed,
        from math_eligibility
    )

select
    student_number,
    _dbt_source_project,
    region,
    academic_year,
    assessment_type,
    module_code,
    administration_period,
    illuminate_subject,
    score_source,
    window_start_date,
    anchor_date,
    grade_level,
from owed
where is_owed
