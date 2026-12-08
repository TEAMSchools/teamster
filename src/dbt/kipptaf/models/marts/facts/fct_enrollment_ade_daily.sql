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

    -- kept apart from the status join so student_region_days reads the stints
    -- without expanding the status dimension a second time
    scoped_stints as (
        select
            se.student_enrollment_key,
            se.student_key,
            se.location_key,
            se.entry_date_key,
            se.last_enrolled_date_key,
            se.academic_year,
            se.grade_level,
            se.resident_district_code,

            dl.region_key,
        from {{ ref("dim_student_enrollments") }} as se
        left join {{ ref("dim_locations") }} as dl on se.location_key = dl.location_key
        -- 99 marks a New Jersey graduate placeholder, not an enrollment
        where
            se.grade_level != 99
            -- 5-year trend window: the current academic year and the 4 before it
            and se.academic_year >= {{ var("current_academic_year") }} - 4
    ),

    stints as (
        select
            ss.student_enrollment_key,
            ss.student_key,
            ss.location_key,
            ss.entry_date_key,
            ss.academic_year,
            ss.grade_level,
            ss.resident_district_code,
            ss.region_key,

            ses.is_self_contained,
            ses.special_education_code,
            ses.is_ell,
            ses.is_504,
            ses.is_out_of_district,
            ses.meal_eligibility,

            ar.rounding_rule,

            coalesce(ss.last_enrolled_date_key, '9999-12-31') as last_enrolled_bound,

            if(
                ar.self_contained_handling = 'broken_out',
                coalesce(ses.is_self_contained, false),
                false
            ) as is_target_self_contained,

            ar.full_year_credit_date is not null
            and ar.full_year_credit_date >= ss.entry_date_key
            and ar.full_year_credit_date
            <= coalesce(ss.last_enrolled_date_key, '9999-12-31') as is_full_year_credit,
        from scoped_stints as ss
        left join {{ ref("dim_regions") }} as dr on ss.region_key = dr.region_key
        left join
            {{ ref("dim_student_enrollment_status") }} as ses
            on ss.student_enrollment_key = ses.student_enrollment_key
        left join
            {{ ref("int_finance__ade_rules") }} as ar
            on ss.academic_year = ar.academic_year
            and dr.`name` = ar.region
    ),

    -- every calendar day a student holds a stint in a region, break days included,
    -- so a stint at a school out of session on a date still counts
    student_region_days as (
        select ss.student_key, ss.region_key, sae.date_key,
        from {{ ref("fct_student_attendance_enrollment_daily") }} as sae
        inner join
            scoped_stints as ss
            on sae.student_enrollment_key = ss.student_enrollment_key
    ),

    stint_days as (
        select
            st.student_enrollment_key,
            st.location_key,
            st.academic_year,
            st.grade_level,
            st.is_out_of_district,
            st.resident_district_code,
            st.is_self_contained,
            st.special_education_code,
            st.is_ell,
            st.is_504,
            st.meal_eligibility,
            st.rounding_rule,
            st.is_target_self_contained,

            sd.date_key,
            sd.school_day_number,
            sd.n_school_days_in_year,
            sd.next_school_date,

            -- numeric, not float64, so round() below is exact and rounds a half
            -- away from zero
            cast(sae.membership_value as numeric) as membership_value,

            sae.student_enrollment_key is not null as is_enrolled,

            st.is_full_year_credit
            and sd.date_key > st.last_enrolled_bound as is_past_credited_exit,

            -- the full-year credit belongs to the student, so another stint in
            -- the same region pauses it
            srd.date_key is not null as is_student_enrolled_in_region,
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
        left join
            student_region_days as srd
            on st.student_key = srd.student_key
            and st.region_key = srd.region_key
            and sd.date_key = srd.date_key
    ),

    stint_days_credited as (
        select
            *,

            is_past_credited_exit
            and not is_student_enrolled_in_region as is_credited_after_exit,
        from stint_days
    ),

    stint_days_membership as (
        select
            *,

            is_enrolled or is_credited_after_exit as is_counted_to_year_end,

            case
                when is_enrolled
                then membership_value
                when is_credited_after_exit
                then 1
                else 0
            end as credited_membership,
        from stint_days_credited
    ),

    stint_days_running as (
        select
            *,

            sum(credited_membership) over (
                partition by student_enrollment_key
                order by date_key asc
                rows between unbounded preceding and current row
            ) as membership_days_to_date,
        from stint_days_membership
    ),

    stint_days_ade as (
        select
            *,

            membership_days_to_date / school_day_number as ade_so_far,

            (
                membership_days_to_date + if(
                    is_counted_to_year_end, n_school_days_in_year - school_day_number, 0
                )
            )
            / n_school_days_in_year as projected_ade,
        from stint_days_running
    ),

    stint_days_rounded as (
        select *, round(projected_ade, 1) as projected_ade_rounded, from stint_days_ade
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "academic_year",
                "date_key",
                "location_key",
                "grade_level",
                "is_self_contained",
                "special_education_code",
                "is_ell",
                "meal_eligibility",
                "is_out_of_district",
                "resident_district_code",
            ]
        )
    }} as enrollment_ade_daily_key,

    academic_year,
    date_key,
    location_key,
    grade_level,
    is_self_contained,
    special_education_code,
    is_ell,
    meal_eligibility,
    is_out_of_district,
    resident_district_code,
    is_target_self_contained,
    rounding_rule,
    next_school_date,

    current_timestamp() as built_timestamp,

    countif(is_enrolled) as n_students_enrolled,
    countif(is_enrolled and is_504) as n_students_504_enrolled,

    sum(credited_membership) as daily_membership,
    sum(membership_days_to_date) as membership_days_to_date,
    sum(ade_so_far) as ade_so_far,
    sum(projected_ade) as projected_ade,
    sum(projected_ade_rounded) as projected_ade_rounded,
    sum(
        if(rounding_rule = 'nearest_tenth', projected_ade_rounded, projected_ade)
    ) as official_projected_ade,
from stint_days_rounded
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
    resident_district_code,
    is_target_self_contained,
    rounding_rule,
    next_school_date
