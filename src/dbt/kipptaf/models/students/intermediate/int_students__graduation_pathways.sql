select
    s.student_number,

    gp._dbt_source_project,
    gp.discipline,
    gp.values_column as graduation_pathway_code,
    gp.is_iep_eligible as is_graduation_iep_exempt,
from {{ ref("int_powerschool__s_nj_stu_x_unpivot") }} as gp
inner join
    {{ ref("stg_powerschool__students") }} as s
    on gp.studentsdcid = s.dcid
    and gp._dbt_source_project = s._dbt_source_project
where gp.value_type = 'Graduation Pathway'
