with
    -- internal scores anchor on the scheduled administration date. date_taken
    -- is occasionally corrupt (epoch / year-2000 sentinels) and anchoring on it
    -- dropped scores whose bad date missed every enrollment window (#4183).
    -- The student's own part date, as the scaffold matches sections on; a
    -- canonical group's date can fall in another school year than its parts.
    internal_anchored as (
        select
            sc.student_number,
            sc.source,
            sc.canonical_assessment_id,
            sc.subject_area,
            sc._dbt_source_project,

            coalesce(sc.administered_at, c.administered_date) as anchor_date,

            row_number() over (
                partition by
                    sc.student_number,
                    sc.source,
                    sc.canonical_assessment_id,
                    sc._dbt_source_project
                order by
                    coalesce(sc.administered_at, c.administered_date) asc,
                    sc.assessment_id asc
            ) as rn,
        from {{ ref("int_assessments__scaffold") }} as sc
        inner join
            {{ ref("int_assessments__assessments_canonical") }} as c
            on sc.source = c.source
            and sc.canonical_assessment_id = c.canonical_assessment_id
            -- a test with no canonical date has no assessment_date_key in the
            -- scores fact, so it stays unresolved
            and c.administered_date is not null
        where sc.is_internal_assessment and not sc.is_replacement
    ),

    internal_scores as (
        select
            student_number,
            source,
            canonical_assessment_id,
            subject_area,
            _dbt_source_project,
            anchor_date,

            cast(null as int64) as academic_year,
            cast(null as string) as administration_period,

            'internal' as source_type,
        from internal_anchored
        where rn = 1
    ),

    -- rows with no test date or no student cannot resolve -> dropped
    state_scores as (
        select
            student_number,
            academic_year,
            administration_period,
            illuminate_subject_area as subject_area,
            _dbt_source_project,

            test_date as anchor_date,
            score_source as source_type,

            cast(null as string) as `source`,
            cast(null as int64) as canonical_assessment_id,
        from {{ ref("int_assessments__state_scores") }}
        where test_date is not null and student_number is not null
    ),

    -- expected students with no score at the state grain anchor on the
    -- window's first test date; any score, dated or not, blocks the anchor so
    -- a dateless score stays unresolved
    state_expected as (
        select
            e.student_number,
            e.academic_year,
            e.administration_period,
            e.illuminate_subject as subject_area,
            e._dbt_source_project,
            e.window_start_date as anchor_date,
            e.score_source as source_type,
        from {{ ref("int_assessments__state_expected_tests") }} as e
        left join
            {{ ref("int_assessments__state_scores") }} as s
            on e.student_number = s.student_number
            and e._dbt_source_project = s._dbt_source_project
            and e.academic_year = s.academic_year
            and e.administration_period = s.administration_period
            and e.illuminate_subject = s.illuminate_subject_area
        where s.student_number is null
    ),

    -- STAR rows with no _dbt_source_project cannot join course enrollments and
    -- are dropped. iReady keeps its null-project rows on purpose, so do not add
    -- the project predicate there. DIBELS anchors come from dibels_expected and
    -- dibels_out_of_scope below.
    benchmark_scores as (
        select
            student_number,
            academic_year,
            administration_period,
            illuminate_subject_area as subject_area,
            _dbt_source_project,

            test_date as anchor_date,
            score_source as source_type,

            cast(null as string) as `source`,
            cast(null as int64) as canonical_assessment_id,
        from {{ ref("int_assessments__benchmark_scores") }}
        where
            test_date is not null
            and (
                (score_source = 'iready' and scale_score is not null)
                or (
                    score_source = 'star'
                    and scale_score is not null
                    and _dbt_source_project is not null
                )
            )
    ),

    -- one anchor per expected DIBELS window: the latest test date of any
    -- measure, so a partial round with no Composite still anchors; untested
    -- students anchor on the window's last day
    dibels_expected as (
        select
            student_number,
            academic_year,
            expected_test as administration_period,
            _dbt_source_project,

            coalesce(max(client_date), max(expected_end_date)) as anchor_date,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
        group by student_number, academic_year, expected_test, _dbt_source_project
    ),

    -- scores outside the expectation scaffold (self-contained, out of
    -- district, not enrolled) keep their own test dates
    dibels_out_of_scope as (
        select
            b.student_number,
            b.academic_year,
            b.administration_period,
            b.illuminate_subject_area as subject_area,
            b._dbt_source_project,

            b.test_date as anchor_date,
        from {{ ref("int_assessments__benchmark_scores") }} as b
        left join
            dibels_expected as e
            on b.student_number = e.student_number
            and b.academic_year = e.academic_year
            and b.administration_period = e.administration_period
            and b._dbt_source_project = e._dbt_source_project
        where
            b.score_source = 'dibels'
            and b.test_date is not null
            and e.student_number is null
    ),

    dibels_scores as (
        select
            e.student_number,
            e.academic_year,
            e.administration_period,
            e._dbt_source_project,
            e.anchor_date,

            -- the same vendor-to-Illuminate subject int_assessments__benchmark_scores
            -- gives DIBELS, so both branches share one score grain
            coalesce(x.illuminate_subject_area, 'DIBELS') as subject_area,
        from dibels_expected as e
        left join
            {{ ref("stg_google_sheets__assessments__vendor_subject_crosswalk") }} as x
            on x.source_system = 'amplify'
            and x.raw_subject = 'DIBELS'

        union all

        select
            student_number,
            academic_year,
            administration_period,
            _dbt_source_project,
            anchor_date,
            subject_area,
        from dibels_out_of_scope
    ),

    -- one anchor per expected PM round, across both methods: the latest probe
    -- date in the round, else the round's last day
    dibels_pm_expected as (
        select
            student_number,
            academic_year,
            expected_round_label as administration_period,
            _dbt_source_project,

            coalesce(max(client_date), max(expected_end_date)) as anchor_date,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        group by
            student_number, academic_year, expected_round_label, _dbt_source_project
    ),

    dibels_pm_scores as (
        select
            e.student_number,
            e.academic_year,
            e.administration_period,
            e._dbt_source_project,
            e.anchor_date,

            coalesce(x.illuminate_subject_area, 'DIBELS') as subject_area,
        from dibels_pm_expected as e
        left join
            {{ ref("stg_google_sheets__assessments__vendor_subject_crosswalk") }} as x
            on x.source_system = 'amplify'
            and x.raw_subject = 'DIBELS'
    ),

    scores as (
        select
            student_number,
            source,
            canonical_assessment_id,
            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,
            source_type,
        from internal_scores

        union all

        select
            student_number,
            source,
            canonical_assessment_id,
            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,
            source_type,
        from state_scores

        union all

        select
            student_number,

            cast(null as string) as `source`,
            cast(null as int64) as canonical_assessment_id,

            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,
            source_type,
        from state_expected

        union all

        select
            student_number,
            source,
            canonical_assessment_id,
            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,
            source_type,
        from benchmark_scores

        union all

        select
            student_number,

            cast(null as string) as `source`,
            cast(null as int64) as canonical_assessment_id,

            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,

            'dibels' as source_type,
        from dibels_scores

        union all

        select
            student_number,

            cast(null as string) as `source`,
            cast(null as int64) as canonical_assessment_id,

            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,

            'dibels_pm' as source_type,
        from dibels_pm_scores
    ),

    scores_keyed as (
        select
            student_number,
            source,
            canonical_assessment_id,
            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            anchor_date,
            source_type,

            {{
                dbt_utils.generate_surrogate_key(
                    [
                        "student_number",
                        "_dbt_source_project",
                        "source_type",
                        "source",
                        "canonical_assessment_id",
                        "academic_year",
                        "administration_period",
                        "subject_area",
                    ]
                )
            }} as score_grain_key,
        from scores
    )

-- grain projection, not dup-masking: every projected column is in the grain
-- (score_grain_key inputs + anchor_date), so only byte-identical rows coalesce
select distinct
    student_number,
    source,
    canonical_assessment_id,
    academic_year,
    administration_period,
    subject_area,
    _dbt_source_project,
    anchor_date,
    source_type,
    score_grain_key,
from scores_keyed
