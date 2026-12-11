with
    source_rows as (
        select
            envelope_id,
            form_title,

            lower(sender) as sender_email,
            nullif(trim(envelope_status), '') as envelope_status_trimmed,

            array(
                select trim(s),
                from unnest(split(status, ',')) as s
                with
                offset as o
                order by o
            ) as signer_statuses,

            array(
                select trim(r),
                from unnest(split(role, ',')) as r
                with
                offset as o
                order by o
            ) as signer_roles,

            array(
                select lower(trim(e)),
                from unnest(split(recipient_email, ',')) as e
                with
                offset as o
                order by o
            ) as signer_emails_lower,

            -- an element neither format parses is left out, so the array is
            -- shorter than the signer list and no signer gets a timestamp
            array(
                select p.t,
                from
                    (
                        select
                            o,
                            coalesce(
                                safe.parse_timestamp('%Y-%m-%dT%H:%M:%E*SZ', d),
                                safe.parse_timestamp('%F %T', d)
                            ) as t,
                        from unnest(split(`datetime`, ',')) as d
                        with
                        offset as o
                    ) as p
                where p.t is not null
                order by p.o
            ) as signer_sent_timestamps,
        from {{ source("google_sheets", "src_google_sheets__docusign__status_feed") }}
        where envelope_id is not null
    ),

    cleaned as (
        select
            envelope_id,
            form_title,
            sender_email,
            signer_statuses,
            signer_roles,
            signer_sent_timestamps,

            lower(envelope_status_trimmed) as envelope_status,

            -- Paterson Prep staff sign with their school domain; the roster
            -- holds their kippnj.org address
            array(
                select replace(e, '@patersonprep.org', '@kippnj.org'),
                from unnest(signer_emails_lower) as e
                with
                offset as o
                order by o
            ) as signer_emails,

            (select min(t), from unnest(signer_sent_timestamps) as t) as sent_timestamp,

            coalesce(
                lower(envelope_status_trimmed) in ('voided', 'declined')
                or 'declined' in unnest(signer_statuses),
                false
            ) as is_voided_or_declined,

            case
                when envelope_status_trimmed is not null
                then lower(envelope_status_trimmed) = 'completed'
                else
                    coalesce(
                        (
                            select logical_and(s = 'completed'),
                            from unnest(signer_statuses) as s
                        ),
                        false
                    )
            end as is_completed,
        from source_rows
    ),

    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    dated as (
        select
            envelope_id,
            form_title,
            sender_email,
            envelope_status,
            sent_timestamp,
            is_completed,
            is_voided_or_declined,
            signer_emails,
            signer_statuses,
            signer_roles,
            signer_sent_timestamps,

            date(sent_timestamp, '{{ var("local_timezone") }}') as sent_date,

            signer_statuses[safe_offset(0)] = 'completed' as is_first_signer_completed,
            signer_statuses[safe_offset(1)] = 'completed' as is_second_signer_completed,
        from cleaned
    ),

    -- the Zap's lookup-or-create can race and write 2 rows for 1 envelope; it
    -- writes the timestamp only on create, so both rows share it and the row
    -- the Zap kept updating is the one furthest along
    deduplicated as (
        {{
            dbt_utils.deduplicate(
                relation="dated",
                partition_by="envelope_id",
                order_by="is_completed desc, is_voided_or_declined desc, is_first_signer_completed desc, is_second_signer_completed desc, sent_timestamp desc",
            )
        }}
    )

select
    envelope_id,
    form_title,
    sender_email,
    envelope_status,
    sent_timestamp,
    sent_date,
    is_completed,
    is_voided_or_declined,
    signer_emails,
    signer_statuses,
    signer_roles,
    signer_sent_timestamps,
from deduplicated
