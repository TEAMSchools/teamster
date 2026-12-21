with
    dibels_composite as (
        select student_number, academic_year, _dbt_source_project, proficiency_level,
        from {{ ref("int_assessments__benchmark_scores") }}
        where
            is_latest_in_year
            and module_code = 'Composite'
            and response_type = 'overall'
    )

select
    sy.academic_year,
    sy.discipline,
    sy.is_magoosh,
    sy.prior_year_scale_score as prior_year_state_test_scale_score,
    sy.prior_year_performance_level as prior_year_state_test_performance_level,
    sy.prior_year_fast_sublevel_number as prior_year_state_test_sublevel_number,
    sy.fast_dynamic_percentile_rank as prior_year_state_test_percentile_rank,

    {{
        dbt_utils.generate_surrogate_key(
            ["sy.student_number", "sy.academic_year", "sy.discipline"]
        )
    }} as student_subject_annual_key,

    {{ student_key("sy.student_number") }} as student_key,

    coalesce(
        sy.prior_year_aggregated_proficiency, 'No Test'
    ) as prior_year_state_test_proficiency,

    -- DIBELS is an ELA measure
    if(
        sy.discipline = 'ELA', db.proficiency_level, null
    ) as latest_dibels_composite_level,

    -- 2025 is the first year of the 4-bucket model; no assignment means Bucket 4
    if(sy.academic_year >= 2025, coalesce(ba.bucket, 'Bucket 4'), null) as bucket,

    -- Magoosh exempts its subject, and the SIPPS course exempts both
    sy.is_magoosh or sy.is_sipps as is_iready_exempt,

    -- Low 25: below the 25.5th percentile on last spring's FAST PM3
    if(sy.fast_dynamic_percentile_rank < .255, true, false) as is_prior_year_low_25,

    case
        -- the pathway code keeps only the current value, so past years are unknown
        when sy.academic_year != {{ var("current_academic_year") }}
        then null
        -- New Jersey graduation pathways do not apply in Miami
        when sy._dbt_source_project = 'kippmiami'
        then null
        -- no pathway code recorded means no IEP exemption
        else coalesce(gp.is_graduation_iep_exempt, false)
    end as is_graduation_iep_exempt,
from {{ ref("int_students__subject_years_scaffold") }} as sy
left join
    {{ ref("int_students__bucket_assignments") }} as ba
    on sy.student_number = ba.student_number
    and sy.academic_year = ba.academic_year
    and sy._dbt_source_project = ba._dbt_source_project
    and sy.bucket_subject = ba.`subject`
    and ba.rn_assignment_year_desc = 1
left join
    dibels_composite as db
    on sy.student_number = db.student_number
    and sy.academic_year = db.academic_year
    and sy._dbt_source_project = db._dbt_source_project
left join
    {{ ref("int_students__graduation_pathways") }} as gp
    on sy.student_number = gp.student_number
    and sy._dbt_source_project = gp._dbt_source_project
    and sy.discipline = gp.discipline
