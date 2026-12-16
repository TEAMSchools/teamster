with
    illuminate_administrations as (
        select
            subject_area,
            scope,
            module_code,
            administered_date,
            grade_level,

            title,

            source as assessment_type,
            canonical_assessment_id as source_assessment_id,
            academic_year_clean as academic_year,

            cast(null as string) as administration_period,
            cast(null as string) as test_type,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,

            concat('kipp', lower(region)) as _dbt_source_project,
        from {{ ref("int_assessments__assessments_canonical") }}
        cross join unnest(regions_array) as region
    ),

    -- grain projection, not dup-masking
    -- one administration per (assessment_type, module_code, administration_period,
    -- academic_year, _dbt_source_project)
    state_nj_administrations as (
        select distinct
            assessment_type,
            assessment_name as title,
            subject_area,
            discipline as scope,
            module_code,
            test_grade as grade_level,
            academic_year,
            administration_period,
            _dbt_source_project,

            cast(null as date) as administered_date,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,
        from {{ ref("int_assessments__state_nj_scores") }}
        where scale_score is not null
    ),

    -- grain projection, not dup-masking
    -- one administration per (assessment_type, test_code, administration_window,
    -- academic_year, _dbt_source_project)
    state_fl_administrations as (
        select distinct
            assessment_type,
            assessment_name as title,
            assessment_subject as subject_area,
            discipline as scope,
            test_code as module_code,
            academic_year,
            administration_window as administration_period,
            _dbt_source_project,
            grade_level,

            cast(null as date) as administered_date,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,
        from {{ ref("int_fldoe__all_assessments") }}
        where scale_score is not null
    ),

    -- grain projection, not dup-masking
    -- iReady: one administration per (subject, test_round, academic_year,
    -- _dbt_source_project).
    iready_administrations as (
        select distinct
            subject as subject_area,
            subject as module_code,
            academic_year_int as academic_year,
            test_round as administration_period,
            _dbt_source_project,

            'iready' as assessment_type,
            'i-Ready Diagnostic' as title,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,

            if(subject = 'Math', 'Math', 'ELA') as scope,
        from {{ ref("int_assessments__iready_diagnostic_results") }}
        where overall_scale_score is not null and _dbt_source_project is not null
    ),

    -- grain projection, not dup-masking
    -- STAR: one administration per (star_subject, screening window,
    -- academic_year, _dbt_source_project).
    star_administrations as (
        select distinct
            star_subject as subject_area,
            star_subject as module_code,
            academic_year,
            screening_period_window_name as administration_period,
            _dbt_source_project,

            'star' as assessment_type,
            'STAR' as title,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,

            if(star_subject = 'Math', 'Math', 'ELA') as scope,
        from {{ ref("stg_renlearn__star") }}
        where
            completed_date_value is not null
            and unified_score is not null
            and _dbt_source_project is not null
    ),

    -- grain projection, not dup-masking
    -- DIBELS: one administration per (benchmark window, academic_year,
    -- _dbt_source_project), from scored Composites and from expected windows,
    -- so a window with expectations but no score yet still has a row.
    dibels_windows as (
        select academic_year, `period` as administration_period, _dbt_source_project,
        from {{ ref("int_assessments__dibels_all_assessments") }}
        where assessment_type = 'Benchmark' and measure_standard = 'Composite'

        union distinct

        select
            academic_year, expected_test as administration_period, _dbt_source_project,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
    ),

    -- one row per (academic_year, window, _dbt_source_project), whatever the
    -- sheets hold: the earliest start and latest end, so a measure row with
    -- other or missing dates cannot split the window
    dibels_window_dates as (
        select
            academic_year,
            _dbt_source_project,
            expected_test as administration_period,

            min(expected_start_date) as window_start_date,
            max(expected_end_date) as window_end_date,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
        group by academic_year, _dbt_source_project, expected_test
    ),

    dibels_administrations as (
        select
            w.academic_year,
            w.administration_period,
            w._dbt_source_project,

            d.window_start_date,
            d.window_end_date,

            'Composite' as module_code,
            'Reading' as subject_area,
            'dibels' as assessment_type,
            'DIBELS' as title,
            'ELA' as scope,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            -- DIBELS test_type, an administration key input: keep in step across models
            'Benchmark' as test_type,
        from dibels_windows as w
        -- a window with scores but no expectations has no dates
        left join
            dibels_window_dates as d
            on w.academic_year = d.academic_year
            and w.administration_period = d.administration_period
            and w._dbt_source_project = d._dbt_source_project
    ),

    -- DIBELS PM: one administration per (academic_year, _dbt_source_project,
    -- round), from the expected PM measures, so a round has a row before
    -- anyone tests
    dibels_pm_administrations as (
        select
            academic_year,
            expected_round_label as administration_period,
            _dbt_source_project,

            'Composite' as module_code,
            'Reading' as subject_area,
            'dibels' as assessment_type,
            'DIBELS' as title,
            'ELA' as scope,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            -- DIBELS test_type, an administration key input: keep in step across models
            'Progress Monitoring' as test_type,

            min(expected_start_date) as window_start_date,
            max(expected_end_date) as window_end_date,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        group by academic_year, expected_round_label, _dbt_source_project
    ),

    -- College Official: one administration per (score_type, test_date,
    -- administration_round). _dbt_source_project is null because college tests
    -- are region-agnostic.
    -- grain projection, not dup-masking
    college_administrations as (
        select distinct
            scope,
            subject_area,
            score_type as module_code,
            test_date as administered_date,
            academic_year,
            administration_round as administration_period,

            'college' as assessment_type,
            scope as title,

            cast(null as int64) as grade_level,
            cast(null as string) as _dbt_source_project,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,

            'Official' as test_type,
        from {{ ref("int_assessments__college_assessment") }}
    ),

    -- College Practice: one administration per (scope, subject_area, test_date,
    -- administration_round). _dbt_source_project is null because college tests
    -- are region-agnostic. module_code must match practice_assessments in
    -- dim_assessments, or assessment_key orphans.
    -- grain projection, not dup-masking
    practice_administrations as (
        select distinct
            scope,
            subject_area,
            academic_year,
            module_code,

            scope as title,
            test_date as administered_date,
            administration_round as administration_period,

            'college' as assessment_type,
            'Practice' as test_type,

            cast(null as string) as _dbt_source_project,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
        from {{ ref("int_assessments__college_assessment_practice") }}
    ),

    -- AP: one administration per (subject, academic_year). Test date is
    -- not captured upstream.
    -- grain projection, not dup-masking
    ap_administrations as (
        select distinct
            title,
            academic_year,

            test_subject as subject_area,
            ps_ap_course_subject_code as module_code,

            'ap' as assessment_type,
            'AP' as scope,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as string) as _dbt_source_project,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as administration_period,
            cast(null as string) as test_type,
        from {{ ref("int_assessments__ap_assessments") }}
    ),

    {%- set union_cols -%}
        assessment_type, title, subject_area, scope, module_code, grade_level,
        administered_date, academic_year, _dbt_source_project,
        source_assessment_id, administration_period, test_type,
        window_start_date, window_end_date
    {%- endset %}

    all_administrations as (
        select {{ union_cols }},
        from illuminate_administrations
        union all
        select {{ union_cols }},
        from state_nj_administrations
        union all
        select {{ union_cols }},
        from state_fl_administrations
        union all
        select {{ union_cols }},
        from iready_administrations
        union all
        select {{ union_cols }},
        from star_administrations
        union all
        select {{ union_cols }},
        from dibels_administrations
        union all
        select {{ union_cols }},
        from dibels_pm_administrations
        union all
        select {{ union_cols }},
        from college_administrations
        union all
        select {{ union_cols }},
        from practice_administrations
        union all
        select {{ union_cols }},
        from ap_administrations
    ),

    -- the latest window that has started, per region, year and kind
    administrations_started as (
        select
            {{ union_cols }},

            max(
                if(
                    window_start_date <= current_date('{{ var("local_timezone") }}'),
                    window_start_date,
                    null
                )
            ) over (
                partition by
                    academic_year, _dbt_source_project, assessment_type, test_type
            ) as latest_started_window_start_date,
        from all_administrations
    )

