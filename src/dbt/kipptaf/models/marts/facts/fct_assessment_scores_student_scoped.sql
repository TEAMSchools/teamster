with
    -- trunk-ignore(sqlfluff/ST03): referenced by string in dbt_utils.deduplicate
    college_assessments_raw as (
        select
            student_number,
            academic_year,
            test_date,
            scope,
            subject_area,
            score_type,
            scale_score,
            administration_round,
            rn_highest,
            max_scale_score,
            superscore,
            running_max_scale_score,
            test_type,

            cast(null as numeric) as percent_correct,

            'college' as score_source,
        from {{ ref("int_assessments__college_assessment") }}
    ),

    college_assessments as (
        {{
            dbt_utils.deduplicate(
                relation="college_assessments_raw",
                partition_by="student_number, score_type, test_date, rn_highest",
                order_by="scale_score desc",
            )
        }}
    ),

    -- Practice (mock SAT/ACT through Illuminate). Ranks every Group, Subject and
    -- Total row together, so the order by lists the practice model's full grain
    -- to keep rn_highest, a key input, the same on every rebuild.
    practice_assessments as (
        select
            powerschool_student_number as student_number,
            academic_year,
            test_date,
            scope,
            subject_area,
            scale_score,
            administration_round,
            test_type,
            module_code,

            row_number() over (
                partition by powerschool_student_number, scope
                order by
                    scale_score desc,
                    test_date desc,
                    response_type asc,
                    assessment_id asc,
                    response_type_description asc,
                    academic_year asc,
                    scope_round asc,
                    grade_level asc
            ) as rn_highest,
        from {{ ref("int_assessments__college_assessment_practice") }}
    ),

    ap_assessments as (
        select
            powerschool_student_number as student_number,
            academic_year,
            test_subject,
            exam_score,
            test_name,
            ps_ap_course_subject_code,
            ap_course_name,
            `data_source`,
            rn_highest,

            'ap' as score_source,
        from {{ ref("int_assessments__ap_assessments") }}
    )

/* college entrance Official (SAT, ACT, PSAT) */
select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "ca.student_number",
                "ca.score_type",
                "ca.test_date",
                "ca.rn_highest",
                "ca.test_type",
            ]
        )
    }} as assessment_score_key,

    {{ student_key("ca.student_number", nullable=true) }} as student_key,

    {{
        assessment_administration_key(
            "'college'",
            "ca.score_type",
            "ca.test_date",
            "ca.academic_year",
            "cast(null as string)",
            "ca.administration_round",
            "cast(null as int64)",
            "ca.test_type",
        )
    }} as assessment_administration_key,

    ca.test_date as test_date_key,

    ca.scale_score,
    ca.rn_highest as `rank`,
    ca.max_scale_score,
    ca.superscore,
    ca.running_max_scale_score,

    cast(null as string) as proficiency_level,

    -- TODO(#4045): extract College Board benchmarks to a lookup table.
    -- Section benchmarks (EBRW/Math) and Combined College-Ready totals per
    -- rpt_tableau__college_assessment_dashboard_benchmark_calcs. ACT and
    -- subscore rows (Math Test / Reading Test) have no benchmark; leave NULL.
    case
        ca.score_type
        when 'sat_ebrw'
        then ca.scale_score >= 480
        when 'sat_math'
        then ca.scale_score >= 530
        when 'sat_total_score'
        then ca.scale_score >= 1010
        when 'psat10_ebrw'
        then ca.scale_score >= 430
        when 'psat10_math_section'
        then ca.scale_score >= 480
        when 'psat10_total'
        then ca.scale_score >= 910
        when 'psatnmsqt_ebrw'
        then ca.scale_score >= 430
        when 'psatnmsqt_math_section'
        then ca.scale_score >= 480
        when 'psatnmsqt_total'
        then ca.scale_score >= 910
        when 'psat89_ebrw'
        then ca.scale_score >= 410
        when 'psat89_math_section'
        then ca.scale_score >= 450
        when 'psat89_total'
        then ca.scale_score >= 860
    end as is_mastery,

    case
        when ca.scale_score >= b.college_ready_min_score
        then 'College-Ready'
        when ca.scale_score >= b.hs_grad_ready_min_score
        then 'HS Grad-Ready'
        when b.college_ready_min_score is not null
        then 'No Benchmark Met'
    end as benchmark_tier,
from college_assessments as ca
left join
    {{ ref("int_assessments__college_benchmarks") }} as b
    on ca.test_type = b.test_type
    and ca.scope = b.scope
    and ca.subject_area = b.subject_area
    -- every sitting is held to this year's benchmarks, as CARAT reports them
    and b.academic_year = {{ var("current_academic_year") }}

union all

/* college entrance Practice (mock SAT/ACT) */
select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "pa.student_number",
                "pa.scope",
                "pa.test_date",
                "pa.rn_highest",
                "pa.test_type",
            ]
        )
    }} as assessment_score_key,

    {{ student_key("pa.student_number", nullable=true) }} as student_key,

    {{
        assessment_administration_key(
            "'college'",
            "pa.module_code",
            "pa.test_date",
            "pa.academic_year",
            "null",
            "pa.administration_round",
            "null",
            "pa.test_type",
        )
    }} as assessment_administration_key,

    pa.test_date as test_date_key,

    cast(pa.scale_score as numeric) as scale_score,

    pa.rn_highest as `rank`,

    cast(null as numeric) as max_scale_score,
    cast(null as numeric) as superscore,
    cast(null as numeric) as running_max_scale_score,

    cast(null as string) as proficiency_level,

    case
        when pa.scope = 'SAT' and pa.subject_area = 'Math'
        then pa.scale_score >= 530
        when pa.scope = 'SAT' and pa.subject_area = 'Combined'
        then pa.scale_score >= 1010
    end as is_mastery,

    case
        when pa.scale_score >= b.college_ready_min_score
        then 'College-Ready'
        when pa.scale_score >= b.hs_grad_ready_min_score
        then 'HS Grad-Ready'
        when b.college_ready_min_score is not null
        then 'No Benchmark Met'
    end as benchmark_tier,
from practice_assessments as pa
left join
    {{ ref("int_assessments__college_benchmarks") }} as b
    on pa.test_type = b.test_type
    and pa.scope = b.scope
    and pa.subject_area = b.subject_area
    -- every sitting is held to this year's benchmarks, as CARAT reports them
    and b.academic_year = {{ var("current_academic_year") }}

union all

/* AP exams */
select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "ap.student_number",
                "ap.ap_course_name",
                "ap.academic_year",
                "ap.rn_highest",
            ]
        )
    }} as assessment_score_key,

    {{ student_key("ap.student_number", nullable=true) }} as student_key,

    {{
        assessment_administration_key(
            "'ap'",
            "ap.ps_ap_course_subject_code",
            "cast(null as date)",
            "ap.academic_year",
            "cast(null as string)",
            "cast(null as string)",
            "cast(null as int64)",
            "cast(null as string)",
        )
    }} as assessment_administration_key,

    cast(null as date) as test_date_key,

    cast(ap.exam_score as numeric) as scale_score,

    ap.rn_highest as `rank`,

    cast(null as numeric) as max_scale_score,
    cast(null as numeric) as superscore,
    cast(null as numeric) as running_max_scale_score,

    case
        when ap.exam_score >= 3 then 'Qualified' else 'Not Qualified'
    end as proficiency_level,

    ap.exam_score >= 3 as is_mastery,

    cast(null as string) as benchmark_tier,
from ap_assessments as ap
