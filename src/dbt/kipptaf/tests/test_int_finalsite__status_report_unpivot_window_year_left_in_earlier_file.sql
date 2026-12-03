with
    -- TODO(#6579): read the file pick from a Finalsite source model, not a copy.
    -- keep in sync with window_year_files in int_tableau__finalsite_student_scaffold
    window_year_files as (
        select
            enrollment_academic_year,

            coalesce(
                max(if(file_year = enrollment_academic_year, file_year, null)),
                {{ var("finalsite_recruitment_year") }}
            ) as source_file_year,

        from {{ ref("int_finalsite__status_report_unpivot") }}
        where
            enrollment_academic_year
            between {{ var("finalsite_recruitment_year") }}
            and {{ var("finalsite_recruitment_year") }}
            + 1
        group by enrollment_academic_year
    ),

    record_files as (
        select
            u.finalsite_enrollment_id,
            u.enrollment_academic_year,

            f.source_file_year,

            countif(u.file_year = f.source_file_year) as n_source_file_rows,
            countif(
                u.file_year >= {{ var("finalsite_recruitment_year") }}
                and u.file_year < f.source_file_year
            ) as n_earlier_file_rows,

        from {{ ref("int_finalsite__status_report_unpivot") }} as u
        inner join
            window_year_files as f
            on u.enrollment_academic_year = f.enrollment_academic_year
        group by
            u.finalsite_enrollment_id, u.enrollment_academic_year, f.source_file_year
    )

select finalsite_enrollment_id, enrollment_academic_year, source_file_year,
from record_files
where n_earlier_file_rows > 0 and n_source_file_rows = 0
