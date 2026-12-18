-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = dashboard: Cube's expectations hold several rows per student and round (bridge_assessment_expectations_enrollment_scoped is 1 row per section enrollment, administration and measure standard, the round row carrying no standard), and Cube's rows list them all; the dashboard sheet keeps 1 row, the Reading Accuracy (ORF-Accu) standard
-- saved c66925afe25f92215a7bfe7c902b59b195920f9615dfe7fa594598b52e7c854b

-- The bridge changed during the build, so this reads the model it is built
-- from (int_assessments__expected_tests_union, rows with a section), keyed to
-- the section enrollment as the bridge's student_section_enrollment_key macro does.
WITH bridge AS (
  SELECT
    TO_HEX(MD5(CONCAT(
      COALESCE(CAST(x.section_enrollment_id AS STRING), '_dbt_utils_surrogate_key_null_'), '-',
      COALESCE(CAST(x.section_enrollment_source_project AS STRING), '_dbt_utils_surrogate_key_null_')
    ))) AS student_section_enrollment_key,
    x.admin_period AS administration_period
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__expected_tests_union` AS x
  WHERE x.section_enrollment_id IS NOT NULL
    AND x.is_aimline_expected
),
expected AS (
  SELECT
    CAST(ds.lea_student_identifier AS STRING) AS student,
    b.administration_period,
    COUNT(*) AS n_rows
  FROM bridge AS b
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_section_enrollments` AS sse
    ON sse.student_section_enrollment_key = b.student_section_enrollment_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_enrollments` AS se
    ON se.student_enrollment_key = sse.student_enrollment_key
  INNER JOIN `teamster-332318`.`kipptaf_marts`.`dim_students` AS ds
    ON ds.student_key = se.student_key
  GROUP BY student, b.administration_period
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
