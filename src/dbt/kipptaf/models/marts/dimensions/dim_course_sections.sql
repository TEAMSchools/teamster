select
    {{
        dbt_utils.generate_surrogate_key(
            ["sec.sections_dcid", "sec._dbt_source_project"]
        )
    }} as course_section_key,

    {{
        dbt_utils.generate_surrogate_key(
            ["sec.courses_course_number", "sec._dbt_source_project"]
        )
    }} as course_key,

    sch.location_key,

    sec.sections_section_number as identifier,
    sec.sections_expression as period,
    sec.sections_room as room,
    sec.section_label,

from {{ ref("int_students__course_sections") }} as sec
left join
    {{ ref("int_students__schools") }} as sch
    on sec.sections_schoolid = sch.school_number
    and sec._dbt_source_project = sch._dbt_source_project
