select
    sf.envelope_id,
    sf.form_title,
    sf.sent_timestamp,
    sf.envelope_status,
    sf.is_completed,
    sf.is_voided_or_declined,
    sf.staff_email,
    sf.approver_email,
    sf.staff_signer_status,
    sf.approver_signer_status,

    sr.formatted_name as staff_full_name,
    sr.home_department_name,
    sr.job_function,
    sr.job_title,
    sr.mail,
    sr.user_principal_name,
    sr.sam_account_name,
    sr.reports_to_mail,
    sr.reports_to_sam_account_name,

    lc.location_clean_name,
    lc.campus_name,

    ar.formatted_name as approver_full_name,
    ar.mail as approver_mail,
    ar.sam_account_name as approver_sam_account_name,

    coalesce(sr.formatted_name, sf.staff_email) as staff_display_name,
    coalesce(ar.formatted_name, sf.approver_email) as approver_display_name,

    sr.mail is not null as is_staff_matched,

    case
        sr.home_business_unit_name
        when 'TEAM'
        then 'TEAM Academy Charter School'
        when 'KCNA'
        then 'KIPP Cooper Norcross Academy'
        when 'MIA'
        then 'KIPP Miami'
        when 'KNJ'
        then 'KIPP TEAM and Family Schools Inc.'
        else sr.home_business_unit_name
    end as home_business_unit_name,

    case
        when sf.is_completed or sf.is_voided_or_declined
        then null
        when sf.staff_signer_status = 'completed'
        then 'approver'
        else 'staff'
    end as pending_with,
from {{ ref("stg_google_sheets__docusign__status_feed") }} as sf
left join {{ ref("int_people__staff_roster") }} as sr on sf.staff_email = sr.mail
left join
    {{ ref("int_people__location_crosswalk") }} as lc
    on sr.home_work_location_name = lc.location_name
left join {{ ref("int_people__staff_roster") }} as ar on sf.approver_email = ar.mail
