with
    forms as (
        select
            envelope_id,
            form_title,
            sent_timestamp,
            sent_date,
            envelope_status,
            staff_signer_status,
            approver_signer_status,
            is_completed,
            is_voided_or_declined,
            pending_with,
            staff_email,
            approver_email,

            {{ staff_key("staff_employee_number", nullable=true) }} as staff_key,
            {{ staff_key("approver_employee_number", nullable=true) }}
            as approver_staff_key,
        from {{ ref("int_people__grants_timesheet_forms") }}
    )

select
    h.staff_work_history_key,

    f.approver_staff_key,
    f.sent_date as sent_date_key,
    f.sent_timestamp,
    f.form_title,
    f.envelope_status,
    f.staff_signer_status,
    f.approver_signer_status,
    f.is_completed,
    f.is_voided_or_declined,
    f.pending_with,
    f.staff_email as staff_signer_email,
    f.approver_email as approver_signer_email,

    {{ dbt_utils.generate_surrogate_key(["f.envelope_id"]) }}
    as grants_timesheet_form_key,
from forms as f
left join
    {{ ref("dim_staff_work_history") }} as h
    on f.staff_key = h.staff_key
    and f.sent_date between h.effective_start_date and h.effective_end_date
    and h.is_primary_position
