with
    source_rows as (
        select
            envelope_id,
            form_title,

            split(status, ',') as signer_statuses,
            split(recipient_email, ',') as signer_emails,
            split(role, ',') as signer_roles,
            lower(sender) as sender_email,
            nullif(trim(envelope_status), '') as envelope_status_trimmed,

            (
                select
                    min(
                        coalesce(
                            safe.parse_timestamp('%Y-%m-%dT%H:%M:%E*SZ', d),
                            safe.parse_timestamp('%F %T', d)
                        )
                    ),
                from unnest(split(datetime, ',')) as d
            ) as sent_timestamp,
        from {{ source("google_sheets", "src_google_sheets__docusign__status_feed") }}
        where envelope_id is not null
    ),

    signers as (
        select
            envelope_id,
            form_title,
            sender_email,
            sent_timestamp,

            lower(envelope_status_trimmed) as envelope_status,
            trim(signer_statuses[safe_offset(0)]) as staff_signer_status,
            trim(signer_statuses[safe_offset(1)]) as approver_signer_status,
            trim(signer_roles[safe_offset(0)]) as staff_role,
            trim(signer_roles[safe_offset(1)]) as approver_role,
            lower(trim(signer_emails[safe_offset(0)])) as staff_email_trimmed,
            lower(trim(signer_emails[safe_offset(1)])) as approver_email_trimmed,
        from source_rows
    ),

    cleaned as (
        select
            envelope_id,
            form_title,
            sender_email,
            staff_signer_status,
            approver_signer_status,
            staff_role,
            approver_role,
            sent_timestamp,
            envelope_status,

            -- Paterson Prep staff sign with their school domain; the roster
            -- holds their kippnj.org address
            replace(
                staff_email_trimmed, '@patersonprep.org', '@kippnj.org'
            ) as staff_email,
            replace(
                approver_email_trimmed, '@patersonprep.org', '@kippnj.org'
            ) as approver_email,

            coalesce(
                envelope_status in ('voided', 'declined')
                or staff_signer_status = 'declined'
                or approver_signer_status = 'declined',
                false
            ) as is_voided_or_declined,

            case
                when envelope_status is not null
                then envelope_status = 'completed'
                when
                    staff_signer_status = 'completed'
                    and coalesce(approver_signer_status, 'completed') = 'completed'
                then true
                else false
            end as is_completed,
        from signers
    )

    -- the Zap's lookup-or-create can race and write 2 rows for 1 envelope; it
    -- writes the timestamp only on create, so both rows share it and the row
    -- the Zap kept updating is the one furthest along
    {{
        dbt_utils.deduplicate(
            relation="cleaned",
            partition_by="envelope_id",
            order_by="is_completed desc, is_voided_or_declined desc, (staff_signer_status = 'completed') desc, (approver_signer_status = 'completed') desc, sent_timestamp desc",
        )
    }}
