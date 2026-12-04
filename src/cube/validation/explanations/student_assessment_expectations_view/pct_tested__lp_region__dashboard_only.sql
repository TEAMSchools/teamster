-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = cube: Cube keeps an expectation only when it resolves to a section enrollment (inner join to int_assessments__resolved_section_enrollments); the dashboard keeps every expected student
-- cause C2 = cube: the student's section enrollment attaches to no school enrollment stint (its student_enrollment_key is null or matches no dim_student_enrollments row), so Cube reaches no student or school and its school access filter drops the row
-- saved 063d64d0b5c9a58b35f3d2beb6d95930fce80e6628bf87df7884d81c2068f59d

WITH chain AS (
  SELECT
    CAST(et.student_number AS STRING) AS student,
    et.expected_test AS admin_window,
    LOGICAL_OR(sr.student_number IS NOT NULL) AS has_section,
    LOGICAL_AND(IF(sr.student_number IS NULL, NULL, se.student_enrollment_key IS NULL)) AS no_stint
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__benchmark_expected_tests` AS et
  LEFT JOIN `teamster-332318`.`kipptaf_assessments`.`int_assessments__resolved_section_enrollments` AS sr
    ON et.student_number = sr.student_number
    AND et.academic_year = sr.academic_year
    AND et.expected_test = sr.administration_period
    AND et._dbt_source_project = sr._dbt_source_project
    AND sr.source_type = 'dibels'
  LEFT JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_section_enrollments` AS sse
    ON sse.student_section_enrollment_key = sr.student_section_enrollment_key
  LEFT JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_enrollments` AS se
    ON se.student_enrollment_key = sse.student_enrollment_key
  WHERE et.academic_year = 2026
  GROUP BY student, admin_window
)
SELECT
  u.__row,
  CASE
    WHEN ch.student IS NULL THEN 'UNEXPLAINED'
    WHEN NOT ch.has_section THEN 'C1'
    WHEN ch.no_stint THEN 'C2'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN chain AS ch
  ON ch.student = CAST(u.lea_student_identifier AS STRING)
  AND ch.admin_window = u.administration_period
