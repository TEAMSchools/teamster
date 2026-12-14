-- depends_on: {{ ref("stg_kippadb__contact") }}
select id, school_specific_id__c,
from {{ source("kippadb", "contact") }}
where
    not isdeleted and school_specific_id__c is not null and kipp_region_name__c is null
