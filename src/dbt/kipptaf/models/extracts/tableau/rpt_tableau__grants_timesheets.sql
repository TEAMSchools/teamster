-- trunk-ignore(sqlfluff/ST06): contract column order is mandated
select
    envelope_id,
    form_title,
    sent_timestamp,
    envelope_status,
    is_completed,
    is_voided_or_declined,
    pending_with,
    staff_email,
    approver_email,
    staff_signer_status,
    approver_signer_status,
    is_staff_matched,
    staff_full_name,
    staff_display_name,
    approver_full_name,
    approver_display_name,
    approver_mail,
    approver_sam_account_name,

    location_clean_name,
    campus_name,

    case
        home_business_unit_name
        when 'TEAM'
        then 'TEAM Academy Charter School'
        when 'KCNA'
        then 'KIPP Cooper Norcross Academy'
        when 'MIA'
        then 'KIPP Miami'
        when 'KNJ'
        then 'KIPP TEAM and Family Schools Inc.'
        else home_business_unit_name
    end as home_business_unit_name,
    home_department_name,
    job_function,
    job_title,

    mail,
    user_principal_name,
    sam_account_name,

    reports_to_mail,
    reports_to_sam_account_name,
from {{ ref("int_people__grants_timesheet_forms") }}
