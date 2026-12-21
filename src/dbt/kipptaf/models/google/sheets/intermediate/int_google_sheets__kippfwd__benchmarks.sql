with
    benchmarks as (
        select
            academic_year,
            hs_grad_ready_min_score,
            college_ready_min_score,

            expected_test_type as test_type,
            expected_scope as scope,
            expected_subject_area as subject_area,

            max(
                if(
                    academic_year <= {{ var("current_academic_year") }},
                    academic_year,
                    null
                )
            ) over (
                partition by expected_test_type, expected_scope, expected_subject_area
            ) as latest_academic_year,
        from {{ ref("stg_google_sheets__kippfwd__scaffold") }}
        where
            expected_score_category != 'Score Change'
            and college_ready_min_score is not null
    )

select
    academic_year,
    test_type,
    scope,
    subject_area,
    hs_grad_ready_min_score,
    college_ready_min_score,

    coalesce(academic_year = latest_academic_year, false) as is_current_benchmark,
from benchmarks
