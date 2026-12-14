with
    signers as (
        select
            envelope_id,
            routing_order,
            signer_role,
            signer_email,
            signer_status,
            signer_sent_timestamp,
            is_awaiting_signature,
            sent_date,

            {{ staff_key("employee_number", nullable=true) }} as staff_key,
        from {{ ref("int_people__signature_request_signers") }}
    )

select
    h.staff_work_history_key,

    s.routing_order,
    s.signer_role,
    s.signer_email,
    s.signer_status,
    s.signer_sent_timestamp,
    s.is_awaiting_signature,

    {{ dbt_utils.generate_surrogate_key(["s.envelope_id", "s.routing_order"]) }}
    as signature_request_signer_key,
    {{ dbt_utils.generate_surrogate_key(["s.envelope_id"]) }} as signature_request_key,
from signers as s
left join
    {{ ref("dim_staff_work_history") }} as h
    on s.staff_key = h.staff_key
    and s.sent_date between h.effective_start_date and h.effective_end_date
    and h.is_primary_position
