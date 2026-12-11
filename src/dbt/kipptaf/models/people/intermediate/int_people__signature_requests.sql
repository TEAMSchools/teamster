select
    envelope_id,
    form_title,
    sender_email,
    envelope_status,
    sent_timestamp,
    sent_date,
    is_completed,
    is_voided_or_declined,
from {{ ref("stg_google_sheets__docusign__status_feed") }}
