-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = cube: Cube leaves the growth category blank when the student has no BOY composite level (proficiency_level_change_since_first_period is null), where the dashboard labels the same student Missing Assessment
-- cause C2 = dashboard: the student has no BOY expected-test row (int_assessments__benchmark_expected_tests), so the dashboard has no BOY composite for them and labels them Missing Assessment; Cube's change reads the student's BOY score whether or not they were expected
-- saved e4fd24bb9d8e338669938eaa89e73934001ba86b3b194955259ee6ea9f63e726

WITH dash AS (
  SELECT
    CAST(student_number AS STRING) AS student,
    academic_year,
    LOGICAL_OR(period = 'BOY' AND measure_standard = 'Composite') AS has_boy_row
  FROM `teamster-332318`.`kipptaf_tableau`.`rpt_tableau__dibels_dashboard`
  WHERE model_type = 'BM'
  GROUP BY student, academic_year
),
boy_expected AS (
  SELECT
    CAST(student_number AS STRING) AS student,
    academic_year,
    COUNT(*) AS n_rows
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__benchmark_expected_tests`
  WHERE expected_test = 'BOY'
  GROUP BY student, academic_year
)
SELECT
  u.__row,
  CASE
    WHEN d.student IS NULL THEN 'UNEXPLAINED'
    WHEN COALESCE(u.proficiency_level_growth_since_first_period, '') = ''
      AND u.__d_proficiency_level_growth_since_first_period = 'Missing Assessment' THEN 'C1'
    WHEN u.__d_proficiency_level_growth_since_first_period = 'Missing Assessment'
      AND NOT COALESCE(d.has_boy_row, FALSE)
      AND be.student IS NULL THEN 'C2'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN dash AS d
  ON d.student = CAST(u.lea_student_identifier AS STRING)
  AND d.academic_year = u.academic_year
LEFT JOIN boy_expected AS be
  ON be.student = CAST(u.lea_student_identifier AS STRING)
  AND be.academic_year = u.academic_year
