with
    stints as (
        select
            es.student_number,
            es._dbt_source_project,
            es.region,
            es.academic_year,
            es.entrydate,
            es.schoolid,
            es.grade_level,

            syr.school_last_in_session_date,

            {{
                enrolled_window_start_date(
                    "es.entrydate", "syr.school_first_in_session_date"
                )
            }} as enrolled_window_start_date,

            {{
                enrolled_window_end_date(
                    "es.last_enrolled_date", "syr.school_last_in_session_date"
                )
            }} as enrolled_window_end_date,

            -- a stint that ends before it starts never attended
            coalesce(es.last_enrolled_date >= es.entrydate, true) as is_attended,
        from {{ ref("int_students__enrollment_stints") }} as es
        left join
            {{ ref("int_students__school_year_rollup") }} as syr
            on es.schoolid = syr.schoolid
            and es._dbt_source_project = syr._dbt_source_project
            and es.academic_year = syr.academic_year
        where es.entrydate is not null
    ),

    stint_bounds as (
        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            entrydate,
            schoolid,
            grade_level,
            enrolled_window_start_date,
            enrolled_window_end_date,
            school_last_in_session_date,

            date_sub(
                lead(entrydate) over (
                    partition by student_number, _dbt_source_project, academic_year
                    order by entrydate
                ),
                interval 1 day
            ) as next_entry_eve,
        from stints
        where is_attended
    ),

    -- dim_dates runs to 9999-12-31. Every day past today is unreachable --
    -- window_end is itself capped at today -- so filtering here cuts the range
    -- join's right side from 2.9M rows to a few thousand. Without it the join
    -- exceeds BigQuery's on-demand CPU-to-bytes ratio and the query is refused.
    calendar_spine as (
        select date_key,
        from {{ ref("dim_dates") }}
        where date_key <= current_date('{{ var("local_timezone") }}')
    ),

    -- a stint whose school has no calendar has a null window and joins no days
    -- below
    stint_ends as (
        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            entrydate,
            schoolid,
            grade_level,

            enrolled_window_start_date as window_start,

            least(
                enrolled_window_end_date, current_date('{{ var("local_timezone") }}')
            ) as enrolled_end,

            -- the tail runs to the student's next stint in the region, else to
            -- the school's last day
            least(
                coalesce(next_entry_eve, school_last_in_session_date),
                school_last_in_session_date,
                current_date('{{ var("local_timezone") }}')
            ) as tail_end,
        from stint_bounds
    ),

    enrollment_windows as (
        select
            student_number,
            _dbt_source_project,
            region,
            academic_year,
            entrydate,
            schoolid,
            grade_level,
            window_start,
            enrolled_end,

            -- an overlapping next stint never cuts an enrolled day, and a stint
            -- with no enrolled day in its year gets no tail
            if(
                enrolled_end >= window_start,
                greatest(enrolled_end, tail_end),
                enrolled_end
            ) as window_end,
        from stint_ends
    )

select
    w.student_number,
    w._dbt_source_project,
    w.academic_year,
    w.entrydate,
    w.schoolid,
    w.grade_level,

    d.date_key as calendardate,

    cd.week_start_date,
    cd.week_end_date,

    cw.week_start_monday,
    cw.week_end_sunday,
    cw.week_number_academic_year,

    t.term,
    t.semester,

    ar.full_year_credit_date,

    w.academic_year - 1990 as yearid,

    coalesce(cd.is_in_session, false) as is_in_session_day,

    if(
        coalesce(cd.is_in_session, false),
        coalesce(cd.membershipvalue, cast(0 as float64)),
        cast(0 as float64)
    ) as membershipvalue,

    d.date_key <= w.enrolled_end as is_enrolled,
from enrollment_windows as w
inner join
    calendar_spine as d on w.window_start <= d.date_key and w.window_end >= d.date_key
left join
    {{ ref("int_students__calendar_day") }} as cd
    on w.schoolid = cd.schoolid
    and w._dbt_source_project = cd._dbt_source_project
    and d.date_key = cd.date_value
left join
    {{ ref("int_students__calendar_week") }} as cw
    on w.schoolid = cw.schoolid
    and w._dbt_source_project = cw._dbt_source_project
    and d.date_key between cw.week_start_monday and cw.week_end_sunday
left join
    {{ ref("int_students__terms") }} as t
    on w.schoolid = t.schoolid
    and w._dbt_source_project = t._dbt_source_project
    and d.date_key between t.term_start_date and t.term_end_date
    and t.term is not null
left join
    {{ ref("int_finance__ade_rules") }} as ar
    on w.region = ar.region
    and w.academic_year = ar.academic_year
