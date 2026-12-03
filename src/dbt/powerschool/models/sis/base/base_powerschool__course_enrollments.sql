with
    stint_exits as (
        -- grain projection, not dup-masking: one row per student, school, exit
        select distinct studentid, schoolid, exitdate,
        from {{ ref("int_powerschool__student_enrollment_union") }}
        where exitdate is not null
    ),

    flagged as (
        select
            {{
                dbt_utils.star(
                    from=ref("stg_powerschool__cc"),
                    relation_alias="cc",
                    prefix="cc_",
                )
            }},

            {{
                dbt_utils.star(
                    from=ref("base_powerschool__sections"), relation_alias="sec"
                )
            }},

            s.dcid as students_dcid,
            s.student_number as students_student_number,
            s.grade_level as students_grade_level,

            cc.sectionid >= 0
            or coalesce(cc.dateleft = s.exitdate, false) as is_kept_by_source,

            -- dateleft is the day after the last day in class
            se.studentid is not null
            or coalesce(cc.dateleft >= cr.max_calendardate, false) as is_stint_end,
        from {{ ref("stg_powerschool__cc") }} as cc
        inner join
            {{ ref("base_powerschool__sections") }} as sec
            on cc.abs_sectionid = sec.sections_id
        inner join {{ ref("stg_powerschool__students") }} as s on cc.studentid = s.id
        left join
            {{ ref("int_powerschool__calendar_rollup") }} as cr
            on cc.schoolid = cr.schoolid
            and cc.yearid = cr.yearid
            and s.track = cr.track
        left join
            stint_exits as se
            on cc.studentid = se.studentid
            and cc.schoolid = se.schoolid
            and cc.dateleft = se.exitdate
    ),

    stint_end_overlaps as (
        -- a stint-end row another surviving row in the same course covers
        select a.cc_dcid,
        from flagged as a
        inner join
            flagged as b
            on a.cc_studyear = b.cc_studyear
            and a.cc_course_number = b.cc_course_number
            and a.cc_dcid != b.cc_dcid
            and a.cc_dateenrolled < b.cc_dateleft
            and a.cc_dateleft > b.cc_dateenrolled
        where
            a.is_stint_end
            and not a.is_kept_by_source
            and (
                b.is_kept_by_source
                or (b.is_stint_end and a.cc_dateleft < b.cc_dateleft)
            )
        group by a.cc_dcid
    ),

    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    sub as (
        select
            f.* except (is_kept_by_source, is_stint_end),

            case
                when f.is_kept_by_source
                then false
                when f.is_stint_end and o.cc_dcid is null
                then false
                else true
            end as is_dropped_section,
        from flagged as f
        left join stint_end_overlaps as o on f.cc_dcid = o.cc_dcid
    ),

    dedupe_dateleft as (
        {{
            dbt_utils.deduplicate(
                relation="sub",
                partition_by="cc_studentid, cc_sectionid, cc_dateleft",
                order_by="is_dropped_section asc, cc_dateenrolled asc, cc_dcid desc",
            )
        }}
    ),

    dedupe_dateenrolled as (
        {{
            dbt_utils.deduplicate(
                relation="dedupe_dateleft",
                partition_by="cc_studentid, cc_sectionid, cc_dateenrolled",
                order_by="is_dropped_section asc, cc_dateleft desc, cc_dcid desc",
            )
        }}
    )

select
    -- trunk-ignore(sqlfluff/AM04): deduplicate resolves columns at run time
    *,

    if(
        avg(if(is_dropped_section, 1, 0)) over (
            partition by cc_studyear, cc_course_number
        )
        = 1.0,
        true,
        false
    ) as is_dropped_course,

    row_number() over (
        partition by cc_studyear, courses_credittype
        order by cc_termid desc, cc_dateenrolled desc, cc_dateleft desc, cc_dcid desc
    ) as rn_credittype_year,

    row_number() over (
        partition by cc_studyear, cc_course_number
        order by cc_termid desc, cc_dateenrolled desc, cc_dateleft desc, cc_dcid desc
    ) as rn_course_number_year,
from dedupe_dateenrolled
