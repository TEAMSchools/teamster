-- depends_on: {{ ref("int_surveys__manager_survey_details") }}
select survey_response_key, count(*) as n_rows,
from {{ ref("fct_survey_responses") }}
group by survey_response_key
having n_rows > 1
