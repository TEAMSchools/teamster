-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = dashboard: the student has no MOY expected-test row (int_assessments__benchmark_expected_tests), so the dashboard lists no MOY composite for them; Cube counts every MOY composite score with a resolved section, whether or not the student was expected
-- saved 10351460631f21748f7b2778d018f73ad7a3feb0afd13bc3cd10423e6ccef3ce

WITH moy_expected AS (
  SELECT CAST(student_number AS STRING) AS student, academic_year, COUNT(*) AS n_rows
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__benchmark_expected_tests`
  WHERE expected_test = 'MOY'
  GROUP BY student, academic_year
)
SELECT
  u.__row,
  CASE
    WHEN me.student IS NULL THEN 'C1'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN moy_expected AS me
  ON me.student = CAST(u.lea_student_identifier AS STRING) AND me.academic_year = u.academic_year
