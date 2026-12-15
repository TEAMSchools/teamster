with
    gradescale_max as (
        select gradescaleid, max(grade_points) as max_grade_points,
        from {{ ref("int_powerschool__gradescaleitem_lookup") }}
        group by gradescaleid
    ),

    grades_union as (
        select
            sg.studentid,
            sg.schoolid,
            sg.course_number,
            sg.academic_year,

            if(sg.excludefromgpa = 0, sg.potentialcrhrs, null) as potentialcrhrs,
            if(sg.excludefromgraduation = 0, sg.earnedcrhrs, null) as earnedcrhrs,
            if(sg.excludefromgpa = 0, sg.gpa_points, null) as gpa_points,
            if(
                sg.excludefromgpa = 0, sg.potentialcrhrs, null
            ) as potentialcrhrs_projected,
            if(
                sg.excludefromgraduation = 0, sg.earnedcrhrs, null
            ) as earnedcrhrs_projected,
            if(sg.excludefromgpa = 0, sg.gpa_points, null) as gpa_points_projected,
            if(
                sg.excludefromgpa = 0, sg.potentialcrhrs, null
            ) as potentialcrhrs_projected_s1,
            if(
                sg.excludefromgraduation = 0, sg.earnedcrhrs, null
            ) as earnedcrhrs_projected_s1,
            if(sg.excludefromgpa = 0, sg.gpa_points, null) as gpa_points_projected_s1,
            if(
                sg.excludefromgpa = 0, su.grade_points, null
            ) as gpa_points_projected_s1_unweighted,
            if(
                sg.excludefromgpa = 0
                and sg.credit_type in ('MATH', 'SCI', 'ENG', 'SOC'),
                sg.potentialcrhrs,
                null
            ) as potentialcrhrs_core,
            if(
                sg.excludefromgpa = 0
                and sg.credit_type in ('MATH', 'SCI', 'ENG', 'SOC'),
                sg.gpa_points,
                null
            ) as gpa_points_core,
            if(sg.excludefromgpa = 0, su.grade_points, null) as unweighted_grade_points,
            if(
                sg.excludefromgpa = 0, su.grade_points, null
            ) as unweighted_grade_points_projected,
            if(
                sg.excludefromgpa = 0, su.grade_points, null
            ) as gpa_points_projected_max_unweighted,
        from {{ ref("stg_powerschool__storedgrades") }} as sg
        left join
            {{ ref("int_powerschool__gradescaleitem_lookup") }} as su
            on sg.percent between su.min_cutoffpercentage and su.max_cutoffpercentage
            and sg.gradescale_name_unweighted = su.gradescale_name
        where sg.storecode = 'Y1'

        union all

        select
            fg.studentid,

            co.schoolid,

            fg.course_number,

            {{ var("current_academic_year") }} as academic_year,

            null as potentialcrhrs,
            null as earnedcrhrs,
            null as gpa_points,

            if(
                fg.y1_letter_grade is null, null, fg.potential_credit_hours
            ) as potentialcrhrs_projected,
            if(
                fg.y1_letter_grade not like 'F%', fg.potential_credit_hours, 0.0
            ) as earnedcrhrs_projected,
            fg.y1_grade_points as gpa_points_projected,

            null as potentialcrhrs_projected_s1,
            null as earnedcrhrs_projected_s1,
            null as gpa_points_projected_s1,
            null as gpa_points_projected_s1_unweighted,
            null as potentialcrhrs_core,
            null as gpa_points_core,
            null as unweighted_grade_points,

            fg.y1_grade_points_unweighted as unweighted_grade_points_projected,
            if(
                fg.y1_letter_grade is null, null, gsm_u.max_grade_points
            ) as gpa_points_projected_max_unweighted,
        from {{ ref("base_powerschool__final_grades") }} as fg
        inner join
            {{ ref("int_powerschool__student_enrollment_union") }} as co
            on fg.studentid = co.studentid
            and fg.yearid = co.yearid
            and co.rn_year = 1
        left join
            {{ ref("stg_powerschool__storedgrades") }} as sg
            on fg.studentid = sg.studentid
            and fg.course_number = sg.course_number
            and sg.academic_year = {{ var("current_academic_year") }}
            and sg.storecode = 'Y1'
        left join
            gradescale_max as gsm_u
            on fg.courses_gradescaleid_unweighted = gsm_u.gradescaleid
        where
            fg.exclude_from_gpa = 0
            /* ensures already stored grades are excluded */
            and sg.studentid is null
            and current_date('{{ var("local_timezone") }}')
            between fg.termbin_start_date and fg.termbin_end_date

        union all

        /* semester 1 == y1 as of q2 */
        select
            fg.studentid,

            co.schoolid,

            fg.course_number,

            co.academic_year,

            null as potentialcrhrs,
            null as earnedcrhrs,
            null as gpa_points,
            null as potentialcrhrs_projected,
            null as earnedcrhrs_projected,
            null as gpa_points_projected,

            if(
                fg.y1_letter_grade is null, null, fg.potential_credit_hours
            ) as potentialcrhrs_projected_s1,
            if(
                fg.y1_letter_grade not like 'F%', fg.potential_credit_hours, 0
            ) as earnedcrhrs_projected_s1,

            fg.y1_grade_points as gpa_points_projected_s1,
            fg.y1_grade_points_unweighted as gpa_points_projected_s1_unweighted,

            null as potentialcrhrs_core,
            null as gpa_points_core,
            null as unweighted_grade_points,
            null as unweighted_grade_points_projected,
            null as gpa_points_projected_max_unweighted,
        from {{ ref("base_powerschool__final_grades") }} as fg
        inner join
            {{ ref("int_powerschool__student_enrollment_union") }} as co
            on fg.studentid = co.studentid
            and fg.yearid = co.yearid
            and co.rn_year = 1
        left join
            {{ ref("stg_powerschool__storedgrades") }} as sg
            on fg.studentid = sg.studentid
            and fg.course_number = sg.course_number
            and sg.academic_year = {{ var("current_academic_year") }}
            and sg.storecode = 'Y1'
        where
            fg.yearid = {{ var("current_academic_year") - 1990 }}
            and fg.storecode = 'Q2'
            and fg.exclude_from_gpa = 0
            /* include only unstored current-year grades */
            and sg.studentid is null
    ),

    with_weighted_points as (
        /* numeric sums exactly, so points_rollup gives the same total in any
           row order and the 2-decimal GPA rounding never flips between runs */
        select
            studentid,
            academic_year,
            schoolid,

            cast(potentialcrhrs as numeric) as potentialcrhrs,
            cast(earnedcrhrs as numeric) as earnedcrhrs,
            cast(potentialcrhrs_projected as numeric) as potentialcrhrs_projected,
            cast(potentialcrhrs_projected_s1 as numeric) as potentialcrhrs_projected_s1,
            cast(potentialcrhrs_core as numeric) as potentialcrhrs_core,
            cast(earnedcrhrs_projected as numeric) as earnedcrhrs_projected,
            cast(earnedcrhrs_projected_s1 as numeric) as earnedcrhrs_projected_s1,
            cast(potentialcrhrs * gpa_points as numeric) as weighted_points,
            cast(
                potentialcrhrs * unweighted_grade_points as numeric
            ) as unweighted_points,
            cast(
                potentialcrhrs_core * gpa_points_core as numeric
            ) as weighted_points_core,
            cast(
                potentialcrhrs_projected * gpa_points_projected as numeric
            ) as weighted_points_projected,
            cast(
                potentialcrhrs_projected_s1 * gpa_points_projected_s1 as numeric
            ) as weighted_points_projected_s1,
            cast(
                potentialcrhrs_projected_s1
                * gpa_points_projected_s1_unweighted as numeric
            ) as weighted_points_projected_s1_unweighted,
            cast(
                potentialcrhrs_projected * unweighted_grade_points_projected as numeric
            ) as weighted_points_projected_unweighted,
            cast(
                potentialcrhrs_projected
                * gpa_points_projected_max_unweighted as numeric
            ) as unweighted_points_projected_max,
        from grades_union
    ),

    points_rollup as (
        select
            studentid,
            schoolid,

            sum(weighted_points) as weighted_points,
            sum(weighted_points_core) as weighted_points_core,
            sum(weighted_points_projected) as weighted_points_projected,
            sum(weighted_points_projected_s1) as weighted_points_projected_s1,
            sum(
                weighted_points_projected_s1_unweighted
            ) as weighted_points_projected_s1_unweighted,
            sum(
                weighted_points_projected_unweighted
            ) as weighted_points_projected_unweighted,
            sum(unweighted_points) as unweighted_points,
            sum(earnedcrhrs) as earned_credits_cum,
            sum(earnedcrhrs_projected) as earned_credits_cum_projected,
            sum(earnedcrhrs_projected_s1) as earned_credits_cum_projected_s1,
            sum(potentialcrhrs) as potentialcrhrs,
            sum(potentialcrhrs_core) as potentialcrhrs_core,
            sum(potentialcrhrs_projected) as potentialcrhrs_projected,
            sum(potentialcrhrs_projected_s1) as potentialcrhrs_projected_s1,

            sum(
                if(
                    academic_year < {{ var("current_academic_year") }},
                    earnedcrhrs,
                    potentialcrhrs
                )
            ) as potential_credits_cum,
            sum(
                if(
                    academic_year < {{ var("current_academic_year") }},
                    unweighted_points,
                    null
                )
            ) as unweighted_points_prior,
            sum(
                if(
                    academic_year < {{ var("current_academic_year") }},
                    potentialcrhrs,
                    null
                )
            ) as potentialcrhrs_prior,
            sum(
                if(
                    academic_year = {{ var("current_academic_year") }},
                    potentialcrhrs_projected,
                    null
                )
            ) as potentialcrhrs_current,
            sum(
                if(
                    academic_year = {{ var("current_academic_year") }},
                    unweighted_points_projected_max,
                    null
                )
            ) as unweighted_points_projected_max_current,
            sum(
                if(
                    academic_year = {{ var("current_academic_year") }}
                    and unweighted_points_projected_max is not null,
                    potentialcrhrs_projected,
                    null
                )
            ) as potentialcrhrs_current_max_known_unweighted,
        from with_weighted_points
        group by studentid, schoolid
    ),

    needed_gpa as (
        select
            *,

            -- the 3.0 cumulative target; an integer keeps the math numeric
            safe_divide(
                (3 * (coalesce(potentialcrhrs_prior, 0) + potentialcrhrs_current))
                - coalesce(unweighted_points_prior, 0),
                potentialcrhrs_current
            ) as gpa_needed_raw,

            /* a course whose gradescale max is unresolvable makes the true max
               unknowable — null the max (flag reads unknown) rather than
               understate it by keeping the course's credits in the
               denominator only */
            if(
                coalesce(potentialcrhrs_current_max_known_unweighted, 0)
                = coalesce(potentialcrhrs_current, 0),
                safe_divide(
                    unweighted_points_projected_max_current, potentialcrhrs_current
                ),
                null
            ) as gpa_max_current_raw,
        from points_rollup
    ),

    /* divide and round in numeric so a GPA exactly on x.xx5 always rounds
       half away from zero; float division can land just below it */
    gpa_rounded as (
        select
            *,

            round(safe_divide(weighted_points, potentialcrhrs), 2) as cumulative_y1_gpa,
            round(
                safe_divide(unweighted_points, potentialcrhrs), 2
            ) as cumulative_y1_gpa_unweighted,
            round(
                safe_divide(weighted_points_projected, potentialcrhrs_projected), 2
            ) as cumulative_y1_gpa_projected,
            round(
                safe_divide(weighted_points_projected_s1, potentialcrhrs_projected_s1),
                2
            ) as cumulative_y1_gpa_projected_s1,
            round(
                safe_divide(
                    weighted_points_projected_s1_unweighted, potentialcrhrs_projected_s1
                ),
                2
            ) as cumulative_y1_gpa_projected_s1_unweighted,
            round(
                safe_divide(
                    weighted_points_projected_unweighted, potentialcrhrs_projected
                ),
                2
            ) as cumulative_y1_gpa_projected_unweighted,
            round(
                safe_divide(weighted_points_core, potentialcrhrs_core), 2
            ) as core_cumulative_y1_gpa,
            round(gpa_needed_raw, 2) as gpa_needed_for_cumulative_3_0,
            round(gpa_max_current_raw, 2) as gpa_max_current,
        from needed_gpa
    )

