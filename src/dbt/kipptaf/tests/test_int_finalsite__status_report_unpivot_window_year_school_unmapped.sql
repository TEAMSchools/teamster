select
    enrollment_academic_year,
    region,
    assigned_school,

    count(distinct finalsite_enrollment_id) as n_records,

from {{ ref("int_finalsite__status_report_unpivot") }}
where
    enrollment_academic_year
    between {{ var("finalsite_recruitment_year") }}
    and {{ var("finalsite_recruitment_year") }}
    + 1
    and assigned_school is not null
    and schoolid = 0
group by enrollment_academic_year, region, assigned_school
