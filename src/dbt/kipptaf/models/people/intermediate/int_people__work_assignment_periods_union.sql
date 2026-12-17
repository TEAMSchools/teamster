with
    status_changes as (
        select
            item_id,
            assignment_status__status_code__code_value as status_code,
            assignment_status__status_code__name as status_name,
            assignment_status__reason_code__code_value as reason_code,
            assignment_status__reason_code__name as reason_name,
            assignment_status__effective_date as effective_date_start,

            coalesce(
                date_sub(
                    lead(assignment_status__effective_date) over (
                        partition by item_id
                        order by assignment_status__effective_date asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from {{ ref("int_adp_workforce_now__workers__work_assignments") }}
        where
            rn_assignment_status_effective_date = 1
            and assignment_status__effective_date is not null
    ),

    assignment_hashes as (
        select
            item_id,
            effective_date_start,
            job_title,
            job_code__code_value,
            job_code__long_name,
            job_code__short_name,
            job_function_code__name,
            job_function_code__code_value,
            worker_type_code__code_value,
            worker_type_code__name,
            benefits_eligibility_class__group_code__name,
            location_key,
            primary_indicator,

            {{
                dbt_utils.generate_surrogate_key(
                    [
                        "job_title",
                        "job_function_code__name",
                        "job_function_code__code_value",
                        "job_code__code_value",
                    ]
                )
            }} as job_hash,
            {{
                dbt_utils.generate_surrogate_key(
                    [
                        "worker_type_code__code_value",
                        "benefits_eligibility_class__group_code__name",
                    ]
                )
            }} as type_hash,
            {{ dbt_utils.generate_surrogate_key(["primary_indicator"]) }}
            as primary_hash,
        from {{ ref("int_adp_workforce_now__workers__work_assignments") }}
    ),

    assignment_lags as (
        select
            *,

            -- one window pass serves every per-assignment attribute set
            lag(job_hash, 1, '') over w_item as job_hash_lag,
            lag(type_hash, 1, '') over w_item as type_hash_lag,
            lag(primary_hash, 1, '') over w_item as primary_hash_lag,
            -- sentinel keeps an assignment's first record even when its
            -- location_key is null, so it is not dropped as "unchanged"
            lag(location_key, 1, 'first_record') over w_item as location_key_lag,
        from assignment_hashes
        window w_item as (partition by item_id order by effective_date_start asc)
    ),

    job_changes as (
        select
            item_id,
            effective_date_start,
            job_title,
            job_code__code_value as job_code,
            job_function_code__name as job_function_description,
            job_function_code__code_value as job_function_code,

            coalesce(job_code__long_name, job_code__short_name) as job_code_name,

            coalesce(
                date_sub(
                    lead(effective_date_start) over (
                        partition by item_id order by effective_date_start asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from assignment_lags
        where job_hash != job_hash_lag
    ),

    type_changes as (
        select
            item_id,
            effective_date_start,
            worker_type_code__code_value as worker_type_code,
            worker_type_code__name as worker_type_name,
            benefits_eligibility_class__group_code__name as benefits_eligibility_class,

            coalesce(
                date_sub(
                    lead(effective_date_start) over (
                        partition by item_id order by effective_date_start asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from assignment_lags
        where type_hash != type_hash_lag
    ),

    location_changes as (
        select
            item_id,
            effective_date_start,
            location_key,

            coalesce(
                date_sub(
                    lead(effective_date_start) over (
                        partition by item_id order by effective_date_start asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from assignment_lags
        where coalesce(location_key, '') != coalesce(location_key_lag, '')
    ),

    primary_changes as (
        select
            item_id,
            effective_date_start,
            primary_indicator,

            coalesce(
                date_sub(
                    lead(effective_date_start) over (
                        partition by item_id order by effective_date_start asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from assignment_lags
        where primary_hash != primary_hash_lag
    ),

    org_units as (
        select
            item_id,
            effective_date_start,
            organizational_unit_type,
            type_code__code_value,
            name_code__code_value,

            coalesce(name_code__long_name, name_code__short_name) as name_code__name,
        from
            {{
                ref(
                    "int_adp_workforce_now__workers__work_assignments__organizational_units"
                )
            }}
    ),

    org_units_pivoted as (
        select
            item_id,
            effective_date_start,
            organizational_unit_type as assignment_type,

            max(
                if(type_code__code_value = 'Business Unit', name_code__code_value, null)
            ) as business_unit_code,
            max(
                if(type_code__code_value = 'Business Unit', name_code__name, null)
            ) as business_unit_name,
            max(
                if(type_code__code_value = 'Department', name_code__code_value, null)
            ) as department_code,
            max(
                if(type_code__code_value = 'Department', name_code__name, null)
            ) as department_name,
            max(
                if(type_code__code_value = 'Cost Number', name_code__code_value, null)
            ) as cost_number_code,
            max(
                if(type_code__code_value = 'Cost Number', name_code__name, null)
            ) as cost_number_name,
        from org_units
        group by item_id, effective_date_start, organizational_unit_type
    ),

    org_unit_hashes as (
        select
            *,

            {{
                dbt_utils.generate_surrogate_key(
                    [
                        "assignment_type",
                        "business_unit_code",
                        "department_code",
                        "cost_number_code",
                    ]
                )
            }} as attribute_hash,
        from org_units_pivoted
    ),

    org_unit_lags as (
        select
            *,

            lag(attribute_hash, 1, '') over (
                partition by item_id, assignment_type order by effective_date_start asc
            ) as attribute_hash_lag,
        from org_unit_hashes
    ),

    org_unit_changes as (
        select
            item_id,
            effective_date_start,
            assignment_type,
            business_unit_code,
            business_unit_name,
            department_code,
            department_name,
            cost_number_code,
            cost_number_name,

            coalesce(
                date_sub(
                    lead(effective_date_start) over (
                        partition by item_id, assignment_type
                        order by effective_date_start asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from org_unit_lags
        where attribute_hash != attribute_hash_lag
    ),

    reports_to_hashes as (
        select
            item_id,
            effective_date_start,
            reports_to_associate_oid,

            {{
                dbt_utils.generate_surrogate_key(
                    ["reports_to_associate_oid", "reports_to_position_id"]
                )
            }} as attribute_hash,
        from {{ ref("int_adp_workforce_now__workers__work_assignments__reports_to") }}
    ),

    reports_to_lags as (
        select
            *,

            lag(attribute_hash, 1, '') over (
                partition by item_id order by effective_date_start asc
            ) as attribute_hash_lag,
        from reports_to_hashes
    ),

    reporting_changes as (
        select
            rt.item_id,
            rt.effective_date_start,

            en.employee_number as manager_employee_number,

            coalesce(
                date_sub(
                    lead(rt.effective_date_start) over (
                        partition by rt.item_id order by rt.effective_date_start asc
                    ),
                    interval 1 day
                ),
                date '9999-12-31'
            ) as effective_date_end,
        from reports_to_lags as rt
        left join
            {{ ref("stg_adp_workforce_now__workers") }} as w
            on rt.reports_to_associate_oid = w.associate_oid
            and w.is_current_record
        left join
            {{ ref("stg_people__employee_numbers") }} as en
            on w.worker_id__id_value = en.adp_associate_id
            and en.is_active
        where rt.attribute_hash != rt.attribute_hash_lag
    )

select
    'status' as period_type,
    item_id,
    cast(null as string) as assignment_type,
    effective_date_start,
    effective_date_end,
    status_code,
    status_name,
    reason_code,
    reason_name,
    cast(null as string) as job_title,
    cast(null as string) as job_code,
    cast(null as string) as job_code_name,
    cast(null as string) as job_function_code,
    cast(null as string) as job_function_description,
    cast(null as string) as worker_type_code,
    cast(null as string) as worker_type_name,
    cast(null as string) as benefits_eligibility_class,
    cast(null as string) as business_unit_code,
    cast(null as string) as business_unit_name,
    cast(null as string) as department_code,
    cast(null as string) as department_name,
    cast(null as string) as cost_number_code,
    cast(null as string) as cost_number_name,
    cast(null as string) as location_key,
    cast(null as bool) as primary_indicator,
    cast(null as int64) as manager_employee_number,
from status_changes

union all

select
    'job' as period_type,
    item_id,
    cast(null as string) as assignment_type,
    effective_date_start,
    effective_date_end,
    cast(null as string) as status_code,
    cast(null as string) as status_name,
    cast(null as string) as reason_code,
    cast(null as string) as reason_name,
    job_title,
    job_code,
    job_code_name,
    job_function_code,
    job_function_description,
    cast(null as string) as worker_type_code,
    cast(null as string) as worker_type_name,
    cast(null as string) as benefits_eligibility_class,
    cast(null as string) as business_unit_code,
    cast(null as string) as business_unit_name,
    cast(null as string) as department_code,
    cast(null as string) as department_name,
    cast(null as string) as cost_number_code,
    cast(null as string) as cost_number_name,
    cast(null as string) as location_key,
    cast(null as bool) as primary_indicator,
    cast(null as int64) as manager_employee_number,
from job_changes

union all

select
    'worker_type' as period_type,
    item_id,
    cast(null as string) as assignment_type,
    effective_date_start,
    effective_date_end,
    cast(null as string) as status_code,
    cast(null as string) as status_name,
    cast(null as string) as reason_code,
    cast(null as string) as reason_name,
    cast(null as string) as job_title,
    cast(null as string) as job_code,
    cast(null as string) as job_code_name,
    cast(null as string) as job_function_code,
    cast(null as string) as job_function_description,
    worker_type_code,
    worker_type_name,
    benefits_eligibility_class,
    cast(null as string) as business_unit_code,
    cast(null as string) as business_unit_name,
    cast(null as string) as department_code,
    cast(null as string) as department_name,
    cast(null as string) as cost_number_code,
    cast(null as string) as cost_number_name,
    cast(null as string) as location_key,
    cast(null as bool) as primary_indicator,
    cast(null as int64) as manager_employee_number,
from type_changes

union all

select
    'organizational_unit' as period_type,
    item_id,
    assignment_type,
    effective_date_start,
    effective_date_end,
    cast(null as string) as status_code,
    cast(null as string) as status_name,
    cast(null as string) as reason_code,
    cast(null as string) as reason_name,
    cast(null as string) as job_title,
    cast(null as string) as job_code,
    cast(null as string) as job_code_name,
    cast(null as string) as job_function_code,
    cast(null as string) as job_function_description,
    cast(null as string) as worker_type_code,
    cast(null as string) as worker_type_name,
    cast(null as string) as benefits_eligibility_class,
    business_unit_code,
    business_unit_name,
    department_code,
    department_name,
    cost_number_code,
    cost_number_name,
    cast(null as string) as location_key,
    cast(null as bool) as primary_indicator,
    cast(null as int64) as manager_employee_number,
from org_unit_changes

union all

select
    'location' as period_type,
    item_id,
    cast(null as string) as assignment_type,
    effective_date_start,
    effective_date_end,
    cast(null as string) as status_code,
    cast(null as string) as status_name,
    cast(null as string) as reason_code,
    cast(null as string) as reason_name,
    cast(null as string) as job_title,
    cast(null as string) as job_code,
    cast(null as string) as job_code_name,
    cast(null as string) as job_function_code,
    cast(null as string) as job_function_description,
    cast(null as string) as worker_type_code,
    cast(null as string) as worker_type_name,
    cast(null as string) as benefits_eligibility_class,
    cast(null as string) as business_unit_code,
    cast(null as string) as business_unit_name,
    cast(null as string) as department_code,
    cast(null as string) as department_name,
    cast(null as string) as cost_number_code,
    cast(null as string) as cost_number_name,
    location_key,
    cast(null as bool) as primary_indicator,
    cast(null as int64) as manager_employee_number,
from location_changes

union all

select
    'primary' as period_type,
    item_id,
    cast(null as string) as assignment_type,
    effective_date_start,
    effective_date_end,
    cast(null as string) as status_code,
    cast(null as string) as status_name,
    cast(null as string) as reason_code,
    cast(null as string) as reason_name,
    cast(null as string) as job_title,
    cast(null as string) as job_code,
    cast(null as string) as job_code_name,
    cast(null as string) as job_function_code,
    cast(null as string) as job_function_description,
    cast(null as string) as worker_type_code,
    cast(null as string) as worker_type_name,
    cast(null as string) as benefits_eligibility_class,
    cast(null as string) as business_unit_code,
    cast(null as string) as business_unit_name,
    cast(null as string) as department_code,
    cast(null as string) as department_name,
    cast(null as string) as cost_number_code,
    cast(null as string) as cost_number_name,
    cast(null as string) as location_key,
    primary_indicator,
    cast(null as int64) as manager_employee_number,
from primary_changes

union all

select
    'reporting_relationship' as period_type,
    item_id,
    cast(null as string) as assignment_type,
    effective_date_start,
    effective_date_end,
    cast(null as string) as status_code,
    cast(null as string) as status_name,
    cast(null as string) as reason_code,
    cast(null as string) as reason_name,
    cast(null as string) as job_title,
    cast(null as string) as job_code,
    cast(null as string) as job_code_name,
    cast(null as string) as job_function_code,
    cast(null as string) as job_function_description,
    cast(null as string) as worker_type_code,
    cast(null as string) as worker_type_name,
    cast(null as string) as benefits_eligibility_class,
    cast(null as string) as business_unit_code,
    cast(null as string) as business_unit_name,
    cast(null as string) as department_code,
    cast(null as string) as department_name,
    cast(null as string) as cost_number_code,
    cast(null as string) as cost_number_name,
    cast(null as string) as location_key,
    cast(null as bool) as primary_indicator,
    manager_employee_number,
from reporting_changes
