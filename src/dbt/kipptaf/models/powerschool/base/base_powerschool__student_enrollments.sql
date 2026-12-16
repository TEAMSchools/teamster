-- Compatibility passthrough over int_extracts__student_enrollments, which
-- carries both SIS branches; this model exists so the consumers listed in #3999
-- keep resolving while they migrate. Disable it once they have. As a select *
-- view it keeps the column list it was created with: edit this file when the
-- upstream gains or loses a column, or Dagster never rebuilds it.
select
    *,

    -- the extract renames these; the sheets reading this view use the old names
    student_first_name as first_name,
    student_middle_name as middle_name,
    student_last_name as last_name,
    student_name as lastfirst,
    school as school_abbreviation,
    team as advisory_section_number,
    salesforce_id as salesforce_contact_id,
    college_match_gpa as salesforce_contact_college_match_display_gpa,
    contact_owner_name as salesforce_contact_owner_name,
    student_email as student_email_google,
    has_fafsa as salesforce_contact_df_has_fafsa,
    college_match_gpa_bands as salesforce_contact_college_match_gpa_band,
from {{ ref("int_extracts__student_enrollments") }}
