with
    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    responses as (
        select
            respondent_employee_number as employee_number,
            academic_year,
            term_code as survey_code,
            survey_response_id,
            date_submitted,
        from {{ ref("int_surveys__survey_submissions") }}
        where round_rn = 1
    ),

    deduplicate as (
        {{
            dbt_utils.deduplicate(
                relation="responses",
                partition_by="employee_number, academic_year, survey_code",
                order_by="date_submitted desc",
            )
        }}
    ),

    eligible_roster as (
        select
            sr.employee_number,
            sr.assignment_status,
            sr.formatted_name as preferred_name_lastfirst,
            sr.home_business_unit_name as business_unit,
            sr.home_work_location_name as `location`,
            sr.home_department_name as department,
            sr.job_title,
            sr.worker_original_hire_date as hire_date,
            sr.mail,
            sr.google_email,
            sr.reports_to_employee_number as report_to_employee_number,
            sr.reports_to_formatted_name as report_to_preferred_name_lastfirst,
            sr.survey_last_submitted_timestamp,
            sr.race_ethnicity,
            sr.gender_identity,
            sr.community_grew_up,
            sr.community_professional_exp,
            sr.languages_spoken,
            sr.additional_languages,
            sr.level_of_education,
            sr.undergraduate_school,
            sr.years_exp_outside_kipp,
            sr.years_teaching_in_njfl,
            sr.years_teaching_outside_njfl,
            sr.alumni_status,
            sr.relay_status,
            sr.path_to_education,
            sr.sam_account_name as samaccountname,

            mgr.home_work_location_name as manager_work_location,

            replace(
                lower(regexp_extract(sr.user_principal_name, r'[^@]+')), '-', ''
            ) as username,

            if(
                sr.home_work_location_grade_band in ('ES', 'MS', 'HS'),
                'School-based',
                'Not+school-based'
            ) as loc_type,

            -- intent to return surveys skip this wait; every other survey keeps it
            coalesce(sr.worker_rehire_date, sr.worker_original_hire_date)
            <= date_sub(current_date(), interval 3 week) as is_past_new_hire_wait,

            -- recruitment's leader lists for the round, from the setup page
            (
                sr.job_title in (
                    'Achievement Director',
                    'Assistant School Leader',
                    'Assistant School Leader, SPED',
                    'Assistant School Leader, School Culture',
                    'Associate Director',
                    'Associate Director of Academic Operations',
                    'Associate Director of School Operations',
                    'Dean of Students',
                    'Deputy Chief',
                    'Deputy Head of Schools',
                    'Director',
                    'Director Campus Operations',
                    'Director Math Achievement',
                    'Director of Social Work',
                    'Director School Operations',
                    'Head of Schools',
                    'Managing Director',
                    'Managing Director of Operations',
                    'Managing Director of School Operations',
                    'Managing Director of Teaching & Learning',
                    'School Leader',
                    'School Leader in Residence'
                )
                -- recruitment includes Deans in Miami only
                or (sr.job_title = 'Dean' and sr.home_business_unit_name = 'KIPP Miami')
            )
            and sr.home_department_name in (
                'KIPP Forward',
                'Marketing, Comms, and Enrollment',
                'Operations',
                'School Leadership',
                'School Support',
                'Special Education',
                'Student Support',
                'Teaching and Learning'
            )
            and sr.home_business_unit_name in (
                'TEAM Academy Charter School',
                'KIPP Cooper Norcross Academy',
                'KIPP Miami',
                'KIPP Paterson',
                'KIPP TEAM and Family Schools Inc.'
            ) as is_leader_role,
        from {{ ref("int_people__staff_roster") }} as sr
        left join
            {{ ref("int_people__staff_roster") }} as mgr
            on sr.reports_to_employee_number = mgr.employee_number
        where sr.assignment_status = 'Active' and sr.primary_indicator
    ),

    leader_population as (
        select
            r.employee_number, rt.academic_year, rt.code as survey_round, rt.is_current,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'Leader Intent to Return Survey'
            and rt.type = 'SURVEY'
        where r.is_leader_role
    ),

    final as (
        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'Staff Info & Certification Update' as survey,
            'Update Your Info' as `assignment`,

            replace(
                concat(
                    'https://docs.google.com/forms/d/e/',
                    '1FAIpQLSdxkHheRKAQQL5WjhbWwwGiC34weMX1LKcIDAt94cR78csfXw',
                    '/viewform',
                    '?usp=pp_url',
                    /* Name + ID */
                    '&entry.1744062351=',
                    r.preferred_name_lastfirst,
                    ' - ',
                    coalesce(r.location, ''),
                    ' (',
                    ltrim(cast(r.employee_number as string format '999999')),
                    ')',
                    /* Race/Ethnicity */
                    '&entry.1688914034=',
                    replace(coalesce(r.race_ethnicity, ''), ', ', '&entry.1688914034='),
                    /* gender identity */
                    '&entry.600247632=',
                    coalesce(r.gender_identity, ''),
                    /* Community Grew Up */
                    '&entry.2102492257=',
                    replace(
                        coalesce(r.community_grew_up, ''), ', ', '&entry.2102492257='
                    ),
                    /* Community Work Exp */
                    '&entry.1197736651=',
                    replace(
                        coalesce(r.community_professional_exp, ''),
                        ', ',
                        '&entry.1197736651='
                    ),
                    /* languages spoken */
                    '&entry.1551531542=',
                    replace(
                        coalesce(r.languages_spoken, ''), ',', '&entry.1551531542='
                    ),
                    /* additional languages */
                    '&entry.53823493=',
                    coalesce(r.additional_languages, ''),
                    /* level of education */
                    '&entry.928329961=',
                    coalesce(r.level_of_education, ''),
                    /* undergraduate school */
                    '&entry.844913390=',
                    -- trunk-ignore(sqlfluff/CV10)
                    coalesce(replace(r.undergraduate_school, "'", ""), ''),
                    /* years outside of kipp */
                    '&entry.2136123484=',
                    coalesce(cast(r.years_exp_outside_kipp as string), ''),
                    /* years teaching njfl */
                    '&entry.2038589601=',
                    coalesce(cast(r.years_teaching_in_njfl as string), ''),
                    /* years outside njfl */
                    '&entry.1922494504=',
                    coalesce(cast(r.years_teaching_outside_njfl as string), ''),
                    /* alumni status */
                    '&entry.1216415935=',
                    coalesce(r.alumni_status, ''),
                    /* relay status */
                    '&entry.553510009=',
                    coalesce(r.relay_status, ''),
                    /* path to education' */
                    '&entry.1130804124=',
                    replace(
                        coalesce(r.path_to_education, ''), ',', '&entry.1130804124='
                    ),
                    if(
                        r.job_title in (
                            'Teacher',
                            'Teacher ESL',
                            'Learning Specialist',
                            'Licensed Practical Nurse',
                            'Registered Nurse'
                        ),
                        '&entry.1444365185=Yes',
                        ''
                    )
                ),
                ' ',
                '+'
            ) as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'Staff Info & Certification Update'
        where r.is_past_new_hire_wait

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'Intent to Return Survey' as survey,
            'Complete Intent to Return Survey' as `assignment`,

            -- trunk-ignore(sqlfluff/LT05)
            'https://docs.google.com/forms/d/e/1FAIpQLSerLfKQhyeRGIWNBRTyYHfefnuCmveUCKQ-nt3qaeJrq96w3A/viewform?usp=pp_url&entry.927104043='
            as link,

        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'Intent to Return Survey'
        left join
            leader_population as lp
            on r.employee_number = lp.employee_number
            and rt.academic_year = lp.academic_year
        where
            r.business_unit <> 'KIPP TEAM and Family Schools Inc.'
            and lp.employee_number is null

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            lp.academic_year,
            lp.survey_round,
            lp.is_current,

            'Leader Intent to Return Survey' as survey,
            'Complete Leader Intent to Return Survey' as `assignment`,

            -- trunk-ignore(sqlfluff/LT05)
            'https://docs.google.com/forms/d/e/1FAIpQLSdjfdSX21xtoS6NqQD8rEnuUC97CPHAr36e0oaCo6OuChg98A/viewform'
            as link,
        from eligible_roster as r
        inner join leader_population as lp on r.employee_number = lp.employee_number

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'KTAF Support Survey' as survey,
            'Complete KTAF Support Survey' as `assignment`,

            -- trunk-ignore(sqlfluff/LT05)
            'https://docs.google.com/forms/d/e/1FAIpQLSfMM4t9aoSZomoYWZfghSDNnmHTtFIV5cUf_yvTZaUlz5Kz2A/viewform?usp=sf_link'
            as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'KTAF Support Survey'
        where
            r.is_past_new_hire_wait
            and (
                r.job_title in ('Executive Director', 'Managing Director of Operations')
                or (
                    r.business_unit <> 'KIPP TEAM and Family Schools Inc.'
                    and (
                        r.job_title like '%Leader%'
                        or r.job_title like '%Head%'
                        or r.job_title = 'School Operations Manager'
                    )
                )
                or (
                    r.business_unit <> 'KIPP TEAM and Family Schools Inc.'
                    and r.job_title like '%Director%'
                    and r.department in (
                        'Operations',
                        'KIPP Forward',
                        'Special Education',
                        'School Support'
                    )
                )
            )

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'Manager Survey' as survey,
            concat(
                r.report_to_preferred_name_lastfirst,
                ' - ',
                r.manager_work_location,
                ' (',
                safe_cast(r.report_to_employee_number as string),
                ')'
            ) as `assignment`,

            coalesce(
                concat(
                    -- trunk-ignore(sqlfluff/LT05)
                    'https://docs.google.com/forms/d/e/1FAIpQLSe9thH3gWfdPLWVtI7gTimKqFO4xjcSr8-Htq-pPhzccxf6dw/viewform?usp=pp_url&entry.1442315056=',
                    r.preferred_name_lastfirst,
                    '+-+',
                    r.location,
                    '+(',
                    safe_cast(r.employee_number as string),
                    ')',
                    '&entry.828009527=',
                    r.report_to_preferred_name_lastfirst,
                    ' - ',
                    r.manager_work_location,
                    ' (',
                    safe_cast(r.report_to_employee_number as string),
                    ')'
                ),
                -- trunk-ignore(sqlfluff/LT05)
                'https://docs.google.com/forms/d/e/1FAIpQLSe9thH3gWfdPLWVtI7gTimKqFO4xjcSr8-Htq-pPhzccxf6dw/viewform?usp=pp_url'
            ) as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'Manager Survey'
        where r.is_past_new_hire_wait

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'Support Survey' as survey,
            'Complete Your Support Survey' as `assignment`,

            concat(
                -- trunk-ignore(sqlfluff/LT05)
                'https://docs.google.com/forms/d/e/1FAIpQLSf-KQi1iI4gEhilQABKe8gTHtb7wPHuJHG0i_ZX6Bln1JiwwA/viewform?usp=pp_url&entry.1442315056=',
                r.preferred_name_lastfirst,
                '+-+',
                r.location,
                '+(',
                safe_cast(r.employee_number as string),
                ')',
                '&entry.828009527=',
                r.loc_type
            ) as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'Support Survey'
        where r.is_past_new_hire_wait

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'School Community Diagnostic' as survey,
            'Complete the School Community Diagnostic' as `assignment`,
            -- trunk-ignore(sqlfluff/LT05)
            'https://docs.google.com/forms/d/e/1FAIpQLSfozw5B8DP9jKhf_mA5JhtwfLdziZwVsjDFCJtfs2nJnQlWXA/viewform?usp=sf_link'
            as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'School Community Diagnostic Staff Survey'
        where r.loc_type = 'School-based' and r.is_past_new_hire_wait

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'TNTP Insight Survey' as survey,
            -- trunk-ignore(sqlfluff/LT05)
            'Complete TNTP Insight Survey (Note: link is only accessible via your email)'
            as `assignment`,
            -- trunk-ignore(sqlfluff/LT05)
            'https://teamschools.zendesk.com/hc/en-us/articles/22601310814999-How-to-Access-the-TNTP-Insight-and-Gallup-Surveys'
            as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on rt.name = 'TNTP Insight Survey'
        where r.is_past_new_hire_wait

        union all

        select
            r.employee_number,
            r.assignment_status,
            r.preferred_name_lastfirst,
            r.business_unit,
            r.location,
            r.department,
            r.job_title,
            r.hire_date,
            r.mail,
            r.google_email,
            r.report_to_employee_number,
            r.report_to_preferred_name_lastfirst,
            r.samaccountname,
            r.username,

            rt.academic_year,
            rt.code as survey_round,
            rt.is_current,

            'Gallup Q12 Survey' as survey,
            'Complete Gallup Q12 Survey (Note: link is only accessible via your email)'
            as `assignment`,
            -- trunk-ignore(sqlfluff/LT05)
            'https://teamschools.zendesk.com/hc/en-us/articles/22601310814999-How-to-Access-the-TNTP-Insight-and-Gallup-Surveys'
            as link,
        from eligible_roster as r
        inner join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on current_date('America/New_York') between rt.start_date and rt.end_date
            and rt.name = 'Gallup Q12 Survey'
        where r.is_past_new_hire_wait
    )

select
    f.employee_number,
    f.assignment_status,
    f.preferred_name_lastfirst,
    f.business_unit,
    f.location,
    f.department,
    f.job_title,
    f.hire_date,
    f.mail,
    f.google_email,
    f.report_to_employee_number,
    f.report_to_preferred_name_lastfirst,
    f.samaccountname,
    f.username,
    f.academic_year,
    f.survey_round,
    f.is_current,
    f.survey,
    f.assignment,
    f.link,

    case
        when f.survey in ('TNTP Insight Survey', 'Gallup Q12 Survey')
        then null
        when resp.survey_response_id is not null
        then 1
        else 0
    end as completion,
from final as f
left join
    deduplicate as resp
    on f.employee_number = resp.employee_number
    and f.academic_year = resp.academic_year
    and f.survey_round = resp.survey_code
