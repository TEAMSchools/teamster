select
    f.grants_timesheet_form_key,
    f.form_title,
    f.sent_timestamp,
    f.envelope_status,
    f.is_completed,
    f.is_voided_or_declined,
    f.pending_with,
    f.staff_signer_email as staff_email,
    f.approver_signer_email as approver_email,
    f.staff_signer_status,
    f.approver_signer_status,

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

    coalesce(s.full_name, f.staff_signer_email) as staff_display_name,
    coalesce(a.full_name, f.approver_signer_email) as approver_display_name,

    -- ADP job versions before 2025 carry no job function; the assignment's
    -- current job stands in for the missing value
    coalesce(h.job_function, j.job_function_description) as job_function,
    coalesce(h.job_function_code, j.job_function_code) as job_function_code,

    f.staff_work_history_key is not null as is_staff_matched,
from {{ ref("fct_grants_timesheet_forms") }} as f
left join
    {{ ref("dim_staff_work_history") }} as h
    on f.staff_work_history_key = h.staff_work_history_key
left join {{ ref("dim_staff") }} as s on h.staff_key = s.staff_key
left join {{ ref("dim_locations") }} as l on h.work_location_key = l.location_key
left join {{ ref("dim_staff") }} as m on h.manager_staff_key = m.staff_key
left join
    {{ ref("dim_work_assignment_jobs") }} as j
    on h.work_assignment_key = j.work_assignment_key
    and j.is_current
left join {{ ref("dim_staff") }} as a on f.approver_staff_key = a.staff_key
