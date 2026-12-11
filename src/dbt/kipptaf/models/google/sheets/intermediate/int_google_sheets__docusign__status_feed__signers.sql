with
    signers as (
        select
            sf.envelope_id,
            sf.is_voided_or_declined,
            sf.signer_statuses,
            sf.signer_roles,
            sf.signer_sent_timestamps,

            e as signer_email,
            o as signer_offset,

            array_length(sf.signer_sent_timestamps)
            = array_length(sf.signer_emails) as has_timestamp_per_signer,
        from {{ ref("stg_google_sheets__docusign__status_feed") }} as sf
        cross join unnest(sf.signer_emails) as e
        with
        offset as o
    )

select
    envelope_id,
    signer_email,
    is_voided_or_declined,

    signer_offset + 1 as routing_order,
    signer_statuses[safe_offset(signer_offset)] as signer_status,
    signer_roles[safe_offset(signer_offset)] as signer_role,

    if(
        has_timestamp_per_signer,
        signer_sent_timestamps[safe_offset(signer_offset)],
        null
    ) as signer_sent_timestamp,
from signers
