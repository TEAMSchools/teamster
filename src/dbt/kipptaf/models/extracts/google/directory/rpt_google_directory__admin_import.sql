with
    staff_roster as (
        select
            u.primary_email_lower as email,

            x.location_google_student_org_unit_path as org_unit_path,

            lower(
                regexp_extract(x.location_google_student_org_unit_path, r'([^/]+)$')
            ) as org_unit_name,
        from {{ ref("int_people__staff_roster") }} as sr
        inner join
            {{ ref("stg_google_directory__users") }} as u
            on sr.google_email = u.primary_email_lower
        inner join
            {{ ref("int_people__location_crosswalk") }} as x
            on sr.home_work_location_name = x.location_name
            and x.location_google_student_org_unit_path is not null
        where
            sr.user_principal_name is not null
            and sr.assignment_status not in ('Terminated', 'Deceased')
    ),

    with_slug as (
        select
            email,
            org_unit_path,

            trim(regexp_replace(org_unit_name, r'[^a-z0-9]+', '-'), '-') as slug,
        from staff_roster
    )

select
    email,
    org_unit_path,

    -- Workspace domain of the rspw-* security groups.
    concat('rspw-', slug, '@apps.teamschools.org') as group_key,
from with_slug
