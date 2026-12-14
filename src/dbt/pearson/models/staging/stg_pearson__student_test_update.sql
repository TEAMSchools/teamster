select * except (source_file_name),
from {{ source("pearson", "src_pearson__student_test_update") }}
