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
            ce.cc_dateleft,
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
            and s.anchor_date < ce.cc_dateleft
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

            {{
                date_to_fiscal_year(
                    date_field="s.anchor_date", start_month=7, year_source="start"
                )
            }} as anchor_academic_year,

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
            ce.cc_dateleft,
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
            and s.anchor_date < ce.cc_dateleft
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
            ce.cc_dateleft,
            ce.powerschool_school_id,
            ce.region,
            ce.enrollment_academic_year,
            ce.grade_level,

            4 as tier,

            'homeroom' as resolution_type,
        from scores_unresolved as s
        inner join
            {{ ref("int_assessments__course_enrollments") }} as ce
            on s.student_number = ce.student_number
            and s._dbt_source_project = ce._dbt_source_project
            and ce.courses_credittype = 'HR'
            and s.anchor_date >= ce.cc_dateenrolled
            and s.anchor_date < ce.cc_dateleft
            and ce.cc_dcid is not null
    ),

    -- internal scores carry no academic year; their anchor date supplies it
    scores_unresolved_dated as (
        select
            student_number,
            source,
            canonical_assessment_id,
            academic_year,
            administration_period,
            subject_area,
            _dbt_source_project,
            source_type,
            score_grain_key,
            anchor_date,

            coalesce(academic_year, anchor_academic_year) as score_academic_year,
        from scores_unresolved
    ),

    -- tier 3: tested before the subject section started. Every same-subject
    -- section starting after the anchor date in the score's year and region
    next_sections as (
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
            ce.cc_dateenrolled,
            ce.cc_dateleft,
            ce.powerschool_school_id,
            ce.region,
            ce.enrollment_academic_year,
            ce.grade_level,
        from scores_unresolved_dated as s
        inner join
            {{ ref("int_assessments__course_enrollments") }} as ce
            on s.student_number = ce.student_number
            and s._dbt_source_project = ce._dbt_source_project
            and s.subject_area = ce.subject_area
            and s.score_academic_year = ce.enrollment_academic_year
            and s.anchor_date < ce.cc_dateenrolled
            and ce.cc_dcid is not null
    ),

    next_section_starts as (
        select score_grain_key, min(cc_dateenrolled) as cc_dateenrolled,
        from next_sections
        group by score_grain_key
    ),

    -- the first of those sections; the ranking below breaks a same-day tie
    candidates_next_section as (
        select
            n.student_number,
            n.source,
            n.canonical_assessment_id,
            n.academic_year,
            n.administration_period,
            n.subject_area,
            n._dbt_source_project,
            n.source_type,
            n.score_grain_key,
            n.anchor_date,
            n.cc_dcid,
            n.cc_source_project,
            n.cc_dateleft,
            n.powerschool_school_id,
            n.region,
            n.enrollment_academic_year,
            n.grade_level,

            3 as tier,

            'subject_section' as resolution_type,
        from next_sections as n
        inner join
            next_section_starts as f
            on n.score_grain_key = f.score_grain_key
            and n.cc_dateenrolled = f.cc_dateenrolled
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

        union all

        select *,
        from candidates_next_section
    ),

    -- one section per score: prefer the subject section (tier 1), then the
    -- same-discipline section (tier 2), then the next subject section (tier 3),
    -- then homeroom as the last resort (tier 4), then the section that ends
    -- latest among ties within a tier
    all_candidates_ranked as (
        select
            *,

            row_number() over (
                partition by score_grain_key
                order by tier asc, cc_dateleft desc, cc_dcid desc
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
