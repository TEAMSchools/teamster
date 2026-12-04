with
    all_grades as (
        select
            s.student_number,

            sg.schoolid,
            sg.academic_year,
            sg.course_number,
            sg.course_name,
            sg.earnedcrhrs as credit_hours,
            sg.percent as y1_grade_percent,
            sg.grade as y1_grade_letter,

            cast(null as float64) as mid_year_grade_percent,
            cast(null as string) as mid_year_grade_letter,

            sg.storecode as term,
            if(
                sg.schoolname = 'KIPP Newark Collegiate Academy',
                'Newark Collegiate Academy',
                sg.schoolname
            ) as schoolname,

            1 as is_stored,
        from {{ ref("stg_powerschool__storedgrades") }} as sg
        inner join
            {{ ref("stg_powerschool__students") }} as s
            on sg.studentid = s.id
            and sg._dbt_source_project = s._dbt_source_project
        where ifnull(sg.excludefromtranscripts, 0) = 0 and sg.storecode = 'Y1'

        union all

        select
            s.student_number,

            fg.schoolid,
            fg.yearid + 1990 as academic_year,
            fg.course_number,
            fg.course_name,
            fg.potential_credit_hours as credit_hours,
            fg.y1_percent_grade_adjusted as y1_grade_percent,
            fg.y1_letter_grade as y1_grade_letter,

            fg_q2.y1_percent_grade_adjusted as mid_year_grade_percent,
            fg_q2.y1_letter_grade as mid_year_grade_letter,

            'Y1' as term,

            if(
                fg.school_name = 'KIPP Newark Collegiate Academy',
                'Newark Collegiate Academy',
                fg.school_name
            ) as schoolname,

            0 as is_stored,
        from {{ ref("stg_powerschool__students") }} as s
        inner join
            {{ ref("base_powerschool__final_grades") }} as fg
            on s.id = fg.studentid
            and s._dbt_source_project = fg._dbt_source_project
            and fg.exclude_from_gpa = 0
            and current_date('{{ var("local_timezone") }}')
            between fg.termbin_start_date and fg.termbin_end_date
        left join
            {{ ref("base_powerschool__final_grades") }} as fg_q2
            on fg.studentid = fg_q2.studentid
            and fg.yearid = fg_q2.yearid
            and fg.course_number = fg_q2.course_number
            and fg._dbt_source_project = fg_q2._dbt_source_project
            /* the Q2 row's running Y1 is the mid-year grade */
            and fg_q2.storecode = 'Q2'
            and fg_q2.exclude_from_gpa = 0
        where s.grade_level >= 5
    )

    {{
        dbt_utils.deduplicate(
            relation="all_grades",
            partition_by="student_number, academic_year, schoolname, course_number, course_name",
            order_by="is_stored desc",
        )
    }}
