-- trunk-ignore-all(sqlfluff)
-- fmt: off
-- cause C3 = cube: Cube keeps only internal assessments (where rr.is_internal_assessment)
-- cause C6 = cube: Cube keeps a score only when it resolves to a section enrollment (inner join to int_assessments__resolved_section_enrollments); the dashboard needs only the student's year enrollment
-- cause C7 = cube: the score's section enrollment attaches to no school enrollment stint (its student_enrollment_key is null or matches no dim_student_enrollments row), so Cube reaches no student or school and its school access filter drops the score
-- cause C8 = cube: Cube's reporting scope leaves out internal assessments with no module type (is_in_reporting_scope); the dashboard counts them
-- cause C9 = cube: Cube's reporting scope leaves out internal scores of students with an out-of-district placement in the score's year (is_in_reporting_scope); the dashboard counts them
-- unchanged C3 since 2e047da162dc7df95edd6ab3d931bf233c5957ca5cf7b2e736b0348882e77a0b
-- unchanged C3 since 44d713f124db4b75a97079f863455ac1cf0aa5743dfafb12e3dd36d430fe597f
-- unchanged C3 since 35356d9748988131d866523dbc515785d2746d8f448011e54bd1251a401be7ef
-- unchanged C6 since 2e047da162dc7df95edd6ab3d931bf233c5957ca5cf7b2e736b0348882e77a0b
-- unchanged C6 since 44d713f124db4b75a97079f863455ac1cf0aa5743dfafb12e3dd36d430fe597f
-- unchanged C6 since 35356d9748988131d866523dbc515785d2746d8f448011e54bd1251a401be7ef
-- unchanged C7 since 44d713f124db4b75a97079f863455ac1cf0aa5743dfafb12e3dd36d430fe597f
-- unchanged C7 since 35356d9748988131d866523dbc515785d2746d8f448011e54bd1251a401be7ef
-- unchanged C8 since 35356d9748988131d866523dbc515785d2746d8f448011e54bd1251a401be7ef
-- saved 7964c39616820fc0ee143f8975441a809a02bed56bbdc56c112a6e4150f873ad

WITH chain AS (
  SELECT
    CAST(rr.student_number AS STRING) AS student,
    CAST(rr.assessment_id AS STRING) AS assessment,
    LOGICAL_OR(rr.is_internal_assessment) AS is_internal,
    LOGICAL_OR(sr.student_number IS NOT NULL) AS has_section,
    LOGICAL_AND(IF(sr.student_number IS NULL, NULL, se.student_enrollment_key IS NULL)) AS no_stint,
    LOGICAL_AND(da.module_type_null) AS untagged,
    LOGICAL_OR(od.student_number IS NOT NULL) AS any_ood
  FROM `teamster-332318`.`kipptaf_assessments`.`int_assessments__response_rollup` AS rr
  LEFT JOIN `teamster-332318`.`kipptaf_assessments`.`int_assessments__resolved_section_enrollments` AS sr
    ON rr.student_number = sr.student_number
    AND rr.source = sr.source
    AND rr.assessment_id = sr.canonical_assessment_id
    AND rr._dbt_source_project = sr._dbt_source_project
    AND sr.source_type = 'internal'
  LEFT JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_section_enrollments` AS sse
    ON sse.student_section_enrollment_key = sr.student_section_enrollment_key
  LEFT JOIN `teamster-332318`.`kipptaf_marts`.`dim_student_enrollments` AS se
    ON se.student_enrollment_key = sse.student_enrollment_key
  LEFT JOIN (
    SELECT DISTINCT student_number, academic_year, _dbt_source_project
    FROM `teamster-332318`.`kipptaf_students`.`int_students__student_enrollments`
    WHERE is_out_of_district
  ) AS od
    ON od.student_number = rr.student_number
    AND od.academic_year = rr.academic_year
    AND od._dbt_source_project = rr._dbt_source_project
  LEFT JOIN (
    SELECT source_assessment_id, LOGICAL_AND(module_type IS NULL) AS module_type_null
    FROM `teamster-332318`.`kipptaf_marts`.`dim_assessments`
    WHERE is_internal_assessment
    GROUP BY source_assessment_id
  ) AS da
    ON da.source_assessment_id = rr.assessment_id
  WHERE rr.academic_year >= 2025
  GROUP BY student, assessment
)
SELECT
  u.__row,
  CASE
    WHEN ch.student IS NULL THEN 'UNEXPLAINED'
    WHEN NOT ch.is_internal THEN 'C3'
    WHEN NOT ch.has_section THEN 'C6'
    WHEN ch.no_stint THEN 'C7'
    WHEN ch.untagged THEN 'C8'
    WHEN ch.any_ood THEN 'C9'
    ELSE 'UNEXPLAINED'
  END AS cause
FROM {unmatched} AS u
LEFT JOIN chain AS ch
  ON ch.student = CAST(u.lea_student_identifier AS STRING)
  AND ch.assessment = CAST(u.source_assessment_id AS STRING)
