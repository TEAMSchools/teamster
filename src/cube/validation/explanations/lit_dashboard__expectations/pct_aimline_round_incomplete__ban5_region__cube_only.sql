-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = dashboard: Cube's expectations hold several rows per student and round (bridge_assessment_expectations_enrollment_scoped is 1 row per section enrollment, administration and measure standard, the round row carrying no standard), and Cube's rows list them all; the dashboard sheet keeps 1 row, the Reading Accuracy (ORF-Accu) standard
-- saved 4d3e88489cfb41897d313e32d0316aaa5b16ed3aad4f91a1e40da601b2050296

WITH expected AS (
  SELECT
    CAST(ds.lea_student_identifier AS STRING) AS student,
    a.administration_period,
    COUNT(*) AS n_rows
  FROM `teamster-332318`.`kipptaf_marts`.`bridge_assessment_expectations_enrollment_scoped` AS b
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_assessment_administrations` AS a
    ON a.assessment_administration_key = b.assessment_administration_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_section_enrollments` AS sse
    ON sse.student_section_enrollment_key = b.student_section_enrollment_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_enrollments` AS se
    ON se.student_enrollment_key = sse.student_enrollment_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_students` AS ds
    ON ds.student_key = se.student_key
  WHERE b.is_progress_goal_expected
  GROUP BY student, a.administration_period
)
SELECT
  u.__row,
  CASE
    WHEN e.student IS NULL THEN 'UNEXPLAINED'
    WHEN e.n_rows > 1 AND u.__rn > 1 AND u.__rn <= e.n_rows THEN 'C1'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN expected AS e
  ON e.student = CAST(u.lea_student_identifier AS STRING)
  AND e.administration_period = u.administration_period
