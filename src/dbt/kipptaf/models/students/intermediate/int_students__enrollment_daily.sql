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

            -- a stint that ends before it starts never attended
            coalesce(es.last_enrolled_date >= es.entrydate, true) as is_attended,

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
    ),

    -- expanding each window row-locally avoids a range join, which BigQuery
    -- plans as a cross join; a null or inverted window yields no days
    days as (
        select
            w.student_number,
            w._dbt_source_project,
            w.region,
            w.academic_year,
            w.entrydate,
            w.schoolid,
            w.grade_level,
            w.enrolled_end,

            d as calendardate,

            -- calendar weeks always start on the ISO Monday, so the week joins
            -- on equality instead of a range
            date_trunc(d, isoweek) as iso_week_monday,
        from enrollment_windows as w
        cross join unnest(generate_date_array(w.window_start, w.window_end)) as d
    )

select
    dy.student_number,
    dy._dbt_source_project,
    dy.academic_year,
    dy.entrydate,
    dy.schoolid,
    dy.grade_level,
    dy.calendardate,

    cd.week_start_date,
    cd.week_end_date,

    cw.week_start_monday,
    cw.week_end_sunday,
    cw.week_number_academic_year,

    t.term,
    t.semester,

    ar.full_year_credit_date,

    dy.academic_year - 1990 as yearid,

    coalesce(cd.is_in_session, false) as is_in_session_day,

    if(
        coalesce(cd.is_in_session, false),
        coalesce(cd.membershipvalue, cast(0 as float64)),
        cast(0 as float64)
    ) as membershipvalue,

    dy.calendardate <= dy.enrolled_end as is_enrolled,
from days as dy
left join
    {{ ref("int_students__calendar_day") }} as cd
    on dy.schoolid = cd.schoolid
    and dy._dbt_source_project = cd._dbt_source_project
    and dy.calendardate = cd.date_value
left join
    {{ ref("int_students__calendar_week") }} as cw
    on dy.schoolid = cw.schoolid
    and dy._dbt_source_project = cw._dbt_source_project
    and dy.iso_week_monday = cw.week_start_monday
left join
    {{ ref("int_students__terms") }} as t
    on dy.schoolid = t.schoolid
    and dy._dbt_source_project = t._dbt_source_project
    and dy.academic_year = t.academic_year
    and dy.calendardate between t.term_start_date and t.term_end_date
    and t.term is not null
left join
    {{ ref("int_finance__ade_rules") }} as ar
    on dy.region = ar.region
    and dy.academic_year = ar.academic_year
