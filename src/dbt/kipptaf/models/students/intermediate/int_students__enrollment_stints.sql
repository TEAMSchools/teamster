with
    union_relations as (
        {{
            dbt_utils.union_relations(
                relations=[
                    source(
                        "kippnewark_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                    source(
                        "kippcamden_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                    source(
                        "kipppaterson_powerschool",
                        "base_powerschool__student_enrollments",
                    ),
                ]
            )
        }}
    ),

    -- The roster has first_day_of_school but no year-end date.
    -- int_students__calendar_week remaps Focus's internal school id to the
    -- network school number, which is the id ps_schoolid carries; school
    -- numbers are network-unique, so no region filter is needed here.
    focus_school_year_end as (
        select
            academic_year, schoolid, max(last_day_school_year) as last_day_school_year,
        from {{ ref("int_students__calendar_week") }}
        group by academic_year, schoolid
    ),

    -- One row per Miami student per year, carrying the prior year's grade so
    -- boy_status and is_retained_year reproduce the PowerSchool derivation.
    -- rn_year = 1 picks the primary stint, matching the year grain PowerSchool
    -- computes these over.
    focus_year_grain as (
        select
            network_student_number,
            academic_year,
            grade_level,

            lag(grade_level) over (
                partition by network_student_number order by academic_year asc
            ) as grade_level_prev,

            lag(academic_year) over (
                partition by network_student_number order by academic_year asc
            ) as academic_year_prev,
        from {{ ref("int_focus__student_enrollment_roster") }}
        where rn_year = 1
    ),

    -- Focus's stand-in for PowerSchool's "Out of District" special-program
    -- row (#5041). custom_863, the IDEA educational environment, is the only
    -- Focus field recording a placement at another institution, and its age
    -- 6-21 options are exactly PowerSchool's out-of-district set. Florida's
    -- age 3-5 options are excluded: Miami enrolls no pre-K, so classifying
    -- them would assert a rule nothing has reviewed --
    -- test_focus__idea_educational_environment_classified warns if one lands.
    -- Derived in its own CTE because BigQuery has no lateral column aliases,
    -- so the four columns below cannot share an alias computed beside them.
    focus_students as (
        select
            _dbt_source_project,
            idea_educational_environment,
            idea_educational_environment_label,
            is_504,
            student_number,

            if(
                idea_educational_environment_code in ('C', 'D', 'F', 'H', 'P'),
                true,
                false
            ) as is_out_of_district,
        from {{ ref("int_focus__students") }}
    ),

    focus_conformed as (
        select
            enr._dbt_source_relation,
            enr._dbt_source_project,
            enr.region,
            enr.academic_year,
            enr.exitdate,
            enr.exitdate as last_enrolled_date,
            enr.entrycode,
            enr.exitcode,
            enr.grade_level,
            enr.rn_year,
            enr.rn_all,
            enr.year_in_school,
            enr.year_in_network,
            enr.is_enrolled_fdos,
            enr.school_abbreviation,

            adv.advisory_section_number,
            adv.advisory_name,
            adv.advisor_lastfirst,

            stu.is_504 as focus_is_504,

            yg.grade_level_prev,
            yg.academic_year_prev,

            enr.ps_schoolid as schoolid,
            enr.startdate as entrydate,
            enr.school as school_name,
            -- The 8400-prefixed Focus id is the Miami student number.
            enr.network_student_number as student_number,

            (enr.academic_year + 13) + (-1 * enr.grade_level) as cohort_primary,

            if(yg.grade_level_prev = enr.grade_level, true, false) as is_retained_year,

            -- #4996. PowerSchool's own expressions, reproduced rather than
            -- simplified: exitdate is never null here because the roster
            -- coalesces it, so is_enrolled_y1 is always true today, and a
            -- `true` literal would silently diverge if that ever changes.
            if(enr.exitdate is not null, true, false) as is_enrolled_y1,

            case
                when enr.exitdate >= sye.last_day_school_year
                then true
                when
                    current_date('{{ var("local_timezone") }}')
                    between enr.startdate and enr.exitdate
                then true
                else false
            end as is_enrolled_recent,

            -- #4996, #5041. PowerSchool drives these four columns off one
            -- "Out of District" specprog row, so Focus branches all four on
            -- the same custom_863 match. reporting_schoolid takes the Focus
            -- option id, the analogue of PowerSchool's specprog programid --
            -- a hospital or a center school has no Florida school number. The
            -- if() form is null-safe on both counts: a roster row with no
            -- matching student, and a student with no custom_863 value, both
            -- fall to the in-district branch. Every Miami row is Z or null
            -- today, so all four still resolve to the in-district values.
            -- is_self_contained has no such source and stays null (#4968).
            if(stu.is_out_of_district, true, false) as is_out_of_district,

            if(
                stu.is_out_of_district,
                stu.idea_educational_environment,
                enr.reporting_schoolid
            ) as reporting_schoolid,

            if(
                stu.is_out_of_district,
                stu.idea_educational_environment_label,
                enr.school
            ) as reporting_school_name,

            if(stu.is_out_of_district, 'OD', enr.school_level) as school_level,
        from {{ ref("int_focus__student_enrollment_roster") }} as enr
        left join
            focus_students as stu
            on enr.network_student_number = stu.student_number
            and enr._dbt_source_project = stu._dbt_source_project
        left join
            focus_year_grain as yg
            on enr.network_student_number = yg.network_student_number
            and enr.academic_year = yg.academic_year
        left join
            {{ ref("int_focus__advisory") }} as adv
            on enr.student_number = adv.student_number
            and enr.academic_year = adv.academic_year
            and enr.schoolid = adv.schoolid
            and enr._dbt_source_project = adv._dbt_source_project
        left join
            focus_school_year_end as sye
            on enr.academic_year = sye.academic_year
            and enr.ps_schoolid = sye.schoolid
    ),

    focus_windowed as (
        select
            * except (is_enrolled_y1, is_enrolled_recent),

            -- Year grain, matching PowerSchool's max() over
            -- (studentid, yearid): any qualifying stint counts.
            max(is_enrolled_y1) over (
                partition by student_number, academic_year
            ) as is_enrolled_y1,

            max(is_enrolled_recent) over (
                partition by student_number, academic_year
            ) as is_enrolled_recent,

            max(if(year_in_school = 1, cohort_primary, null)) over (
                partition by student_number, schoolid
            ) as cohort_secondary,

            max(if(year_in_network = 1, schoolid, null)) over (
                partition by student_number
            ) as entry_schoolid,

            max(if(year_in_network = 1, grade_level, null)) over (
                partition by student_number
            ) as entry_grade_level,

            max(is_retained_year) over (
                partition by student_number
            ) as is_retained_ever,
        from focus_conformed
    ),

    -- boy_status and cohort read cohort_secondary, so they follow the window
    -- CTE rather than sharing its select list -- BigQuery rejects a lateral
    -- alias reference.
    focus_final as (
        select
            *,

            case
                when grade_level = 99
                then 'Graduated'
                when year_in_network = 1
                then 'New'
                when grade_level_prev is null
                then 'New'
                when academic_year - academic_year_prev > 1
                then 'Re-Enrolled'
                when grade_level_prev < grade_level
                then 'Promoted'
                when grade_level_prev = grade_level
                then 'Retained'
                when grade_level_prev > grade_level
                then 'Demoted'
            end as boy_status,

            case
                when grade_level >= 9 then cohort_secondary else cohort_primary
            end as cohort,
        from focus_windowed
    ),

    powerschool_conformed as (
        select
            *,

            regexp_extract(_dbt_source_relation, r'(kipp\w+)_') as _dbt_source_project,

            -- clipped so an overlapping earlier stint ends before the next starts
            date_sub(exitdate_clipped, interval 1 day) as last_enrolled_date,

            initcap(regexp_extract(_dbt_source_relation, r'kipp(\w+)_')) as region,
        from union_relations
        -- 1 = Inactive, invalid for reporting; -1 (pre-registered) stays
        where enroll_status is distinct from 1
    ),

    with_region as (
        select
            _dbt_source_relation,
            _dbt_source_project,
            region,
            student_number,
            grade_level,
            schoolid,
            entrydate,
            exitdate,
            last_enrolled_date,
            entrycode,
            exitcode,
            academic_year,
            cohort_primary,
            rn_all,
            rn_year,
            grade_level_prev,
            year_in_school,
            year_in_network,
            is_enrolled_y1,
            is_enrolled_recent,
            is_enrolled_fdos,
            is_retained_year,
            is_retained_ever,
            boy_status,
            cohort_secondary,
            entry_schoolid,
            entry_grade_level,
            school_name,
            school_abbreviation,
            advisory_section_number,
            advisory_name,
            advisor_lastfirst,
            is_out_of_district,
            reporting_schoolid,
            reporting_school_name,
            school_level,
            cohort,

            /* PowerSchool only */
            studentid,
            students_dcid,
            reenrollments_dcid,
            exitcomment,
            fteid,
            next_school,
            sched_nextyeargrade,
            highest_grade_level_achieved,
            yearid,
            track,
            rn_school,
            yearid_prev,
            rn_undergrad,
            cohort_graduated,
            prevstudentid,
            advisor_teachernumber,
            exit_code_kf,
            exit_code_ts,
            is_self_contained,

            /* Focus only */
            cast(null as bool) as focus_is_504,
        from powerschool_conformed

        union all

        select
            _dbt_source_relation,
            _dbt_source_project,
            region,
            student_number,
            grade_level,
            schoolid,
            entrydate,
            exitdate,
            last_enrolled_date,
            entrycode,
            exitcode,
            academic_year,
            cohort_primary,
            rn_all,
            rn_year,
            grade_level_prev,
            year_in_school,
            year_in_network,
            is_enrolled_y1,
            is_enrolled_recent,
            is_enrolled_fdos,
            is_retained_year,
            is_retained_ever,
            boy_status,
            cohort_secondary,
            entry_schoolid,
            entry_grade_level,
            school_name,
            school_abbreviation,
            advisory_section_number,
            advisory_name,
            advisor_lastfirst,
            is_out_of_district,
            reporting_schoolid,
            reporting_school_name,
            school_level,
            cohort,

            /* PowerSchool only: no Focus source */
            cast(null as int64) as studentid,
            cast(null as int64) as students_dcid,
            cast(null as int64) as reenrollments_dcid,
            cast(null as string) as exitcomment,
            cast(null as int64) as fteid,
            cast(null as int64) as next_school,
            cast(null as int64) as sched_nextyeargrade,
            cast(null as int64) as highest_grade_level_achieved,
            cast(null as int64) as yearid,
            cast(null as string) as track,
            cast(null as int64) as rn_school,
            cast(null as int64) as yearid_prev,

            -- Focus has no grade 99 rows, so the most recent stint is the most
            -- recent undergraduate stint.
            rn_all as rn_undergrad,

            /* PowerSchool only: no Focus source */
            cast(null as int64) as cohort_graduated,
            cast(null as int64) as prevstudentid,
            cast(null as string) as advisor_teachernumber,
            cast(null as string) as exit_code_kf,
            cast(null as string) as exit_code_ts,
            cast(null as bool) as is_self_contained,

            focus_is_504,
        from focus_final
    ),

    -- Built from last_enrolled_date: PowerSchool's exitdate is the first day
    -- the student is gone (#6058).
    stint_flags as (
        select
            *,

            if(
                entrydate <= date(academic_year, 10, 1)
                and last_enrolled_date >= date(academic_year, 10, 1),
                true,
                false
            ) as is_enrolled_oct01_stint,

            if(
                entrydate <= date(academic_year, 10, 15)
                and last_enrolled_date >= date(academic_year, 10, 15),
                true,
                false
            ) as is_enrolled_oct15_stint,

            if(
                entrydate <= date(academic_year + 1, 3, 15)
                and last_enrolled_date >= date(academic_year + 1, 3, 15),
                true,
                false
            ) as is_enrolled_mar15_stint,

            row_number() over (
                partition by student_number, _dbt_source_project, school_level
                order by academic_year desc, entrydate desc, exitdate desc, schoolid asc
            ) as rn_school_level,
        from with_region
    ),

    school_year_bounds as (
        select
            schoolid,
            _dbt_source_project,
            academic_year,

            min(date_value) as school_first_in_session_date,
            max(date_value) as school_last_in_session_date,
        from {{ ref("int_students__calendar_day") }}
        where insession = 1
        group by schoolid, _dbt_source_project, academic_year
    ),

    -- the stint's enrolled days, clamped to its school's in-session year
    stint_windows as (
        select
            sf.*,

            syb.school_last_in_session_date,

            greatest(
                sf.entrydate, syb.school_first_in_session_date
            ) as enrolled_window_start_date,

            least(
                coalesce(sf.last_enrolled_date, syb.school_last_in_session_date),
                syb.school_last_in_session_date
            ) as enrolled_window_end_date,

            if(
                sf.reenrollments_dcid is not null,
                njr.districtcoderesident,
                njs.districtcoderesident
            ) as districtcoderesident_stint,

            -- a Miami null means the Focus flag is unset, not a negative
            if(
                sf.region = 'Miami',
                sf.focus_is_504,
                coalesce(njr.pid_504_tf, njs.is_504, false)
            ) as is_504,

            -- Miami has no studentid, so it never matches and stays false
            if(
                current_date('{{ var("local_timezone") }}')
                between tut.enter_date and tut.exit_date,
                true,
                false
            ) as is_tutoring,
        from stint_flags as sf
        left join
            school_year_bounds as syb
            on sf.schoolid = syb.schoolid
            and sf._dbt_source_project = syb._dbt_source_project
            and sf.academic_year = syb.academic_year
        left join
            {{ ref("stg_powerschool__s_nj_stu_x") }} as njs
            on sf.students_dcid = njs.studentsdcid
            and sf._dbt_source_project = njs._dbt_source_project
        left join
            {{ ref("stg_powerschool__s_nj_ren_x") }} as njr
            on sf.reenrollments_dcid = njr.reenrollmentsdcid
            and sf._dbt_source_project = njr._dbt_source_project
        left join
            {{ ref("int_students__program_enrollments") }} as tut
            on sf.studentid = tut.studentid
            and sf.academic_year = tut.academic_year
            and sf._dbt_source_project = tut._dbt_source_project
            and tut.specprog_name = 'Tutoring'
            and tut.rn_student_program_year_desc = 1
    )

select
    _dbt_source_relation,
    _dbt_source_project,
    region,
    student_number,
    grade_level,
    schoolid,
    entrydate,
    exitdate,
    last_enrolled_date,
    entrycode,
    exitcode,
    academic_year,
    cohort_primary,
    rn_all,
    rn_year,
    grade_level_prev,
    year_in_school,
    year_in_network,
    is_enrolled_y1,
    is_enrolled_recent,
    is_enrolled_fdos,
    is_retained_year,
    is_retained_ever,
    boy_status,
    cohort_secondary,
    entry_schoolid,
    entry_grade_level,
    school_name,
    school_abbreviation,
    advisory_section_number,
    advisory_name,
    advisor_lastfirst,
    is_out_of_district,
    reporting_schoolid,
    reporting_school_name,
    school_level,
    cohort,
    studentid,
    students_dcid,
    reenrollments_dcid,
    exitcomment,
    fteid,
    next_school,
    sched_nextyeargrade,
    highest_grade_level_achieved,
    yearid,
    track,
    rn_school,
    yearid_prev,
    rn_undergrad,
    cohort_graduated,
    prevstudentid,
    advisor_teachernumber,
    exit_code_kf,
    exit_code_ts,
    is_self_contained,
    is_enrolled_oct01_stint,
    is_enrolled_oct15_stint,
    is_enrolled_mar15_stint,
    rn_school_level,
    school_last_in_session_date,
    enrolled_window_start_date,
    enrolled_window_end_date,
    districtcoderesident_stint,
    is_504,
    is_tutoring,

    -- same value as _dbt_source_project, named for the Dagster code location;
    -- projected here rather than re-derived from _dbt_source_relation (#3142)
    _dbt_source_project as code_location,

    -- Pearson reports the KIPP student_number as LocalStudentIdentifier for all
    -- NJ regions, including Paterson (#4103); no legacy district-id translation
    -- is needed. prevstudentid is the pre-KIPP Paterson SIS id and never matches.
    student_number as pearson_local_student_identifier,

    coalesce(
        enrolled_window_start_date <= enrolled_window_end_date
        and enrolled_window_start_date <= current_date('{{ var("local_timezone") }}'),
        false
    ) as has_enrolled_day,

    max(is_enrolled_oct01_stint) over (
        partition by student_number, academic_year, _dbt_source_project
    ) as is_enrolled_oct01,

    max(is_enrolled_oct15_stint) over (
        partition by student_number, academic_year, _dbt_source_project
    ) as is_enrolled_oct15,

    max(is_enrolled_mar15_stint) over (
        partition by student_number, academic_year, _dbt_source_project
    ) as is_enrolled_mar15,
from stint_windows
