with
    cohorts as (
        select
            _dbt_source_project,
            academic_year,
            schoolid,
            grade_level,
            count(*) as n_students,
        from {{ ref("int_students__enrollment_stints") }}
        where rn_year = 1
        group by _dbt_source_project, academic_year, schoolid, grade_level
    )

select
    s._dbt_source_project,
    s.academic_year,
    s.student_number,
    s.module_code,
    s.test_school_level,
    es.schoolid,
    es.grade_level,
    es.school_level,
    c.n_students,
from {{ ref("int_assessments__state_scores") }} as s
inner join
    {{ ref("int_students__enrollment_stints") }} as es
    on s.student_number = es.student_number
    and s.academic_year = es.academic_year
    and s._dbt_source_project = es._dbt_source_project
    and es.rn_year = 1
    and not es.is_out_of_district
inner join
    cohorts as c
    on es._dbt_source_project = c._dbt_source_project
    and es.academic_year = c.academic_year
    and es.schoolid = c.schoolid
    and es.grade_level = c.grade_level
where
    s.score_source = 'state_nj'
    and s.test_school_level != es.school_level
    -- 10 or more enrolled marks a grade the school served that year
    and c.n_students < 10
