with
    stint_buckets as (
        select
            student_number,
            _dbt_source_project,
            academic_year,
            entrydate,

            max(
                if(status_type = 'bucket' and `subject` = 'Reading', bucket, null)
            ) as reading_bucket,
            max(
                if(status_type = 'bucket' and `subject` = 'Math', bucket, null)
            ) as math_bucket,
        from {{ ref("int_students__enrollment_status_union") }}
        where
            rn_status = 1
            -- first year of the 4-bucket model
            and academic_year >= 2025
            -- graduate placeholders are not enrollments
            and grade_level != 99
        group by student_number, _dbt_source_project, academic_year, entrydate
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "student_number",
                "_dbt_source_project",
                "academic_year",
                "entrydate",
                "subject",
            ]
        )
    }} as student_enrollment_bucket_key,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,

    `subject`,

    coalesce(
        if(`subject` = 'Reading', reading_bucket, math_bucket), 'Bucket 4'
    ) as bucket,
from stint_buckets
cross join unnest(['Reading', 'Math']) as `subject`
