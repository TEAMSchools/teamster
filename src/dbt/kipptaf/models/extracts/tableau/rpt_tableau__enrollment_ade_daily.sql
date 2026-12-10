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
        where sc.is_in_session
    ),

    stints as (
        select
            se.student_enrollment_key,
            se.location_key,
            se.entry_date_key,
            se.academic_year,
            se.grade_level,
            se.resident_district,

            ses.is_self_contained,
            ses.special_education_code,
            ses.is_ell,
            ses.is_504,
            ses.meal_eligibility,
            ses.is_out_of_district,

            if(
                ar.self_contained_handling = 'broken_out',
                coalesce(ses.is_self_contained, false),
                false
            ) as is_target_self_contained,
        from {{ ref("dim_student_enrollments") }} as se
        left join {{ ref("dim_locations") }} as dl on se.location_key = dl.location_key
        left join {{ ref("dim_regions") }} as dr on dl.region_key = dr.region_key
        left join
            {{ ref("dim_student_enrollment_status") }} as ses
            on se.student_enrollment_key = ses.student_enrollment_key
        left join
            {{ ref("int_finance__ade_rules") }} as ar
            on se.academic_year = ar.academic_year
            and dr.`name` = ar.region
        -- 99 marks a New Jersey graduate placeholder, not an enrollment
        where
            se.grade_level != 99
            -- 5-year trend window: the current academic year and the 4 before it
            and se.academic_year >= {{ var("current_academic_year") }} - 4
    ),

    -- every school day from the stint's entry through today, so a stint's
    -- membership days stay in its school's totals after its daily rows end
    stint_days as (
        select
            st.location_key,
            st.academic_year,
            st.grade_level,
            st.is_self_contained,
            st.special_education_code,
            st.is_ell,
            st.is_504,
            st.meal_eligibility,
            st.is_out_of_district,
            st.resident_district,
            st.is_target_self_contained,

            sd.date_key,
            sd.school_day_number,
            sd.n_school_days_in_year,
            sd.next_school_date,

            coalesce(sae.is_enrolled, false) as is_enrolled,
            coalesce(sae.is_full_year_credited, false) as is_full_year_credited,
            coalesce(sae.membership_value, 0) as membership_value,
        from stints as st
        inner join
            school_days as sd
            on st.location_key = sd.location_key
            and st.academic_year = sd.academic_year
            and st.entry_date_key <= sd.date_key
            and sd.date_key <= current_date('{{ var("local_timezone") }}')
        left join
            {{ ref("fct_student_attendance_enrollment_daily") }} as sae
            on st.student_enrollment_key = sae.student_enrollment_key
            and sd.date_key = sae.date_key
    ),

    group_days as (
        select
            academic_year,
            date_key,
            location_key,
            grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district,
            is_target_self_contained,
            school_day_number,
            n_school_days_in_year,
            next_school_date,

            countif(is_enrolled) as n_students_enrolled,
            countif(is_enrolled and is_504) as n_students_504_enrolled,
            countif(is_enrolled or is_full_year_credited) as n_stints_to_year_end,

            -- membership_value is 0 after exit, so a credited day adds exactly 1
            sum(membership_value) + countif(is_full_year_credited) as daily_membership,
        from stint_days
        group by
            academic_year,
            date_key,
            location_key,
            grade_level,
            is_self_contained,
            special_education_code,
            is_ell,
            meal_eligibility,
            is_out_of_district,
            resident_district,
            is_target_self_contained,
            school_day_number,
            n_school_days_in_year,
            next_school_date
    ),

    group_days_running as (
        select
            *,

            sum(daily_membership) over (
                partition by
                    academic_year,
                    location_key,
                    grade_level,
                    is_self_contained,
                    special_education_code,
                    is_ell,
                    meal_eligibility,
                    is_out_of_district,
                    resident_district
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
    gd.is_target_self_contained,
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
from group_days_running as gd
left join {{ ref("dim_locations") }} as l on gd.location_key = l.location_key
left join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
left join
    {{ ref("int_finance__ade_rules") }} as ru
    on r.`name` = ru.region
    and gd.academic_year = ru.academic_year
