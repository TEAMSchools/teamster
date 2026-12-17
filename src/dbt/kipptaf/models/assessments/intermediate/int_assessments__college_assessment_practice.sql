with
    /* grain projection: determined by assessment_id + raw_score_low. Guards a
       future per-grade scaffold split; no-op today. */
    conversion as (
        select distinct
            c.assessment_id,
            c.academic_year,
            c.scope,
            c.scope_round,
            c.subject,
            c.grade_level,
            c.raw_score_low,
            c.raw_score_high,
            c.scale_score,
            c.score_type,
            c.expected_total_subjects_tested,

            s.expected_test_type as test_type,
            s.expected_aligned_scope as aligned_scope,
            s.expected_subject_area as subject_area,
            s.expected_aligned_subject_area as aligned_subject_area,
            s.expected_grouping as `grouping`,
            s.expected_course_discipline as course_discipline,

            /* cast once, here, so every downstream scale score stays numeric and
               matches the official hub. The total branch averages and sums this,
               and numeric in means numeric out -- left as int64 the rounded ACT
               average returns float64, which coerces the whole union up and
               breaks the contract on every consumer. */
            cast(c.aligned_scale_score as numeric) as aligned_scale_score,

        from
            {{ ref("stg_google_sheets__kippfwd__practice_scale_score_conversion") }}
            as c
        inner join
            {{ ref("stg_google_sheets__kippfwd__scaffold") }} as s
            on c.academic_year = s.academic_year
            and c.scope = s.expected_scope
            and c.score_type = s.expected_score_type
        where s.expected_test_type = 'Practice' and c.uses_bands_of is null
    ),

    apex_modules as (
        select
            assessment_id,
            uses_bands_of,

            count(*) over (partition by uses_bands_of) as n_modules_expected,
        from {{ ref("stg_google_sheets__kippfwd__practice_scale_score_conversion") }}
        where uses_bands_of is not null
    ),

    apex_sections as (
        select
            a.academic_year,
            a.student_number,

            m.uses_bands_of as assessment_id,

            max(m.n_modules_expected) as n_modules_expected,
            min(a.administered_at) as administered_at,
            max(a.date_taken) as test_date,
            sum(a.points) as points,
            count(distinct a.assessment_id) as n_modules_taken,
            string_agg(a.title, ' + ' order by a.title) as assessment_title,
        from {{ ref("int_assessments__response_rollup") }} as a
        inner join apex_modules as m on a.assessment_id = m.assessment_id
        where a.source = 'apex' and a.response_type = 'overall'
        group by a.academic_year, a.student_number, m.uses_bands_of
    ),

    converted_responses as (
        select
            a.academic_year,
            a.student_number as powerschool_student_number,
            a.assessment_id,
            a.title as assessment_title,
            a.date_taken as test_date,
            a.administered_at,
            a.response_type,
            a.response_type_description,
            a.points,
            a.percent_correct,

            ssk.test_type,
            ssk.scope,
            ssk.aligned_scope,
            ssk.scope_round,
            ssk.grade_level,
            ssk.subject,
            ssk.subject_area,
            ssk.aligned_subject_area,
            ssk.`grouping`,
            ssk.score_type,
            ssk.expected_total_subjects_tested,
            ssk.course_discipline,
            ssk.aligned_scale_score,
        from {{ ref("int_assessments__response_rollup") }} as a
        inner join
            -- `a.assessment_id` is `canonical_assessment_id`, because
            -- `response_rollup` output is canonical-grain. The sheet's
            -- `assessment_id` values align to canonical because Practice SAT/ACT are
            -- not canonicalized into multi-member
            -- groups. If multipart Practice administrations arrive later, the
            -- sheet must reference the canonical (lowest) `assessment_id`.
            conversion as ssk
            on a.assessment_id = ssk.assessment_id
            and a.points between ssk.raw_score_low and ssk.raw_score_high
        -- the sheet lists Illuminate ids, which Apex ids can repeat
        where a.response_type in ('group', 'overall') and a.source = 'illuminate'

        union all

        select
            a.academic_year,
            a.student_number as powerschool_student_number,
            a.assessment_id,
            a.assessment_title,
            a.test_date,
            a.administered_at,

            'overall' as response_type,

            cast(null as string) as response_type_description,

            a.points,

            cast(null as numeric) as percent_correct,

            ssk.test_type,
            ssk.scope,
            ssk.aligned_scope,
            ssk.scope_round,
            ssk.grade_level,
            ssk.subject,
            ssk.subject_area,
            ssk.aligned_subject_area,
            ssk.`grouping`,
            ssk.score_type,
            ssk.expected_total_subjects_tested,
            ssk.course_discipline,
            ssk.aligned_scale_score,
        from apex_sections as a
        inner join
            conversion as ssk
            on a.assessment_id = ssk.assessment_id
            and a.points between ssk.raw_score_low and ssk.raw_score_high
        where a.n_modules_taken = a.n_modules_expected
    ),

    responses as (
        select
            academic_year,
            powerschool_student_number,
            assessment_id,
            assessment_title,
            test_date,
            response_type_description,
            points,
            test_type,
            scope,
            aligned_scope,
            scope_round,
            grade_level,
            `subject`,
            subject_area,
            aligned_subject_area,
            `grouping`,
            score_type,
            expected_total_subjects_tested,
            course_discipline,

            initcap(response_type) as response_type,

            format_date('%B', test_date) as test_month,

            round(percent_correct / 100, 2) as percent_correct,

            concat(
                format_date('%b', administered_at),
                ' ',
                format_date('%g', administered_at)
            ) as administration_round,

            max(if(response_type = 'overall', points, null)) over (
                partition by academic_year, powerschool_student_number, assessment_id
            ) as raw_score,

            max(if(response_type = 'overall', aligned_scale_score, null)) over (
                partition by academic_year, powerschool_student_number, assessment_id
            ) as scale_score,

            count(distinct subject_area) over (
                partition by
                    academic_year, powerschool_student_number, scope_round, grade_level
            ) as actual_total_subjects_tested,
        from converted_responses
    ),

    scores as (
        select
            academic_year,
            powerschool_student_number,
            scope,
            aligned_scope,
            scope_round,
            test_type,
            grade_level,
            assessment_id,
            assessment_title,
            administration_round,
            course_discipline,
            test_date,
            test_month,

            -- an Overall row is emitted as its section's Subject row
            if(response_type = 'Overall', 'Subject', response_type) as response_type,
            if(
                response_type = 'Overall', 'Subject Score', response_type_description
            ) as response_type_description,

            `subject`,
            subject_area,
            aligned_subject_area,
            `grouping`,
            score_type,

            if(response_type = 'Overall', null, points) as points,
            if(response_type = 'Overall', null, percent_correct) as percent_correct,

            actual_total_subjects_tested,
            expected_total_subjects_tested,
            raw_score,
            scale_score,

        from responses
        where response_type in ('Group', 'Overall')

        union all

        select
            academic_year,
            powerschool_student_number,
            scope,
            aligned_scope,
            scope_round,
            test_type,
            grade_level,

            null as assessment_id,
            'NA' as assessment_title,

            administration_round,

            'NA' as course_discipline,

            max(test_date) as test_date,

            format_date('%B', max(test_date)) as test_month,

            'Total' as response_type,
            'Total Score' as response_type_description,
            null as subject,

            if(scope = 'ACT', 'Composite', 'Combined') as subject_area,

            'Total' as aligned_subject_area,
            'Total' as `grouping`,

            case
                scope
                when 'ACT'
                then 'act_composite'
                when 'SAT'
                then 'sat_total_score'
                when 'PSAT 8/9'
                then 'psat89_total'
                when 'PSAT10'
                then 'psat10_total'
                when 'PSAT NMSQT'
                then 'psatnmsqt_total'
            end as score_type,

            sum(points) as points,

            null as percent_correct,

            actual_total_subjects_tested,
            expected_total_subjects_tested,

            sum(points) as raw_score,

            round(
                case
                    when actual_total_subjects_tested != expected_total_subjects_tested
                    then null
                    when scope = 'ACT'
                    then avg(scale_score)
                    else sum(scale_score)
                end,
                0
            ) as scale_score,

        from responses
        where response_type = 'Overall'
        group by
            academic_year,
            powerschool_student_number,
            scope,
            aligned_scope,
            scope_round,
            test_type,
            grade_level,
            administration_round,
            actual_total_subjects_tested,
            expected_total_subjects_tested
    ),

    /* Change in total score from the student's previous practice administration of
       the same test, mirroring previous_total_score_change on the official hub.
       Total rows only -- a section's change is not what the roster reports -- and
       keyed on the administration rather than the date, because two administrations
       can share a date where a school splits its testing. Windows over the one
       scores reference, so BigQuery plans the responses pipeline once per branch. */
    growth as (
        select
            academic_year,
            powerschool_student_number,
            scope,
            aligned_scope,
            scope_round,
            test_type,
            grade_level,
            assessment_id,
            assessment_title,
            administration_round,
            course_discipline,
            test_date,
            test_month,
            response_type,
            response_type_description,
            `subject`,
            subject_area,
            aligned_subject_area,
            `grouping`,
            score_type,
            points,
            percent_correct,
            actual_total_subjects_tested,
            expected_total_subjects_tested,
            raw_score,
            scale_score,

            if(
                response_type = 'Total',
                scale_score - lag(scale_score) over (
                    partition by powerschool_student_number, scope, response_type
                    order by test_date asc, scope_round asc
                ),
                null
            ) as total_score_change,
        from scores
    )

