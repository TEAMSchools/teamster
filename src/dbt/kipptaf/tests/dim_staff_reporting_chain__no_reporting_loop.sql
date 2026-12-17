-- one row per pair of staff who each sit above the other in the chain
select a.manager_staff_key, a.reportee_staff_key,
from {{ ref("dim_staff_reporting_chain") }} as a
inner join
    {{ ref("dim_staff_reporting_chain") }} as b
    on a.manager_staff_key = b.reportee_staff_key
    and a.reportee_staff_key = b.manager_staff_key
where a.depth > 0 and a.manager_staff_key < a.reportee_staff_key
