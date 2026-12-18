with
    -- the 3 files hold every Pearson row except NJGPA, whose staging drops these
    -- fields
    pearson_student_groups as (
        select
            _dbt_source_project,
            studenttestuuid,
            economicdisadvantagestatus as economic_disadvantage_status,

            true as has_nj_ml_status_field,

            coalesce(njmlstatus, njelstatus) as nj_ml_status,
            coalesce(gender, sex) as gender,
        from {{ ref("stg_pearson__njsla") }}

        union all

        select
            _dbt_source_project,
            studenttestuuid,
            economicdisadvantagestatus as economic_disadvantage_status,

            true as has_nj_ml_status_field,

            coalesce(njmlstatus, njelstatus) as nj_ml_status,
            coalesce(gender, sex) as gender,
        from {{ ref("stg_pearson__njsla_science") }}

        union all

        select
            _dbt_source_project,
            studenttestuuid,
            economicdisadvantagestatus as economic_disadvantage_status,

            false as has_nj_ml_status_field,

            njelstatus as nj_ml_status,
            coalesce(gender, sex) as gender,
        from {{ ref("stg_pearson__parcc") }}
    ),

    pearson as (
        select
            p.*,
            g.has_nj_ml_status_field,
            g.nj_ml_status,
            g.economic_disadvantage_status,
            g.gender,
        from {{ ref("int_pearson__all_assessments") }} as p
        left join
            pearson_student_groups as g
            on p._dbt_source_project = g._dbt_source_project
            and p.studenttestuuid = g.studenttestuuid
    ),

    unioned as (
        select
            _dbt_source_relation,
            academic_year,
            `admin` as administration_round,
            administration_period,
            aligned_iep_status,
            aligned_performance_band_group,
            aligned_subject,
            aligned_test_code,
            americanindianoralaskanative as american_indian_or_alaska_native,
            asian,
            assessment_name,
            assessment_type,
            assessment_version,
            assessmentgrade as assessment_grade,
            assessmentyear as assessment_year,
            blackorafricanamerican as black_or_african_american,
            discipline,
            district_state,
            englishlearnerel as multilingual_learner,
            firstname as first_name,
            gradelevelwhenassessed as grade_level_when_assessed,
            hispanicorlatinoethnicity as hispanic_or_latino_ethnicity,
            iep_status,
            is_504,
            is_approaching_int,
            is_below_int,
            is_bl_fb,
            is_proficient,
            is_proficient_int,
            lastorsurname as last_or_surname,
            lep_status,
            localstudentidentifier as student_number,
            module_code,
            nativehawaiianorotherpacificislander
            as native_hawaiian_or_other_pacific_islander,
            njsla_aggregated_proficiency as aggregated_proficiency,
            njsla_performance_band_group_label as performance_band_group_label,
            `period`,
            race_ethnicity,
            results_type,
            statestudentidentifier as state_student_id,
            studenttestuuid as student_test_uuid,
            studentwithdisabilities as student_with_disabilities,
            `subject` as raw_subject,
            subject_area,
            test_date,
            test_grade,
            testcode as test_code,
            testperformancelevel as performance_level,
            testperformancelevel_text as performance_level_label,
            testscalescore as scale_score,
            testscorecomplete as test_score_complete,
            twoormoreraces as two_or_more_races,
            white,
            aligned_aggregate_ethnicity,
            _dbt_source_project,

            cast(null as int64) as student_growth_percentile,
            nj_ml_status,
            economic_disadvantage_status,
            gender,
            has_nj_ml_status_field,

            case
                economic_disadvantage_status when 'Y' then true when 'N' then false
            end as is_economically_disadvantaged,
        from pearson

        union all

        select
            _dbt_source_relation,
            academic_year,
            administration_round,
            administration_period,
            aligned_iep_status,
            aligned_performance_band_group,
            aligned_subject,
            aligned_test_code,
            american_indian_or_alaska_native,
            asian,
            assessment_name,
            assessment_type,
            assessment_version,
            assessment_grade,
            assessment_year,
            black_or_african_american,
            discipline,
            district_state,
            multilingual_learner,
            first_name,
            grade_level_when_assessed,
            hispanic_or_latino_ethnicity,
            iep_status,
            is_504,
            is_approaching_int,
            is_below_int,
            is_bl_fb,
            is_proficient,
            is_proficient_int,
            last_or_surname,
            lep_status,
            student_number,
            module_code,
            native_hawaiian_or_other_pacific_islander,
            aggregated_proficiency,
            performance_band_group_label,
            `period`,
            race_ethnicity,
            results_type,
            state_student_id,
            student_test_uuid,
            student_with_disabilities,
            raw_subject,
            subject_area,
            test_date,
            test_grade,
            test_code,
            performance_level,
            performance_level_label,
            scale_score,
            test_score_complete,
            two_or_more_races,
            white,
            aligned_aggregate_ethnicity,
            _dbt_source_project,
            student_growth_percentile,
            nj_ml_status,
            economic_disadvantage_status,
            gender,

            true as has_nj_ml_status_field,

            case
                economic_disadvantage_status when 'Y' then true when 'N' then false
            end as is_economically_disadvantaged,
        from {{ ref("int_cambium__all_assessments") }}
    ),

    statused as (
        select
            *,

            case
                when nj_ml_status = 'Y'
                then 'Current'
                when nj_ml_status in ('F1', 'F2', 'F3', 'F4')
                then 'Exited within 4 years'
                -- a current learner the file left without a status
                when multilingual_learner = 'Y'
                then 'Current'
                when has_nj_ml_status_field
                then 'Not ML'
                when multilingual_learner is not null
                then 'Not ML'
            end as multilingual_learner_status,
        from unioned
    )

