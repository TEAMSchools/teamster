with
    daily as (
        select
            ed.student_number,
            ed._dbt_source_project,
            ed.academic_year,
            ed.entrydate,
            ed.calendardate,
            ed.week_start_monday,
            ed.is_in_session_day,

            sch.location_key,

            t.term_key,

            ed.is_enrolled,

            ar.full_year_credit_date,

            -- Post-exit rows keep the calendar's membershipvalue and may meet a
            -- stray attendance row, so every value is gated on is_enrolled here,
            -- not in the join's on (S11).
            if(ed.is_enrolled, ada.att_code, null) as att_code,
            if(ed.is_enrolled, ada.attendancevalue, null) as attendancevalue,
            if(ed.is_enrolled, ada.is_present_weighted, null) as is_present_weighted,
            if(ed.is_enrolled, ada.is_truant, null) as is_truant,
            if(ed.is_enrolled, ada.is_absent, null) as is_absent,
            if(ed.is_enrolled, ada.is_tardy, null) as is_tardy,
            if(ed.is_enrolled, ada.is_ontime, null) as is_ontime,
            if(ed.is_enrolled, ada.is_oss, null) as is_oss,
            if(ed.is_enrolled, ada.is_iss, null) as is_iss,
            if(ed.is_enrolled, ada.is_suspended, null) as is_suspended,
            if(ed.is_enrolled, ada.attendance_category, null) as attendance_category,
            if(ed.is_enrolled, ada.n_absent_running_90, null) as n_absent_running_90,

            if(
                ed.is_enrolled, coalesce(ada.membershipvalue, ed.membershipvalue), 0
            ) as membershipvalue,
        from {{ ref("int_students__enrollment_daily") }} as ed
        -- location_key is projected for fct_student_attendance_enrollment_periods to
        -- key its grain on,
        -- NOT to partition the cumulative windows below.
        inner join
            {{ ref("int_students__schools") }} as sch
            on ed.schoolid = sch.school_number
            and ed._dbt_source_project = sch._dbt_source_project
        -- Keyed on student-day, deliberately without entrydate. The enrollment
        -- spine and the attendance model can date the same stint differently
        -- across the Focus cutover, and int_students__attendance_daily is unique
        -- on student-day, so dropping entrydate from the key costs no fan-out
        -- and loses no rows.
        left join
            {{ ref("int_students__attendance_daily") }} as ada
            on ed.student_number = ada.student_number
            and ed._dbt_source_project = ada._dbt_source_project
            and ed.calendardate = ada.calendardate
        left join
            {{ ref("dim_terms") }} as t
            on ed.schoolid = t.school_id
            and ed.term = t.term_name
            and ed.academic_year = t.academic_year
            and t.`type` = 'RT'
        left join {{ ref("dim_locations") }} as dl on sch.location_key = dl.location_key
        left join {{ ref("dim_regions") }} as dr on dl.region_key = dr.region_key
        left join
            {{ ref("int_finance__ade_rules") }} as ar
            on dr.name = ar.region
            and ed.academic_year = ar.academic_year
    ),

    -- Partitioned per STUDENT, deliberately without location_key: chronic
    -- absence and truancy must not reset when a child changes schools mid-year.
    -- Per-student carry also retires #5103.
    --
    -- Break days contribute zero, so the running total is unchanged across a
    -- weekend or a holiday -- adding zero leaves the value alone, so no
    -- gap-filling is needed.
    --
    -- is_truant is carried rather than summed because it is a status, not an
    -- event: without the carry it would be null on every break day while
    -- ada_tier beside it resolved. The rolling absence count behind the Miami
    -- truancy rule is carried with it, for the same reason.
    running as (
        select
            *,

            sum(
                if(
                    membershipvalue = 1 and attendancevalue is not null,
                    membershipvalue,
                    0
                )
            ) over (
                partition by student_number, _dbt_source_project, academic_year
                order by calendardate asc
                rows between unbounded preceding and current row
            ) as n_membership_days_ytd,

            sum(
                if(
                    membershipvalue = 1 and attendancevalue is not null,
                    attendancevalue,
                    0
                )
            ) over (
                partition by student_number, _dbt_source_project, academic_year
                order by calendardate asc
                rows between unbounded preceding and current row
            ) as n_present_days_ytd,

            last_value(is_truant ignore nulls) over (
                partition by student_number, _dbt_source_project, academic_year
                order by calendardate asc
                rows between unbounded preceding and current row
            ) as is_truant_carried,

            last_value(n_absent_running_90 ignore nulls) over (
                partition by student_number, _dbt_source_project, academic_year
                order by calendardate asc
                rows between unbounded preceding and current row
            ) as n_absent_running_90_carried,

            -- The credit follows the student across stints within a region and
            -- year, so it partitions by student rather than by stint.
            logical_or(is_enrolled and calendardate = full_year_credit_date) over (
                partition by student_number, _dbt_source_project, academic_year
                order by calendardate asc
                rows between unbounded preceding and current row
            ) as has_full_year_credit,
        from daily
    ),

    -- ada_tier must be a real column of a prior CTE before is_chronically_absent
    -- can be derived from it -- a select cannot reference its own alias. This is
    -- the only place in the project where the tier ladder is expressed;
    -- fct_student_attendance_enrollment_periods reads these columns rather than
    -- recomputing them.
    tiered as (
        select
            *,

            -- n_membership_days_ytd = 0 guard is load-bearing: without it,
            -- 0 >= 0 makes a zero-membership enrollment Tier 3.
            case
                when n_membership_days_ytd = 0
                then null
                when n_present_days_ytd * 100 >= n_membership_days_ytd * 95
                then 'Tier 1'
                when n_present_days_ytd * 10 > n_membership_days_ytd * 9
                then 'Tier 2'
                when n_present_days_ytd * 10 >= n_membership_days_ytd * 8
                then 'Tier 3'
                else 'Tier 4'
            end as ada_tier,
        from running
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "student_number",
                "_dbt_source_project",
                "calendardate",
            ]
        )
    }} as student_day_key,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "student_number",
                "_dbt_source_project",
                "academic_year",
                "entrydate",
            ]
        )
    }} as student_enrollment_key,

    calendardate as date_key,
    location_key,
    academic_year,
    week_start_monday,
    is_in_session_day,

    term_key,

    att_code as attendance_code,

    attendancevalue as attendance_value,
    is_present_weighted as present_weight,

    -- Gated on the cumulative count, not just carried. is_truant arrives from
    -- the attendance row and survives a null attendance_value, a break day and
    -- a pre-AY2021 membership_value = 0 row -- so without this gate it
    -- published a truancy verdict on 246,583 rows that carry no ada_tier at
    -- all, 105,679 of them reading truant. A day we could not measure
    -- attendance for cannot support either verdict (#4744), so the two now
    -- resolve over exactly the same rows and one denominator serves both.
    if(is_enrolled and n_membership_days_ytd > 0, is_truant_carried, null) as is_truant,
    if(
        is_enrolled and n_membership_days_ytd > 0, n_absent_running_90_carried, null
    ) as n_absent_days_rolling_90,

    -- Null after exit: the cumulative position belongs to the enrolled days.
    if(is_enrolled, n_membership_days_ytd, null) as n_membership_days_ytd,
    if(is_enrolled, n_present_days_ytd, null) as n_present_days_ytd,
    if(is_enrolled, ada_tier, null) as ada_tier,

    -- Null, not 'Present', when no attendance row joined. A carried break day
    -- and a session day with an unrecorded register both land here, and both
    -- mean unknown rather than present.
    attendance_category,

    membershipvalue as membership_value,

    if(is_enrolled, ada_tier in ('Tier 3', 'Tier 4'), null) as is_chronically_absent,

    is_enrolled,

    coalesce(not is_enrolled and has_full_year_credit, false) as is_full_year_credited,

    cast(is_absent as int64) as is_absent,
    cast(is_tardy as int64) as is_tardy,
    cast(is_ontime as int64) as is_ontime,
    cast(is_oss as int64) as is_oss,
    cast(is_iss as int64) as is_iss,
    cast(is_suspended as int64) as is_suspended,
from tiered
