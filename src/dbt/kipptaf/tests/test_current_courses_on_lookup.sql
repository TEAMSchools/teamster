select distinct cc_course_number,
from {{ ref("int_students__course_enrollments") }}
where
    cc_academic_year = {{ var("current_academic_year") }}
    and illuminate_subject_area is null
