select
    sent_date as sent_date_key,
    sent_timestamp,
    form_title,
    envelope_status as status,
    is_completed,
    is_voided_or_declined,

    {{ dbt_utils.generate_surrogate_key(["envelope_id"]) }} as signature_request_key,
from {{ ref("int_people__signature_requests") }}
