select
    *,

    safe_cast(regexp_extract(test_code, r'LIT(\d+)') as int) as round_number,

    regexp_extract(measure_standard, r'^[^_]*') as expected_measure_name_code,
    regexp_substr(measure_standard, r'_(.*?)_') as expected_measure_name,
    regexp_substr(measure_standard, r'[^_]+$') as expected_measure_standard,

    if(grade = 0, 'K', cast(grade as string)) as grade_level_text,

    if(admin_season in ('BOY', 'MOY', 'EOY'), 'Benchmark', 'PM') as assessment_type,

    assessment_include is null and pm_goal_include is null as is_tested,

    case
        admin_season when 'BOY' then 'BOY->MOY' when 'MOY' then 'MOY->EOY'
    end as matching_pm_season,

    -- same mapping as dim_regions.dagster_code_location; change both together
    case
        region
        when 'Newark'
        then 'kippnewark'
        when 'Camden'
        then 'kippcamden'
        when 'Miami'
        then 'kippmiami'
        when 'Paterson'
        then 'kipppaterson'
    end as code_location,

from {{ source("google_sheets", "src_google_sheets__dibels__expected_assessments") }}
