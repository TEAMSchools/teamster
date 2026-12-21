select
    academic_year,
    test_type,
    scope,
    subject_area,
    hs_grad_ready_min_score,
    college_ready_min_score,
from {{ ref("int_google_sheets__kippfwd__benchmarks") }}
where is_current_benchmark
