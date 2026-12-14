with
    school_days as (
        select
            sc.date_key,
            sc.location_key,

            dd.academic_year,

            row_number() over (
                partition by sc.location_key, dd.academic_year order by sc.date_key asc
            ) as school_day_number,

            count(*) over (
                partition by sc.location_key, dd.academic_year
            ) as n_school_days_in_year,

            coalesce(
                lead(sc.date_key) over (
                    partition by sc.location_key order by sc.date_key asc
                ),
                '9999-12-31'
            ) as next_school_date,
        from {{ ref("dim_school_calendars") }} as sc
        inner join
            {{ ref("dim_dates") }} as dd
            on sc.date_key = dd.date_key
            -- 5-year trend window: the current academic year and the 4 before it
            and dd.academic_year >= {{ var("current_academic_year") }} - 4
            -- July is never a school month; past calendars count summer days
            and dd.month_number != 7
        where sc.is_in_session
    ),

    stint_groups as (
        select
            se.student_enrollment_key,
            se.location_key,
            se.academic_year,
            se.grade_level,
            se.resident_district,
            se.is_self_contained,
            se.is_504,
            se.is_out_of_district,

            ses.special_education_code,
            ses.is_ell,
            ses.meal_eligibility,

            {{
                dbt_utils.generate_surrogate_key(
                    [
                        "se.academic_year",
                        "se.location_key",
                        "se.grade_level",
                        "se.is_self_contained",
                        "ses.special_education_code",
                        "ses.is_ell",
                        "ses.meal_eligibility",
                        "se.is_out_of_district",
                        "se.resident_district",
                    ]
                )
            }} as ade_group_key,
        from {{ ref("dim_student_enrollments") }} as se
        left join
            {{ ref("dim_student_enrollment_status") }} as ses
            on se.student_enrollment_key = ses.student_enrollment_key
        where
            se.has_enrolled_day
            -- 5-year trend window: the current academic year and the 4 before it
            and se.academic_year >= {{ var("current_academic_year") }} - 4
    ),

    group_day_totals as (
        select
            sg.ade_group_key,
            sg.academic_year,
            sg.location_key,
            sg.grade_level,
            sg.is_self_contained,
            sg.special_education_code,
            sg.is_ell,
            sg.meal_eligibility,
            sg.is_out_of_district,
            sg.resident_district,

            sae.date_key,

            countif(sae.is_enrolled) as n_students_enrolled,
            countif(sae.is_enrolled and sg.is_504) as n_students_504_enrolled,
            countif(
                sae.is_enrolled or sae.is_full_year_credited
            ) as n_stints_to_year_end,

            -- membership_value is 0 after exit, so a credited day adds exactly 1
            sum(sae.membership_value)
            + countif(sae.is_full_year_credited) as daily_membership,
        from stint_groups as sg
        inner join
            {{ ref("fct_student_attendance_enrollment_daily") }} as sae
            on sg.student_enrollment_key = sae.student_enrollment_key
            and sae.is_in_session_day
        group by
            sg.ade_group_key,
            sg.academic_year,
            sg.location_key,
            sg.grade_level,
            sg.is_self_contained,
            sg.special_education_code,
            sg.is_ell,
            sg.meal_eligibility,
            sg.is_out_of_district,
            sg.resident_district,
            sae.date_key
    ),

    -- the days ride along as an array so the stint inputs, which expand a long
    -- view chain, are read once; a second read is too complex to plan
    ade_groups as (
        select
            ade_group_key,
            academic_year,
            location_key,
            grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district,

            array_agg(
                struct(
                    date_key,
                    n_students_enrolled,
                    n_students_504_enrolled,
                    n_stints_to_year_end,
                    daily_membership
                )
            ) as day_totals,
        from group_day_totals
        group by
            ade_group_key,
            academic_year,
            location_key,
            grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district
    ),

    -- every school day of the year through today, so a group's running total
    -- carries forward on days when none of its students are counted
    group_days as (
        select
            ag.ade_group_key,
            ag.academic_year,
            ag.location_key,
            ag.grade_level,
            ag.is_self_contained,
            ag.special_education_code,
            ag.is_ell,
            ag.meal_eligibility,
            ag.is_out_of_district,
            ag.resident_district,

            sd.date_key,
            sd.school_day_number,
            sd.n_school_days_in_year,
            sd.next_school_date,

            coalesce(dt.n_students_enrolled, 0) as n_students_enrolled,
            coalesce(dt.n_students_504_enrolled, 0) as n_students_504_enrolled,
            coalesce(dt.n_stints_to_year_end, 0) as n_stints_to_year_end,
            coalesce(dt.daily_membership, 0) as daily_membership,
        from ade_groups as ag
        inner join
            school_days as sd
            on ag.location_key = sd.location_key
            and ag.academic_year = sd.academic_year
            and sd.date_key <= current_date('{{ var("local_timezone") }}')
        left join unnest(ag.day_totals) as dt on sd.date_key = dt.date_key
    ),

    group_days_running as (
        select
            *,

            sum(daily_membership) over (
                partition by ade_group_key
                order by date_key asc
                rows between unbounded preceding and current row
            ) as membership_days_to_date,
        from group_days
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "gd.academic_year",
                "gd.date_key",
                "gd.location_key",
                "gd.grade_level",
                "gd.is_self_contained",
                "gd.special_education_code",
                "gd.is_ell",
                "gd.meal_eligibility",
                "gd.is_out_of_district",
                "gd.resident_district",
            ]
        )
    }} as enrollment_ade_daily_key,

    gd.location_key,
    gd.academic_year,
    gd.date_key,
    gd.grade_level,
    gd.is_self_contained,
    gd.special_education_code,
    gd.is_ell,
    gd.meal_eligibility,
    gd.is_out_of_district,
    gd.resident_district,
    gd.next_school_date,
    gd.n_students_enrolled,
    gd.n_students_504_enrolled,
    gd.daily_membership,
    gd.membership_days_to_date,

    l.`name` as school_name,
    l.abbreviation as school_abbreviation,

    r.`name` as region_name,

    ru.notes as ade_rule_notes,

    gd.membership_days_to_date / gd.school_day_number as ade_so_far,

    -- each stint enrolled or credited today is assumed to stay to year end
    (
        gd.membership_days_to_date
        + gd.n_stints_to_year_end * (gd.n_school_days_in_year - gd.school_day_number)
    )
    / gd.n_school_days_in_year as projected_ade,

    (gd.n_school_days_in_year - gd.school_day_number)
    / gd.n_school_days_in_year as school_days_left_share,

    if(
        ru.self_contained_handling = 'broken_out',
        coalesce(gd.is_self_contained, false),
        false
    ) as is_target_self_contained,
from group_days_running as gd
left join {{ ref("dim_locations") }} as l on gd.location_key = l.location_key
left join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
left join
    {{ ref("int_finance__ade_rules") }} as ru
    on r.`name` = ru.region
    and gd.academic_year = ru.academic_year
