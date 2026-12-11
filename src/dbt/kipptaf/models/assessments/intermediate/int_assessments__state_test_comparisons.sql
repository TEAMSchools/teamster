with
    comparisons as (
        select
            academic_year,
            aligned_test_code,
            school_level,
            region,
            comparison_entity,
            comparison_demographic_group,
            comparison_demographic_subgroup,
            total_proficient_students,
            total_students,
            percent_proficient,

            (percent_proficient is not null or total_students is not null)
            -- subgroups the comparisons never report
            and comparison_demographic_subgroup
            not in ('SE Accommodation', 'Blank') as is_comparable,

            case
                assessment_name
                when 'NJSLA'
                then 'state_nj_njsla'
                when 'NJGPA'
                then 'state_nj_njgpa'
                when 'NJSLA Science'
                then 'state_nj_njsla_science'
                when 'FAST'
                then 'state_fl_fast'
                when 'FSA'
                then 'state_fl_fsa'
                when 'Science'
                then 'state_fl_science'
                when 'EOC'
                then 'state_fl_eoc'
            end as assessment_type,

            case
                region
                when 'Newark'
                then 'TEAM'
                when 'Camden'
                then 'KCNA'
                when 'Paterson'
                then 'KPAT'
                when 'Miami'
                then 'KIPP_MIAMI'
            end as business_unit_code,
        from {{ ref("stg_google_sheets__state_test_comparison_demographics") }}
    )

select
    academic_year,
    aligned_test_code,
    school_level,
    region,
    comparison_entity,
    comparison_demographic_group,
    comparison_demographic_subgroup,
    total_proficient_students,
    total_students,
    percent_proficient,
    assessment_type,
    business_unit_code,
from comparisons
-- drops a misspelled test name or region; the staging warn tests list them
where is_comparable and assessment_type is not null and business_unit_code is not null