select
    academic_year,
    powerschool_student_number,
    scope,
    aligned_scope,
    scope_round,
    test_type,
    grade_level,
    assessment_id,
    assessment_title,
    administration_round,
    course_discipline,
    test_date,
    test_month,
    response_type,
    response_type_description,
    `subject`,
    subject_area,
    aligned_subject_area,
    `grouping`,
    score_type,
    points,
    percent_correct,
    actual_total_subjects_tested,
    expected_total_subjects_tested,
    raw_score,
    scale_score,

    -- the Total row's change, carried on every row of its administration
    max(total_score_change) over (
        partition by
            academic_year, powerschool_student_number, scope, scope_round, grade_level
    ) as previous_total_score_change,

    -- the practice module in dim_assessments and dim_assessment_administrations
    lower(concat(scope, '_', replace(subject_area, ' ', '_'))) as module_code,

    /* response_type stays in the partition so group rows rank among themselves
       and never displace the subject row before being nulled. */
    if(
        response_type = 'Group',
        null,
        row_number() over (
            partition by powerschool_student_number, scope, score_type, response_type
            order by scale_score desc
        )
    ) as rn_highest,

    if(response_type = 'Total', 1, 0) as is_overall_score,

    if(response_type = 'Subject', 1, 0) as is_subject_score,

    /* Case 1 cannot occur -- a total is derived from its sections, so practice
       never produces one without them. */
    if(
        actual_total_subjects_tested = expected_total_subjects_tested,
        'Case 3',
        'Case 2'
    ) as strategy_case,

    if(
        response_type = 'Group',
        null,
        max(scale_score) over (
            partition by powerschool_student_number, scope, score_type, response_type
        )
    ) as max_scale_score,

    max(scale_score) over (
        partition by powerschool_student_number, score_type order by test_date asc
    ) as running_max_scale_score,

from growth
