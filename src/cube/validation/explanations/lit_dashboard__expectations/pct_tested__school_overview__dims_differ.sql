-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = cube: the student changed schools this year; Cube files the expectation under the school of the enrollment its ELA section belongs to, and the dashboard under the school of the student's other enrollment
-- saved ea1f51ab0166c9d73faea758bebd7336cece034973e17394cfa9a32179ff4774

WITH cube_stint AS (
  SELECT
    CAST(et.student_number AS STRING) AS student,
    et.expected_test AS admin_window,
    ARRAY_AGG(DISTINCT l.abbreviation IGNORE NULLS) AS cube_schools,
    ARRAY_AGG(DISTINCT se.student_enrollment_key IGNORE NULLS) AS cube_stints,
    ANY_VALUE(se.student_key) AS student_key
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__benchmark_expected_tests` AS et
  INNER JOIN `teamster-332318`.`kipptaf_assessments`.`int_assessments__resolved_section_enrollments` AS sr
    ON et.student_number = sr.student_number
    AND et.academic_year = sr.academic_year
    AND et.expected_test = sr.administration_period
    AND et._dbt_source_project = sr._dbt_source_project
    AND sr.source_type = 'dibels'
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_section_enrollments` AS sse
    ON sse.student_section_enrollment_key = sr.student_section_enrollment_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_enrollments` AS se
    ON se.student_enrollment_key = sse.student_enrollment_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_locations` AS l
    ON l.location_key = se.location_key
  WHERE et.academic_year = 2026
  GROUP BY student, admin_window
),
other_stints AS (
  SELECT
    se.student_key,
    l.abbreviation,
    ARRAY_AGG(se.student_enrollment_key) AS stints
  FROM `teamster-332318`.`kipptaf_marts`.`dim_student_enrollments` AS se
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_locations` AS l
    ON l.location_key = se.location_key
  WHERE se.academic_year = 2026
  GROUP BY se.student_key, l.abbreviation
)
SELECT
  u.__row,
  CASE
    WHEN cs.student IS NULL THEN 'UNEXPLAINED'
    WHEN u.abbreviation IN UNNEST(cs.cube_schools)
      AND EXISTS (SELECT 1 FROM UNNEST(os.stints) AS k WHERE k NOT IN UNNEST(cs.cube_stints)) THEN 'C1'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN cube_stint AS cs
  ON cs.student = CAST(u.lea_student_identifier AS STRING)
  AND cs.admin_window = u.administration_period
LEFT JOIN other_stints AS os
  ON os.student_key = cs.student_key
  AND os.abbreviation = COALESCE(u.__d_abbreviation, u.abbreviation)
