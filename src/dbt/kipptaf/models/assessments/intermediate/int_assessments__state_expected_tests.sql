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

    njgpa_first_passes as (
        select
            student_number,
            _dbt_source_project,
            module_code,

            min(test_date) as first_proficient_date,
        from {{ ref("int_assessments__state_scores") }}
        -- NJGPA ELA and math
        where module_code in ('ELAGP', 'MATGP') and is_proficient
        group by student_number, _dbt_source_project, module_code
    ),

    candidates as (
        select
            e.student_number,
            e._dbt_source_project,
            e.region,
            e.academic_year,
            e.grade_level,

            a.assessment_type,
            a.module_code,
            a.administration_period,
            a.illuminate_subject_area as illuminate_subject,
            a.score_source,
            a.window_start_date,

            safe_cast(right(a.module_code, 2) as int64) as code_grade_level,

            coalesce(
                p.first_proficient_date < a.window_start_date, false
            ) as has_prior_njgpa_pass,

            -- the tests whose rule reads a course
            a.module_code
            in ('ALG01', 'ALG02', 'GEO01', 'MAT08', 'SOC08') as is_course_rule_test,
        from {{ ref("int_students__student_enrollments") }} as e
        inner join
            administrations as a
            on e._dbt_source_project = a._dbt_source_project
            and e.academic_year = a.academic_year
            and a.window_start_date between e.entrydate and e.last_enrolled_date
        -- same district only: a pass earned in another region is not seen
        left join
            njgpa_first_passes as p
            on e.student_number = p.student_number
            and e._dbt_source_project = p._dbt_source_project
            and a.module_code = p.module_code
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
            and c.window_start_date between ce.cc_dateenrolled and ce.last_enrolled_date
            and not ce.is_dropped_section
        where c.is_course_rule_test
        group by
            c.student_number,
            c._dbt_source_project,
            c.academic_year,
            c.assessment_type,
            c.module_code,
            c.administration_period
    ),

    owed as (
        select
            c.student_number,
            c._dbt_source_project,
            c.region,
            c.academic_year,
            c.assessment_type,
            c.module_code,
            c.administration_period,
            c.illuminate_subject,
            c.score_source,
            c.window_start_date,
            c.grade_level,

            case
                -- grade-coded tests: owed by the grade in the code's last 2
                -- digits (ELA10 and ELA11 exist only in past PARCC years)
                when
                    c.module_code in (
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
                        'MAT07',
                        'SCI05',
                        'SCI08',
                        'SCI11'
                    )
                then c.grade_level = c.code_grade_level
                -- MAT08: grade 8 students not in Algebra I, who owe ALG01
                when c.module_code = 'MAT08'
                then c.grade_level = 8 and not coalesce(f.is_in_algebra_i, false)
                -- ALG01 (NJ and FL EOC): Algebra I or Algebra I MS students
                when c.module_code = 'ALG01'
                then coalesce(f.is_in_algebra_i, false)
                -- ALG02: Algebra II students
                when c.module_code = 'ALG02'
                then coalesce(f.is_in_algebra_ii, false)
                -- GEO01: Geometry students
                when c.module_code = 'GEO01'
                then coalesce(f.is_in_geometry, false)
                -- SOC08 (FL civics EOC): grade 7 in a Social Studies course
                when c.module_code = 'SOC08'
                then c.grade_level = 7 and coalesce(f.is_in_social_studies, false)
                -- TODO(#6730): NJGPA windows await the state testing owner's
                -- confirmation.
                -- NJGPA Spring: the grade 11 sitting
                when
                    c.module_code in ('ELAGP', 'MATGP')
                    and c.administration_period = 'Spring'
                then c.grade_level = 11
                -- NJGPA Fall: the grade 12 retake, until they pass that subject
                when
                    c.module_code in ('ELAGP', 'MATGP')
                    and c.administration_period = 'Fall'
                then c.grade_level = 12 and not c.has_prior_njgpa_pass
                else false
            end as is_owed,
        from candidates as c
        left join
            course_flags as f
            on c.student_number = f.student_number
            and c._dbt_source_project = f._dbt_source_project
            and c.academic_year = f.academic_year
            and c.assessment_type = f.assessment_type
            and c.module_code = f.module_code
            and c.administration_period = f.administration_period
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
    grade_level,
from owed
where is_owed
