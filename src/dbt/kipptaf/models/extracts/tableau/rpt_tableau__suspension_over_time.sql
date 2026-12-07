with
    suspension_dates as (
        select
            _dbt_source_relation,
            _dbt_source_project,
            student_school_id as student_number,
            create_ts_academic_year as academic_year,

            min(`start_date`) as first_suspension_date,

            min(
                if(suspension_type = 'ISS', `start_date`, null)
            ) as first_suspension_date_iss,

            min(
                if(suspension_type = 'OSS', `start_date`, null)
            ) as first_suspension_date_oss,
        from {{ ref("int_deanslist__incidents__penalties") }}
        where is_suspension
        group by
            _dbt_source_relation,
            _dbt_source_project,
            student_school_id,
            create_ts_academic_year
    ),

    suspension_end_days as (
        select
            _dbt_source_project,
            student_school_id as student_number,
            create_ts_academic_year as academic_year,
            end_date,

            sum(num_days) as num_days,
            sum(if(suspension_type = 'OSS', num_days, null)) as num_days_oss,
            sum(if(suspension_type = 'ISS', num_days, null)) as num_days_iss,
            count(incident_penalty_id) as suspension_count,
        from {{ ref("int_deanslist__incidents__penalties") }}
        where is_suspension
        group by
            _dbt_source_project, student_school_id, create_ts_academic_year, end_date
    )

select
    co.student_number,
    co.student_name as lastfirst,
    co.academic_year,
    co.region,
    co.school_level,
    co.school,
    co.grade_level,
    co.advisory_name as team,
    co.entrydate,
    -- the workbook field keeps its old name; the value is the last enrolled day
    co.last_enrolled_date as exitdate,
    co.special_education_code,
    co.is_504,
    co.lep_status,
    co.gender,
    co.ethnicity,
    co.is_out_of_district,
    co.is_self_contained,
    co.iep_status,

    date_day,

    s.first_suspension_date,
    s.first_suspension_date_iss,
    s.first_suspension_date_oss,

    rt.name as term,

    if(date_day = rt.end_date, true, false) as is_last_day_of_term,

    if(date_day >= s.first_suspension_date, 1, 0) as is_susp_running,
    if(date_day >= s.first_suspension_date_iss, 1, 0) as is_iss_running,
    if(date_day >= s.first_suspension_date_oss, 1, 0) as is_oss_running,

    sum(sd.num_days) over (
        partition by co.student_number, co.academic_year order by date_day asc
    ) as total_suspended_days_running,

    sum(sd.num_days_oss) over (
        partition by co.student_number, co.academic_year order by date_day asc
    ) as oss_suspended_days_running,

    sum(sd.num_days_iss) over (
        partition by co.student_number, co.academic_year order by date_day asc
    ) as iss_suspended_days_running,

    sum(ifnull(sd.suspension_count, 0)) over (
        partition by co.student_number, co.academic_year order by date_day asc
    ) as total_suspension_incidents_running,
from {{ ref("int_extracts__student_enrollments") }} as co
inner join
    unnest(
        generate_date_array(
            '{{ var("current_academic_year") - 1 }}-08-01',
            current_date('{{ var("local_timezone") }}')
        )
    ) as date_day
    on date_day between co.entrydate and date(co.academic_year + 1, 6, 30)
left join
    suspension_dates as s
    on co.student_number = s.student_number
    and co.academic_year = s.academic_year
    and co._dbt_source_project = s._dbt_source_project
left join
    suspension_end_days as sd
    on co.student_number = sd.student_number
    and co.academic_year = sd.academic_year
    and co._dbt_source_project = sd._dbt_source_project
    and date_day = sd.end_date
left join
    {{ ref("stg_google_sheets__reporting__terms") }} as rt
    on date_day between rt.start_date and rt.end_date
    and co.schoolid = rt.school_id
    and co.academic_year = rt.academic_year
    and rt.type = 'RT'
where co.rn_year = 1 and co.academic_year >= {{ var("current_academic_year") - 1 }}
