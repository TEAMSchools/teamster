with
    calendar_days as (
        select
            sc.location_key,
            sc.date_key,

            dd.academic_year,

            r.`name` as region_name,

            ru.full_year_credit_date,

            t.end_date as survey_3_end_date,

            date_trunc(sc.date_key, month) as month_start_date,

            -- Paterson's own history is too short; finance's method pools New Jersey
            if(r.`name` = 'Paterson', 'New Jersey', r.`name`) as rate_series,

            -- Miami is the one region not funded by ADE
            r.`name` != 'Miami' as is_funded_by_ade,

            sc.date_key <= ru.full_year_credit_date
            or ru.full_year_credit_date is null as is_on_or_before_credit_date,

            sc.date_key <= t.end_date as is_on_or_before_survey_3,
        from {{ ref("dim_school_calendars") }} as sc
        inner join
            {{ ref("dim_dates") }} as dd
            on sc.date_key = dd.date_key
            -- rate history: the 3 years before the 5-year trend window
            and dd.academic_year >= {{ var("current_academic_year") }} - 7
            -- July is never a school month; past calendars count summer days
            and dd.month_number != 7
        inner join {{ ref("dim_locations") }} as l on sc.location_key = l.location_key
        inner join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
        left join
            {{ ref("int_finance__ade_rules") }} as ru
            on r.`name` = ru.region
            and dd.academic_year = ru.academic_year
        left join
            {{ ref("dim_terms") }} as t
            on dd.academic_year = t.academic_year
            and t.`type` = 'FTE'
            and t.term_name = 'FTE3'
        where sc.is_in_session
    ),

    daily_headcounts as (
        select cd.location_key, cd.date_key, countif(sae.is_enrolled) as headcount,
        from calendar_days as cd
        inner join
            {{ ref("fct_student_attendance_enrollment_daily") }} as sae
            on cd.location_key = sae.location_key
            and cd.date_key = sae.date_key
        group by cd.location_key, cd.date_key
    ),

    calendar_day_headcounts as (
        select
            cd.*,

            coalesce(dh.headcount, 0) as headcount,

            min(if(dh.headcount > 0, cd.date_key, null)) over (
                partition by cd.location_key, cd.academic_year
            ) as first_enrolled_date,

            max(if(dh.headcount > 0, cd.date_key, null)) over (
                partition by cd.location_key, cd.academic_year
            ) as last_enrolled_date,
        from calendar_days as cd
        left join
            daily_headcounts as dh
            on cd.location_key = dh.location_key
            and cd.date_key = dh.date_key
    ),

    calendar_day_flags as (
        select
            *,

            -- some calendars hold school days before any student enrolls or after
            -- every student has exited; days still to come have no enrollment yet
            -- and stay
            date_key between first_enrolled_date and last_enrolled_date
            or date_key > current_date('{{ var("local_timezone") }}') as is_school_day,
        from calendar_day_headcounts
    ),

    school_days as (
        select
            location_key,
            date_key,
            academic_year,
            region_name,
            full_year_credit_date,
            survey_3_end_date,
            month_start_date,
            rate_series,
            is_funded_by_ade,
            is_on_or_before_credit_date,
            is_on_or_before_survey_3,
            headcount,

            row_number() over (
                partition by location_key, academic_year order by date_key asc
            ) as school_day_number,

            count(*) over (
                partition by location_key, academic_year
            ) as n_school_days_in_year,

            coalesce(
                lead(date_key) over (
                    partition by location_key, academic_year order by date_key asc
                ),
                '9999-12-31'
            ) as next_school_date,
        from calendar_day_flags
        where is_school_day
    ),

    school_months as (
        select
            location_key,
            academic_year,
            region_name,
            rate_series,
            is_funded_by_ade,
            month_start_date,

            min(school_day_number) as first_day_number,
            max(school_day_number) as last_day_number,
            max(date_key) as last_school_date,
            count(*) as n_school_days_in_month,
        from school_days
        group by
            location_key,
            academic_year,
            region_name,
            rate_series,
            is_funded_by_ade,
            month_start_date
    ),

    school_year_cutoffs as (
        select
            location_key,
            academic_year,
            survey_3_end_date,

            countif(is_on_or_before_credit_date) as credit_cutoff_day_number,

            if(
                survey_3_end_date is not null, countif(is_on_or_before_survey_3), null
            ) as survey_3_cutoff_day_number,
        from school_days
        group by location_key, academic_year, survey_3_end_date
    ),

    school_month_ends as (
        select
            sm.location_key,
            sm.academic_year,
            sm.region_name,
            sm.rate_series,
            sm.is_funded_by_ade,
            sm.month_start_date,
            sm.last_school_date,

            sdh.headcount as month_end_headcount,

            date_sub(
                sm.month_start_date, interval 1 month
            ) as prior_calendar_month_start,

            lag(sm.month_start_date) over (
                partition by sm.location_key, sm.academic_year
                order by sm.month_start_date asc
            ) as prior_school_month_start,

            lag(sdh.headcount) over (
                partition by sm.location_key, sm.academic_year
                order by sm.month_start_date asc
            ) as prior_month_end_headcount,
        from school_months as sm
        inner join
            school_days as sdh
            on sm.location_key = sdh.location_key
            and sm.last_school_date = sdh.date_key
    ),

    region_months as (
        select
            region_name,
            academic_year,
            rate_series,
            is_funded_by_ade,
            month_start_date,

            max(last_school_date) as month_end_school_date,

            -- a school joins the count from its second school month, so both
            -- months sum over the same schools
            sum(
                if(
                    prior_school_month_start = prior_calendar_month_start,
                    month_end_headcount,
                    null
                )
            ) as month_end_headcount,

            sum(
                if(
                    prior_school_month_start = prior_calendar_month_start,
                    prior_month_end_headcount,
                    null
                )
            ) as prior_month_end_headcount,
        from school_month_ends
        group by
            region_name, academic_year, rate_series, is_funded_by_ade, month_start_date
    ),

    region_month_rates as (
        select
            region_name,
            academic_year,
            rate_series,
            is_funded_by_ade,
            month_start_date,
            month_end_school_date,
            month_end_headcount,
            prior_month_end_headcount,

            month_end_headcount - prior_month_end_headcount as net_change,

            extract(month from month_start_date) as month_number,

            safe_divide(
                month_end_headcount - prior_month_end_headcount,
                prior_month_end_headcount
            ) as net_change_rate,
        from region_months
    ),

    series_rates as (
        select
            region_name as rate_series,
            academic_year,
            month_start_date,
            month_number,
            month_end_school_date,
            net_change_rate,
        from region_month_rates

        union all

        select
            'New Jersey' as rate_series,
            academic_year,
            month_start_date,
            month_number,

            max(month_end_school_date) as month_end_school_date,

            safe_divide(
                sum(net_change), sum(prior_month_end_headcount)
            ) as net_change_rate,
        from region_month_rates
        where is_funded_by_ade
        group by academic_year, month_start_date, month_number
    ),

    three_year_rates as (
        select
            rm.region_name,
            rm.academic_year,
            rm.month_start_date,

            avg(sr.net_change_rate) as three_year_average_rate,
        from region_month_rates as rm
        inner join
            series_rates as sr
            on rm.rate_series = sr.rate_series
            and rm.month_number = sr.month_number
            and rm.academic_year - 3 <= sr.academic_year
            and rm.academic_year - 1 >= sr.academic_year
        group by rm.region_name, rm.academic_year, rm.month_start_date
    ),

    as_of_dates as (
        select
            region_name,
            academic_year,
            rate_series,
            is_funded_by_ade,
            survey_3_end_date,
            date_key as as_of_date,

            count(*) as n_schools_in_session,

            date_trunc(date_key, month) as as_of_month_start,

            date_key < date(academic_year + 1, 1, 1) as is_before_january,

            date_key <= survey_3_end_date as is_on_or_before_survey_3,
        from school_days
        where
            -- 5-year trend window: the current academic year and the 4 before it
            academic_year >= {{ var("current_academic_year") }} - 4
            and date_key <= current_date('{{ var("local_timezone") }}')
        group by
            region_name,
            academic_year,
            rate_series,
            is_funded_by_ade,
            survey_3_end_date,
            date_key
    ),

    as_of_complete_rates as (
        select
            ad.region_name,
            ad.as_of_date,

            sr.net_change_rate,

            row_number() over (
                partition by ad.region_name, ad.as_of_date
                order by sr.month_start_date desc
            ) as rn_month_newest,
        from as_of_dates as ad
        inner join
            series_rates as sr
            on ad.rate_series = sr.rate_series
            and ad.academic_year = sr.academic_year
            and ad.as_of_date >= sr.month_end_school_date
            and sr.net_change_rate is not null
    ),

    last_three_rates as (
        select region_name, as_of_date, avg(net_change_rate) as last_three_rate,
        from as_of_complete_rates
        where rn_month_newest <= 3
        group by region_name, as_of_date
    ),

    -- each school's latest school day on or before the as-of date; a school with
    -- no school day yet drops out
    school_as_of as (
        select
            ad.region_name,
            ad.as_of_date,
            ad.as_of_month_start,

            sdh.location_key,
            sdh.academic_year,
            sdh.school_day_number as as_of_day_number,
            sdh.n_school_days_in_year,
            sdh.headcount,
        from as_of_dates as ad
        inner join
            school_days as sdh
            on ad.region_name = sdh.region_name
            and ad.academic_year = sdh.academic_year
            and ad.as_of_date >= sdh.date_key
            and ad.as_of_date < sdh.next_school_date
    ),

    region_as_of_headcounts as (
        select region_name, as_of_date, sum(headcount) as headcount_on_as_of_date,
        from school_as_of
        group by region_name, as_of_date
    ),

    school_month_bounds as (
        select
            sa.region_name,
            sa.as_of_date,
            sa.location_key,
            sa.n_school_days_in_year,
            sa.headcount,

            sm.month_start_date,
            sm.n_school_days_in_month,

            greatest(
                sm.first_day_number, sa.as_of_day_number + 1
            ) as first_counted_day_number,

            least(
                sm.last_day_number, yc.credit_cutoff_day_number
            ) as last_credit_day_number,

            least(
                sm.last_day_number, yc.survey_3_cutoff_day_number
            ) as last_survey_3_day_number,
        from school_as_of as sa
        inner join
            school_months as sm
            on sa.location_key = sm.location_key
            and sa.academic_year = sm.academic_year
            and sa.as_of_month_start <= sm.month_start_date
        inner join
            school_year_cutoffs as yc
            on sa.location_key = yc.location_key
            and sa.academic_year = yc.academic_year
    ),

    school_month_counts as (
        select
            region_name,
            as_of_date,
            location_key,
            n_school_days_in_year,
            headcount,
            month_start_date,
            n_school_days_in_month,
            first_counted_day_number,

            greatest(
                last_credit_day_number - first_counted_day_number + 1, 0
            ) as n_credit_days_counted,

            greatest(
                last_survey_3_day_number - first_counted_day_number + 1, 0
            ) as n_survey_3_days_counted,
        from school_month_bounds
    ),

    school_month_middles as (
        select
            region_name,
            as_of_date,
            location_key,
            n_school_days_in_year,
            headcount,
            month_start_date,
            n_credit_days_counted,

            n_credit_days_counted / n_school_days_in_month as credit_share,

            n_survey_3_days_counted / n_school_days_in_month as survey_3_share,

            first_counted_day_number
            + div(n_credit_days_counted + 1, 2)
            - 1 as middle_day_number,
        from school_month_counts
    ),

    school_month_shares as (
        select
            region_name,
            as_of_date,
            month_start_date,
            headcount,
            credit_share,
            survey_3_share,

            if(
                n_credit_days_counted = 0,
                0,
                (n_school_days_in_year - middle_day_number) / n_school_days_in_year
            ) as year_left_weight,
        from school_month_middles
    ),

    region_month_shares as (
        select
            region_name,
            as_of_date,
            month_start_date,

            sum(headcount * credit_share) as headcount_share,

            sum(
                headcount * credit_share * year_left_weight
            ) as weighted_headcount_share,

            sum(headcount * survey_3_share) as survey_3_headcount_share,
        from school_month_shares
        group by region_name, as_of_date, month_start_date
    ),

    month_rows as (
        select
            ad.academic_year,
            ad.as_of_date,
            ad.region_name,
            ad.is_funded_by_ade,
            ad.is_before_january,
            ad.is_on_or_before_survey_3,

            rm.month_start_date,
            rm.month_end_school_date,
            rm.month_end_headcount,
            rm.prior_month_end_headcount,
            rm.net_change,
            rm.net_change_rate,

            ty.three_year_average_rate,

            l3.last_three_rate,

            rh.headcount_on_as_of_date,

            rs.headcount_share,
            rs.weighted_headcount_share,
            rs.survey_3_headcount_share,

            rm.month_end_school_date <= ad.as_of_date as is_month_complete,
        from as_of_dates as ad
        inner join
            region_month_rates as rm
            on ad.region_name = rm.region_name
            and ad.academic_year = rm.academic_year
        left join
            three_year_rates as ty
            on rm.region_name = ty.region_name
            and rm.academic_year = ty.academic_year
            and rm.month_start_date = ty.month_start_date
        left join
            last_three_rates as l3
            on ad.region_name = l3.region_name
            and ad.as_of_date = l3.as_of_date
        left join
            region_as_of_headcounts as rh
            on ad.region_name = rh.region_name
            and ad.as_of_date = rh.as_of_date
        left join
            region_month_shares as rs
            on ad.region_name = rs.region_name
            and ad.as_of_date = rs.as_of_date
            and rm.month_start_date = rs.month_start_date
    ),

    month_rates_used as (
        select
            academic_year,
            as_of_date,
            region_name,
            is_funded_by_ade,
            is_on_or_before_survey_3,
            month_start_date,
            month_end_school_date,
            is_month_complete,
            month_end_headcount,
            prior_month_end_headcount,
            net_change,
            net_change_rate,
            three_year_average_rate,
            headcount_on_as_of_date,
            headcount_share,
            weighted_headcount_share,
            survey_3_headcount_share,

            case
                when is_month_complete
                then null
                when is_before_january
                then three_year_average_rate
                else last_three_rate
            end as rate_used,
        from month_rows
    ),

    month_expectations as (
        select
            academic_year,
            as_of_date,
            region_name,
            is_funded_by_ade,
            is_on_or_before_survey_3,
            month_start_date,
            month_end_school_date,
            is_month_complete,
            month_end_headcount,
            prior_month_end_headcount,
            net_change,
            net_change_rate,
            three_year_average_rate,
            rate_used,
            headcount_on_as_of_date,

            -- adding 0 turns the negative zero of a negative rate times a zero
            -- share into 0
            rate_used * headcount_share + 0 as expected_change,

            if(
                is_funded_by_ade,
                safe_divide(weighted_headcount_share, headcount_share),
                null
            ) as ade_weight,

            if(
                is_funded_by_ade, rate_used * weighted_headcount_share + 0, null
            ) as expected_ade_change,

            if(
                is_funded_by_ade, null, rate_used * survey_3_headcount_share + 0
            ) as expected_change_to_survey_3,
        from month_rates_used
    ),

    region_expectations as (
        select
            *,

            sum(expected_change) over (
                partition by region_name, as_of_date
            ) as expected_change_to_year_end,

            sum(expected_change_to_survey_3) over (
                partition by region_name, as_of_date
            ) as expected_change_through_survey_3,
        from month_expectations
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            ["region_name", "as_of_date", "month_start_date"]
        )
    }} as enrollment_attrition_key,

    academic_year,
    as_of_date,
    region_name,
    month_start_date,
    month_end_school_date,
    is_month_complete,
    three_year_average_rate,
    rate_used,
    headcount_on_as_of_date,
    expected_change,
    ade_weight,
    expected_ade_change,
    expected_change_to_survey_3,

    if(is_month_complete, month_end_headcount, null) as month_end_headcount,

    if(is_month_complete, prior_month_end_headcount, null) as prior_month_end_headcount,

    if(is_month_complete, net_change, null) as net_change,

    if(is_month_complete, net_change_rate, null) as net_change_rate,

    if(
        not is_funded_by_ade and is_on_or_before_survey_3,
        headcount_on_as_of_date + coalesce(expected_change_through_survey_3, 0),
        null
    ) as projected_enrollment_survey_3,

    if(
        is_funded_by_ade,
        null,
        headcount_on_as_of_date + coalesce(expected_change_to_year_end, 0)
    ) as projected_enrollment_year_end,
from region_expectations
