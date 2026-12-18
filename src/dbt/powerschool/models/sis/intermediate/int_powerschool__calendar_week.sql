with
    terms as (
        select
            schoolid,
            yearid,
            academic_year,
            abbreviation,
            firstday,
            lastday,
            portion,

            -- staging semester assumes quarters; semester years use their own term
            case portion when 4 then semester when 2 then abbreviation end as semester,

            max(portion) over (partition by schoolid, yearid) as term_unit_portion,
        from {{ ref("stg_powerschool__terms") }}
        -- Portions above 4 are partial-year terms (exam weeks, cycles) that do
        -- not split the whole year.
        where portion <= 4
    ),

    week_rollup as (
        select
            cd.schoolid,
            cd.week_start_date,
            cd.week_end_date,

            sch.school_level,

            t.yearid,
            t.academic_year,

            date_add(cd.week_start_date, interval 1 day) as week_start_monday,
            date_add(cd.week_end_date, interval 1 day) as week_end_sunday,

            min(cd.date_value) as school_week_start_date,
            max(cd.date_value) as school_week_end_date,
            count(cd.date_value) as date_count,

            max(t.semester) as semester,
            max(t.abbreviation) as term,
        from {{ ref("stg_powerschool__calendar_day") }} as cd
        inner join
            {{ ref("stg_powerschool__schools") }} as sch
            on cd.schoolid = sch.school_number
        inner join
            {{ ref("stg_powerschool__cycle_day") }} as cy on cd.cycle_day_id = cy.id
        inner join
            terms as t
            on cd.schoolid = t.schoolid
            and cd.date_value between t.firstday and t.lastday
            and t.portion = t.term_unit_portion
        inner join
            {{ ref("stg_powerschool__bell_schedule") }} as bs
            on cd.schoolid = bs.schoolid
            and cd.bell_schedule_id = bs.id
        where cd.insession = 1 and cd.membershipvalue > 0
        group by
            cd.schoolid,
            cd.week_start_date,
            cd.week_end_date,
            sch.school_level,
            t.yearid,
            t.academic_year
    ),

    school_year_in_session as (
        select
            schoolid,
            yearid,

            min(date_value) as first_in_session_day_school_year,
            max(date_value) as last_in_session_day_school_year,
        from {{ ref("int_powerschool__calendar_day") }}
        where is_in_session
        group by schoolid, yearid
    ),

    window_calcs as (
        select
            *,

            min(week_start_monday) over (
                partition by schoolid, yearid
            ) as first_day_school_year,
            max(week_start_monday) over (
                partition by schoolid, yearid
            ) as last_week_start_school_year,

            max(school_week_end_date) over (
                partition by schoolid, yearid
            ) as last_day_school_year,

            lead(school_week_start_date) over (
                partition by schoolid, yearid order by week_start_date asc
            ) as school_week_start_date_lead,

            row_number() over (
                partition by schoolid, yearid order by week_start_date asc
            ) as week_number_academic_year,
            row_number() over (
                partition by schoolid, yearid, term order by week_start_date asc
            ) as week_number_term,

        from week_rollup
    ),

    with_in_session as (
        select
            wc.*,

            sy.first_in_session_day_school_year,
            sy.last_in_session_day_school_year,
        from window_calcs as wc
        left join
            school_year_in_session as sy
            on wc.schoolid = sy.schoolid
            and wc.yearid = sy.yearid
    )

select
    *,

    case
        when
            academic_year = {{ var("current_academic_year") }}
            and current_date('{{ var("local_timezone") }}')
            between week_start_monday and week_end_sunday
        then true
        when
            academic_year = {{ var("current_academic_year") }}
            and current_date('{{ var("local_timezone") }}')
            > date_add(last_week_start_school_year, interval 6 day)
            and week_start_monday = last_week_start_school_year
        then true
        else false
    end as is_current_week_mon_sun,

from with_in_session
