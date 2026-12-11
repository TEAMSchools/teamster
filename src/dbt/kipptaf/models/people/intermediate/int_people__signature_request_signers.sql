with
    first_incomplete as (
        select envelope_id, min(routing_order) as routing_order,
        from {{ ref("int_google_sheets__docusign__status_feed__signers") }}
        where signer_status is distinct from 'completed'
        group by envelope_id
    )

select
    sg.envelope_id,
    sg.routing_order,
    sg.signer_email,
    sg.signer_status,
    sg.signer_role,
    sg.signer_sent_timestamp,

    sr.employee_number,

    r.sent_date,

    coalesce(
        sg.routing_order = fi.routing_order
        and not r.is_completed
        and not r.is_voided_or_declined,
        false
    ) as is_awaiting_signature,
from {{ ref("int_google_sheets__docusign__status_feed__signers") }} as sg
inner join
    {{ ref("int_people__signature_requests") }} as r on sg.envelope_id = r.envelope_id
left join {{ ref("int_people__staff_roster") }} as sr on sg.signer_email = sr.mail
left join first_incomplete as fi on sg.envelope_id = fi.envelope_id
