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

    sr.employee_number as staff_employee_number,

    ar.employee_number as approver_employee_number,

    date(sf.sent_timestamp, '{{ var("local_timezone") }}') as sent_date,

    case
        when sf.is_completed or sf.is_voided_or_declined
        then null
        when sf.staff_signer_status = 'completed'
        then 'approver'
        else 'staff'
    end as pending_with,
from {{ ref("stg_google_sheets__docusign__status_feed") }} as sf
left join {{ ref("int_people__staff_roster") }} as sr on sf.staff_email = sr.mail
left join {{ ref("int_people__staff_roster") }} as ar on sf.approver_email = ar.mail
