select
    f.signature_request_key as grants_timesheet_form_key,
    f.form_title,
    f.sent_timestamp,
    f.status as envelope_status,
    f.is_completed,
    f.is_voided_or_declined,

    ss.signer_email as staff_email,
    ss.signer_status as staff_signer_status,

    sa.signer_email as approver_email,
    sa.signer_status as approver_signer_status,

    h.business_unit_name as home_business_unit_name,
    h.department_name as home_department_name,
    h.position_title as job_title,

    s.full_name as staff_full_name,
    s.work_email as mail,
    s.active_directory_username as sam_account_name,
    s.user_principal_name,

    l.name as location_clean_name,
    l.campus as campus_name,

    m.work_email as reports_to_mail,
    m.active_directory_username as reports_to_sam_account_name,

    a.full_name as approver_full_name,
    a.work_email as approver_mail,
    a.active_directory_username as approver_sam_account_name,

    coalesce(s.full_name, ss.signer_email) as staff_display_name,
    coalesce(a.full_name, sa.signer_email) as approver_display_name,

    -- ADP job versions before 2025 carry no job function; the assignment's
    -- current job stands in for the missing value
    coalesce(h.job_function_name, j.job_function_description) as job_function,
    coalesce(h.job_function_code, j.job_function_code) as job_function_code,

    ss.staff_work_history_key is not null as is_staff_matched,

    case
        when ss.is_awaiting_signature
        then 'staff'
        when sa.is_awaiting_signature
        then 'approver'
    end as pending_with,
from {{ ref("fct_signature_requests") }} as f
left join
    {{ ref("fct_signature_request_signers") }} as ss
    on f.signature_request_key = ss.signature_request_key
    and ss.routing_order = 1
left join
    {{ ref("fct_signature_request_signers") }} as sa
    on f.signature_request_key = sa.signature_request_key
    and sa.routing_order = 2
left join
    {{ ref("dim_staff_work_history") }} as h
    on ss.staff_work_history_key = h.staff_work_history_key
left join {{ ref("dim_staff") }} as s on h.staff_key = s.staff_key
left join {{ ref("dim_locations") }} as l on h.work_location_key = l.location_key
left join {{ ref("dim_staff") }} as m on h.manager_staff_key = m.staff_key
left join
    {{ ref("dim_work_assignment_jobs") }} as j
    on h.work_assignment_key = j.work_assignment_key
    and j.is_current
left join
    {{ ref("dim_staff_work_history") }} as ha
    on sa.staff_work_history_key = ha.staff_work_history_key
left join {{ ref("dim_staff") }} as a on ha.staff_key = a.staff_key