select
    ng.studentid,
    ng.schoolid,

    s.dcid as students_dcid,
    s.student_number as students_student_number,

    sch.name as school_name,
    sch.abbreviation as school_abbreviation,
    sch.school_level,

    cast(ng.earned_credits_cum as float64) as earned_credits_cum,
    cast(ng.potential_credits_cum as float64) as potential_credits_cum,
    cast(ng.earned_credits_cum_projected as float64) as earned_credits_cum_projected,
    cast(
        ng.earned_credits_cum_projected_s1 as float64
    ) as earned_credits_cum_projected_s1,
    cast(ng.potentialcrhrs_projected as float64) as potential_gpa_credits_cum_projected,
    cast(ng.potentialcrhrs_current as float64) as potential_gpa_credits_current_year,
    cast(ng.cumulative_y1_gpa as float64) as cumulative_y1_gpa,
    cast(ng.cumulative_y1_gpa_unweighted as float64) as cumulative_y1_gpa_unweighted,
    cast(ng.cumulative_y1_gpa_projected as float64) as cumulative_y1_gpa_projected,
    cast(
        ng.cumulative_y1_gpa_projected_s1 as float64
    ) as cumulative_y1_gpa_projected_s1,
    cast(
        ng.cumulative_y1_gpa_projected_s1_unweighted as float64
    ) as cumulative_y1_gpa_projected_s1_unweighted,
    cast(
        ng.cumulative_y1_gpa_projected_unweighted as float64
    ) as cumulative_y1_gpa_projected_unweighted,
    cast(ng.core_cumulative_y1_gpa as float64) as core_cumulative_y1_gpa,
    cast(ng.gpa_needed_for_cumulative_3_0 as float64) as gpa_needed_for_cumulative_3_0,

    ng.gpa_needed_for_cumulative_3_0
    <= ng.gpa_max_current as is_cumulative_3_0_attainable,
from gpa_rounded as ng
inner join {{ ref("stg_powerschool__students") }} as s on ng.studentid = s.id
left join
    {{ ref("stg_powerschool__schools") }} as sch on ng.schoolid = sch.school_number
