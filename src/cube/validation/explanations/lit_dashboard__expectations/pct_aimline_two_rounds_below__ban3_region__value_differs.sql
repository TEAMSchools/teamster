-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C1 = dashboard: a student with no score for the measure standard this round (not yet tested) has a blank two-rounds-below flag on the dashboard (missed_aimline_consecutive comes from a left join to the student's scores), while Cube reads false (is_two_rounds_below_progress_goal counts no score rows below the goal line)
-- saved 89675588f445b9c42666ea95f56b3cd022f3de66bc14031ef6640c0a9bd05769

WITH scored AS (
  SELECT
    CAST(student_number AS STRING) AS student,
    administration_period,
    response_type_code,
    COUNT(*) AS n_scores
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__benchmark_scores`
  WHERE score_source = 'dibels_pm' AND academic_year = 2026
  GROUP BY student, administration_period, response_type_code
)
SELECT
  u.__row,
  CASE
    WHEN s.student IS NULL THEN 'C1'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN scored AS s
  ON s.student = CAST(u.lea_student_identifier AS STRING)
  AND s.administration_period = u.administration_period
  AND s.response_type_code = u.response_type_code
