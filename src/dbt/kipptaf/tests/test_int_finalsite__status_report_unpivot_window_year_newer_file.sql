with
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
            finalsite_enrollment_id,
            enrollment_academic_year,

            min(file_year) as earliest_file_year,

        from {{ ref("int_finalsite__status_report_unpivot") }}
        where
            enrollment_academic_year
            between {{ var("finalsite_recruitment_year") }}
            and {{ var("finalsite_recruitment_year") }}
            + 1
        group by finalsite_enrollment_id, enrollment_academic_year
    )

select
    r.finalsite_enrollment_id,
    r.enrollment_academic_year,
    r.earliest_file_year,

    f.source_file_year,

from record_files as r
inner join
    window_year_files as f on r.enrollment_academic_year = f.enrollment_academic_year
where r.earliest_file_year > f.source_file_year