select
    u._dbt_source_relation,
    u.academic_year,
    u.administration_round,
    u.administration_period,
    u.aligned_iep_status,
    u.aligned_performance_band_group,
    u.aligned_subject,
    u.aligned_test_code,
    u.american_indian_or_alaska_native,
    u.asian,
    u.assessment_name,
    u.assessment_type,
    u.assessment_version,
    u.assessment_grade,
    u.assessment_year,
    u.black_or_african_american,
    u.discipline,
    u.district_state,
    u.multilingual_learner,
    u.first_name,
    u.grade_level_when_assessed,
    u.hispanic_or_latino_ethnicity,
    u.iep_status,
    u.is_504,
    u.is_approaching_int,
    u.is_below_int,
    u.is_bl_fb,
    u.is_proficient,
    u.is_proficient_int,
    u.last_or_surname,
    u.lep_status,
    u.module_code,
    u.native_hawaiian_or_other_pacific_islander,
    u.aggregated_proficiency,
    u.performance_band_group_label,
    u.`period`,
    u.race_ethnicity,
    u.results_type,
    u.student_test_uuid,
    u.student_with_disabilities,
    u.raw_subject,
    u.subject_area,
    u.test_date,
    u.test_grade,
    u.test_code,
    u.performance_level,
    u.performance_level_label,
    u.scale_score,
    u.test_score_complete,
    u.two_or_more_races,
    u.white,
    u.aligned_aggregate_ethnicity,
    u._dbt_source_project,
    u.student_growth_percentile,
    u.nj_ml_status,
    u.economic_disadvantage_status,
    u.gender,
    u.is_economically_disadvantaged,
    u.multilingual_learner_status,

    cast(u.state_student_id as string) as state_student_id,

    coalesce(x.student_number, u.student_number) as student_number,

    -- NJDOE counts current learners and learners exited within 4 years
    case
        when u.multilingual_learner_status in ('Current', 'Exited within 4 years')
        then 'ML'
        when u.multilingual_learner_status = 'Not ML'
        then 'Not ML'
    end as aligned_ml_status,
from statused as u
left join
    {{ ref("stg_google_sheets__pearson__student_crosswalk") }} as x
    on u.student_test_uuid = x.student_test_uuid
