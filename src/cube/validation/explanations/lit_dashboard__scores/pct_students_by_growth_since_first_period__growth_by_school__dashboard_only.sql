-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = cube: the student's MOY composite score resolves to no DIBELS section enrollment (int_assessments__resolved_section_enrollments), so the enrollment-scoped scores fact drops it; the dashboard keeps every expected student's score
-- saved b0dc867ae7ed5d2e88e6b1710a9a2e3302112c620329157e1bea9f366ba981e5

WITH scores_moy AS (
  SELECT CAST(student_number AS STRING) AS student, COUNT(*) AS n_rows
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__benchmark_scores`
  WHERE score_source = 'dibels' AND academic_year = 2025 AND administration_period = 'MOY' AND response_type = 'overall'
  GROUP BY student
),
section_moy AS (
  SELECT CAST(student_number AS STRING) AS student, COUNT(*) AS n_rows
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__resolved_section_enrollments`
  WHERE source_type = 'dibels' AND academic_year = 2025 AND administration_period = 'MOY'
  GROUP BY student
)
SELECT
  u.__row,
  CASE
    WHEN sm.student IS NOT NULL AND se.student IS NULL THEN 'C1'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN scores_moy AS sm ON sm.student = CAST(u.lea_student_identifier AS STRING)
LEFT JOIN section_moy AS se ON se.student = CAST(u.lea_student_identifier AS STRING)
