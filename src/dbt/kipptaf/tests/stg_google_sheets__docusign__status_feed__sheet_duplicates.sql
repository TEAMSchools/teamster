-- depends_on: {{ ref("stg_google_sheets__docusign__status_feed") }}
select envelope_id, count(*) as n_rows,
from {{ source("google_sheets", "src_google_sheets__docusign__status_feed") }}
where envelope_id is not null
group by envelope_id
having count(*) > 1
