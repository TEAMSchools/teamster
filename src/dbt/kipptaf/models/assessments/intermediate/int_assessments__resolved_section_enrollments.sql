with
    candidates_subject as (
        select
            s.student_number,
            s.source,
            s.canonical_assessment_id,
            s.academic_year,
            s.administration_period,
            s.subject_area,
            s._dbt_source_project,
            s.source_type,
            s.score_grain_key,
            s.anchor_date,

            ce.cc_dcid,
            ce._dbt_source_project as cc_source_project,
            ce.last_enrolled_date,
            ce.powerschool_school_id,
            ce.region,
            ce.enrollment_academic_year,
            ce.grade_level,

            1 as tier,

            'subject_section' as resolution_type,
        from {{ ref("int_assessments__score_anchors") }} as s
        inner join
            {{ ref("int_assessments__course_enrollments") }} as ce
            on s.student_number = ce.student_number
            and s._dbt_source_project = ce._dbt_source_project
            and s.subject_area = ce.subject_area
            and s.anchor_date >= ce.cc_dateenrolled
            and s.anchor_date <= ce.last_enrolled_date
            -- only sections with a real course-enrollment row resolve to a
            -- dim_student_section_enrollments FK; synthetic ES-Writing (RHET)
            -- inventory rows carry cc_dcid = null and have no dim row
            and ce.cc_dcid is not null
    ),

    -- grain projection, not dup-masking
    resolved_subject_keys as (select distinct score_grain_key, from candidates_subject),

    scores_unresolved as (
        select
            s.*,

            -- TODO(#5715): source this from a public course-code crosswalk
            case
                s.subject_area
                when 'Text Study'
                then 'ELA'
                when 'Mathematics'
                then 'Math'
                when 'Science'
                then 'Science'
                when 'Civics'
                then 'Social Studies'
            end as discipline,
        from {{ ref("int_assessments__score_anchors") }} as s
        left join resolved_subject_keys as cs on s.score_grain_key = cs.score_grain_key
        where cs.score_grain_key is null
    ),

    candidates_discipline as (
        select
            s.student_number,
            s.source,
            s.canonical_assessment_id,
            s.academic_year,
            s.administration_period,
            s.subject_area,
            s._dbt_source_project,
            s.source_type,
            s.score_grain_key,
            s.anchor_date,

            ce.cc_dcid,
            ce._dbt_source_project as cc_source_project,
            ce.last_enrolled_date,
            ce.powerschool_school_id,
            ce.region,
            ce.enrollment_academic_year,
            ce.grade_level,

            2 as tier,

            'subject_section' as resolution_type,
        from scores_unresolved as s
        inner join
            {{ ref("int_assessments__course_enrollments") }} as ce
            on s.student_number = ce.student_number
            and s._dbt_source_project = ce._dbt_source_project
            and s.discipline = ce.discipline
            and s.anchor_date >= ce.cc_dateenrolled
            and s.anchor_date <= ce.last_enrolled_date
            and ce.cc_dcid is not null
        where s.source_type in ('state_nj', 'state_fl')
    ),

    candidates_homeroom as (
        select
            s.student_number,
            s.source,
            s.canonical_assessment_id,
            s.academic_year,
            s.administration_period,
            s.subject_area,
            s._dbt_source_project,
            s.source_type,
            s.score_grain_key,
            s.anchor_date,

            ce.cc_dcid,
            ce._dbt_source_project as cc_source_project,
            ce.last_enrolled_date,
            ce.powerschool_school_id,
            ce.region,
            ce.enrollment_academic_year,
            ce.grade_level,

            3 as tier,

            'homeroom' as resolution_type,
        from scores_unresolved as s
        inner join
            {{ ref("int_assessments__course_enrollments") }} as ce
            on s.student_number = ce.student_number
            and s._dbt_source_project = ce._dbt_source_project
            and ce.courses_credittype = 'HR'
            and s.anchor_date >= ce.cc_dateenrolled
            and s.anchor_date <= ce.last_enrolled_date
            and ce.cc_dcid is not null
    ),

    all_candidates as (
        select *,
        from candidates_subject

        union all

        select *,
        from candidates_discipline

        union all

        select *,
        from candidates_homeroom
    ),

    -- one section per score: prefer the subject section (tier 1), then the
    -- same-discipline section (tier 2), then homeroom (tier 3), then the
    -- section that ends latest among ties within a tier
    all_candidates_ranked as (
        select
            *,

            row_number() over (
                partition by score_grain_key
                order by tier asc, last_enrolled_date desc, cc_dcid desc
            ) as rn,
        from all_candidates
    ),

    resolved as (
        select
            student_number,
            source,
            canonical_assessment_id,
            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            source_type,
            resolution_type,

            cc_dcid,
            cc_source_project,
            powerschool_school_id,
            region,
            enrollment_academic_year,
            grade_level,
        from all_candidates_ranked
        where rn = 1
    )

select
    student_number,
    source,
    canonical_assessment_id,
    academic_year,
    administration_period,
    subject_area,
    _dbt_source_project,
    cc_source_project,
    source_type,
    resolution_type,

    -- the resolved section's school and region. Carried so consumers can resolve
    -- a score's reporting quarter from the score's OWN date (#4484); this model
    -- is one row per score GRAIN, so its anchor_date cannot stand in for the
    -- date of every score row sharing that grain.
    powerschool_school_id,
    region,
    enrollment_academic_year,
    grade_level,

    {{ dbt_utils.generate_surrogate_key(["cc_dcid", "cc_source_project"]) }}
    as student_section_enrollment_key,
from resolved