select
    {{
        assessment_administration_key(
            "assessment_type",
            "module_code",
            "administered_date",
            "academic_year",
            "_dbt_source_project",
            "administration_period",
            "source_assessment_id",
            "test_type",
        )
    }} as assessment_administration_key,

    {{
        assessment_key(
            "assessment_type",
            "module_code",
            "source_assessment_id",
            "test_type",
        )
    }} as assessment_key,

    administered_date as administered_date_key,

    academic_year,
    _dbt_source_project,
    administration_period,
    source_assessment_id,
    test_type,
    window_start_date,
    window_end_date,

    -- T&L's Current rule on the Literacy Dashboard: a PM round stays current
    -- until the next round starts; a Benchmark window only while it is open
    case
        when assessment_type != 'dibels'
        then null
        when academic_year != {{ var("current_academic_year") }}
        then false
        when test_type = 'Progress Monitoring'
        -- no round has started yet in the region's year
        then coalesce(window_start_date = latest_started_window_start_date, false)
        when test_type = 'Benchmark'
        -- a window with no dates is not current
        then
            coalesce(
                window_start_date <= current_date('{{ var("local_timezone") }}')
                and window_end_date >= current_date('{{ var("local_timezone") }}'),
                false
            )
    end as is_current_administration,
from administrations_started
