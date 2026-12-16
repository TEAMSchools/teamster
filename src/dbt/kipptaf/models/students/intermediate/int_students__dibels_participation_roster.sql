with
    -- the two expectation gates, aggregated from measure grain to round grain.
    -- count(*) after the include filters equals the gates' own
    -- expected_row_count; recomputing it here makes the grain explicit.
    expected_tests as (
        select
            academic_year,
            region,
            grade,
            assessment_type,
            admin_season,
            round_number,
            `start_date`,
            end_date,

            -- 'BM' rather than 'Benchmark', so this joins the Benchmark rows of
            -- int_assessments__dibels_all_assessments on model_type
            if(assessment_type = 'PM', 'Internal', 'BM') as model_type,

            -- see student_expectations below. Benchmark is not eligibility-gated,
            -- so it takes a sentinel every student carries; the internal method
            -- wants only probe-eligible students.
            if(assessment_type = 'PM', 'Yes', 'All') as eligibility_key,

            count(*) as expected_row_count,
        from {{ ref("int_google_sheets__dibels_expected_assessments") }}
        where assessment_include is null and pm_goal_include is null
        group by
            academic_year,
            region,
            grade,
            assessment_type,
            admin_season,
            round_number,
            `start_date`,
            end_date

        union all

        select
            academic_year,
            region,
            grade,
            assessment_type,
            admin_season,
            round_number,
            `start_date`,
            end_date,

            'Aimline' as model_type,

            -- aimline matches a cohort rather than a flag
            measure_standard_level as eligibility_key,

            count(*) as expected_row_count,
        from {{ ref("int_google_sheets__dibels__expected_assessments_by_levels") }}
        where assessment_include is null and pm_goal_include is null
        group by
            academic_year,
            region,
            grade,
            assessment_type,
            admin_season,
            round_number,
            `start_date`,
            end_date,
            measure_standard_level
    ),

    students as (
        select
            se.academic_year,
            se.region,
            se.student_number,
            se.grade_level,
            se.entrydate,
            se.last_enrolled_date,

            ss.enroll_status,

            coalesce(b.boy_probe_eligible, 'No Test') as boy_probe_eligible,
            coalesce(b.moy_probe_eligible, 'No Test') as moy_probe_eligible,
            coalesce(b.boy_composite, 'No Test') as dibels_boy_composite,
            coalesce(b.moy_composite, 'No Test') as dibels_moy_composite,
        from {{ ref("int_students__enrollment_stints") }} as se
        inner join
            {{ ref("int_students__students") }} as ss
            on se.student_number = ss.student_number
            and se._dbt_source_project = ss._dbt_source_project
            and ss.enroll_status in (0, 2, 3)
        left join
            {{ ref("int_assessments__dibels_benchmark_student_summary") }} as b
            on se.student_number = b.student_number
            and se.academic_year = b.academic_year
            and b.measure_standard = 'Composite'
            and b.rn_measure_year = 1
        where se.grade_level <= 8
    ),

    -- the seven (season, method) combinations a student could owe testing for
    expectation_keys as (
        select admin_season, model_type,
        from
            unnest(
                [
                    struct('BOY' as admin_season, 'BM' as model_type),
                    ('MOY', 'BM'),
                    ('EOY', 'BM'),
                    ('BOY->MOY', 'Internal'),
                    ('MOY->EOY', 'Internal'),
                    ('BOY->MOY', 'Aimline'),
                    ('MOY->EOY', 'Aimline')
                ]
            )
    ),

    -- one row per student per (model, season), each carrying that combination's
    -- own eligibility value. This is what lets three different eligibility rules
    -- -- none for Benchmark, a probe-eligible flag for internal, a cohort match
    -- for aimline -- resolve to one equality against expected_tests rather than
    -- three UNION branches.
    student_expectations as (
        select
            s.academic_year,
            s.region,
            s.student_number,
            s.enroll_status,
            s.grade_level,
            s.entrydate,
            s.last_enrolled_date,

            k.admin_season,
            k.model_type,

            case
                when k.model_type = 'BM'
                then 'All'
                when k.model_type = 'Internal' and k.admin_season = 'BOY->MOY'
                then s.boy_probe_eligible
                when k.model_type = 'Internal'
                then s.moy_probe_eligible
                when k.model_type = 'Aimline' and k.admin_season = 'BOY->MOY'
                then s.dibels_boy_composite
                else s.dibels_moy_composite
            end as eligibility_key,

        from students as s
        cross join expectation_keys as k
    ),

    -- each PM method's gate over the probe rows: the round's best probe per
    -- measure, on a measure that method's expectation sheet lists, for a
    -- student the method covers
    gated_probes as (
        select
            a.academic_year,
            a.region,
            a.student_number,
            a.assessment_grade_int,
            a.period,
            a.round_number,

            'Internal' as model_type,
        from {{ ref("int_assessments__dibels_all_assessments") }} as a
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as x
            on a.academic_year = x.academic_year
            and a.region = x.region
            and a.assessment_grade_int = x.grade
            and a.period = x.admin_season
            and a.round_number = x.round_number
            and a.measure_standard = x.expected_measure_standard
            and x.assessment_include is null
            and x.pm_goal_include is null
        where a.is_internal_gate_probe

        union all

        select
            a.academic_year,
            a.region,
            a.student_number,
            a.assessment_grade_int,
            a.period,
            a.round_number,

            'Aimline' as model_type,
        from {{ ref("int_assessments__dibels_all_assessments") }} as a
        inner join
            {{ ref("int_google_sheets__dibels__expected_assessments_by_levels") }} as x
            on a.academic_year = x.academic_year
            and a.region = x.region
            and a.assessment_grade_int = x.grade
            and a.period = x.admin_season
            and a.round_number = x.round_number
            and a.measure_standard = x.expected_measure_standard
            and a.overall_aimline_composite_level = x.measure_standard_level
            and x.assessment_include is null
            and x.pm_goal_include is null
        where a.assessment_type = 'PM' and a.rn_highest = 1
    ),

    -- tested measures per student, round and PM method
    pm_actual_counts as (
        select
            academic_year,
            region,
            student_number,
            assessment_grade_int,
            `period`,
            round_number,
            model_type,

            count(*) as actual_row_count,
        from gated_probes
        group by
            academic_year,
            region,
            student_number,
            assessment_grade_int,
            `period`,
            round_number,
            model_type
    ),

    roster_enrollment_dates as (
        select
            e.academic_year,
            e.region,
            e.assessment_type,
            e.model_type,
            e.admin_season,
            e.round_number,
            e.expected_row_count,

            s.student_number,
            s.enroll_status,
            s.grade_level,

            coalesce(a.actual_row_count, c.actual_row_count, 0) as actual_row_count,

            -- the composite fallbacks only ever fire on a Benchmark row, since a
            -- PM row's admin_season is BOY->MOY or MOY->EOY. A student can hold a
            -- composite without having sat every measure, and that still counts
            -- as completing the benchmark round.
            case
                when
                    e.expected_row_count
                    = coalesce(a.actual_row_count, c.actual_row_count)
                then true
                when e.admin_season = 'BOY' and a.boy_composite != 'No data'
                then true
                when e.admin_season = 'MOY' and a.moy_composite != 'No data'
                then true
                when e.admin_season = 'EOY' and a.eoy_composite != 'No data'
                then true
                else false
            end as completed_test_round,

            -- a student with two enrollment stints inside one round window
            -- matches twice; the later stint's enroll_status wins
            row_number() over (
                partition by
                    e.academic_year,
                    e.region,
                    e.model_type,
                    e.admin_season,
                    e.round_number,
                    s.student_number,
                    s.grade_level
                order by s.last_enrolled_date desc
            ) as rn,

        from expected_tests as e
        inner join
            student_expectations as s
            on e.academic_year = s.academic_year
            and e.region = s.region
            and e.grade = s.grade_level
            and e.admin_season = s.admin_season
            and e.model_type = s.model_type
            -- At/Above Benchmark and 'No Test' match no by-levels row, and a
            -- student who is not probe-eligible matches no internal PM row. Both
            -- are the intended outcome.
            and e.eligibility_key = s.eligibility_key
            and (
                e.start_date between s.entrydate and s.last_enrolled_date
                or e.end_date between s.entrydate and s.last_enrolled_date
            )
        left join
            {{ ref("int_assessments__dibels_all_assessments") }} as a
            on e.admin_season = a.period
            and e.round_number = a.round_number
            and e.model_type = a.model_type
            and s.academic_year = a.academic_year
            and s.region = a.region
            and s.student_number = a.student_number
            and s.grade_level = a.assessment_grade_int
        -- PM rows of all_assessments carry no count; the PM methods' come from
        -- their gates
        left join
            pm_actual_counts as c
            on e.admin_season = c.period
            and e.round_number = c.round_number
            and e.model_type = c.model_type
            and s.academic_year = c.academic_year
            and s.region = c.region
            and s.student_number = c.student_number
            and s.grade_level = c.assessment_grade_int
    )

select
    academic_year,
    region,
    student_number,
    grade_level,
    enroll_status,
    assessment_type,
    model_type,
    admin_season,
    round_number,
    expected_row_count,
    actual_row_count,
    completed_test_round,

    case
        when assessment_type = 'Benchmark'
        then 'Combo'
        when model_type = 'Internal' and grade_level <= 2
        then 'Combo'
        when model_type = 'Aimline' and grade_level >= 3
        then 'Combo'
        else 'Not Combo'
    end as participation_group,

    case
        when actual_row_count = 0
        then 'Not Tested'
        when completed_test_round
        then 'Fully Tested'
        else 'Round Incomplete'
    end as round_test_status,

    if(completed_test_round, 1, 0) as completed_test_round_int,

from roster_enrollment_dates
where rn = 1
