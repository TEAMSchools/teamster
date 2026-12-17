-- grain projection, not dup-masking: the scaffold repeats each section's
-- thresholds on every grade's row
select distinct
    academic_year,
    expected_test_type as test_type,
    expected_scope as scope,
    expected_subject_area as subject_area,
    hs_grad_ready_min_score,
    college_ready_min_score,
from {{ ref("stg_google_sheets__kippfwd__scaffold") }}
where expected_score_category != 'Score Change' and college_ready_min_score is not null
