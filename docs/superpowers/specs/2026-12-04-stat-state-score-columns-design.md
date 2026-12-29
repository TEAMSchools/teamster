# STAT state score columns on the assessment scores fact

Date: 2026-12-04. Refs #6577 (Build State Testing Analysis Tool in Cube). Size:
a small change.

## Intent

The State Testing Analysis Tool (STAT, Tableau workbook 7102) breaks state test
results down by Below/Far Below, by the state file's student groups, and by 3-8
vs high school tests. Cube cannot, because
`fct_assessment_scores_enrollment_scoped` carries none of these for state rows.
This PR adds them to the fact. The Cube members follow in a separate PR
(Cristina's), which merges after this one.

## Goals

- State rows fill `performance_band_label_number`, `mastery_level` and
  `is_far_below`, so the existing Cube band measures (`count_students_banded`,
  `pct_students_at_level`, `pct_students_below`, `pct_students_far_below`) work
  for state tests.
- State rows carry a 3-8 vs HS test grade range.
- NJ state rows carry the state file's race/ethnicity, current multilingual
  learner, IEP and 504 values.

## Non-goals

- Cube members and their descriptions (the Cube PR).
- i-Ready 3-level placement and results type (deferred on #6577).
- STAT's own models, `rpt_tableau__state_assessments_dashboard` and its comps
  model: unchanged.
- The upstream NJGPA defect where level 2 ("Graduation Ready") carries
  `is_below_int = 1`. It needs its own fix; this design does not read
  `is_below_int`.
- `fct_assessment_scores_student_scoped`: it has no state rows, and Cube does
  not read it.
- Florida student groups: the Florida file has none, and they are not filled
  from Focus or PowerSchool.

## Anti-goals

- A second definition of "below" beside `mastery_level`.
- A new Google Sheet lookup.
- Any change to an internal (Illuminate, Focus) or vendor row's values.

## Constraints

- The band rule was decided December 1, 2026 by Anthony Walters with Marya
  Shukla (T&L), in "DDI Suite: band-to-level rule (decision memo for T&L)":
  At/Above is each assessment's mastery band and every band above it,
  Approaching is the band directly below it, and Below is every band lower. A
  rule built on fixed band numbers was considered and rejected. For state tests,
  the mastery band is the state's own proficiency cut.
- Student group values come from the state score file, not PowerSchool, so the
  numbers match NJDOE reporting. The multilingual learner flag is current MLs
  only (`lep_status`), matching STAT, as decided on #6577. It is not NJDOE's
  definition (current plus former MLs exited within 4 years).
- A12: logic the mart and STAT's model share lives in the domain int,
  `int_assessments__state_scores`.
- Mart rubric: R2 (no `lep` in a mart column), R3 (`is_` booleans).
- New student-level columns are tagged `config.meta.contains_pii: true`.
- The new mart columns are the data-model team's decision. The PR lists them
  under "Owner decisions" and carries the `needs-model-owner` label.

## Approaches

1. Chosen: compute the columns in `int_assessments__state_scores`, and select
   them in the fact's state branch. Each rule has one home that any model
   reading state scores can use.
2. Compute them in the fact's state branch. Rejected: the rules would live only
   in a mart, with no home other models share.
3. A Google Sheet lookup (test code to grade range, level to mastery level).
   Rejected: the state file already marks which levels are proficient, so the
   band rule needs no stored data. The high school list is 8 test codes that
   change only when NJ adds or retires a test, which does not justify another
   hand-kept sheet.
4. STAT's own B/FB rule (level 2 or lower; level 1 on NJGPA), as a separate flag
   or as `mastery_level` on state rows. Rejected: it is the fixed-band-number
   rule the December 1 decision turned down, and a separate flag would leave 2
   definitions of "below".

## Design

### Band columns

| Test                            | At/Above | Approaching | Below | Far Below |
| ------------------------------- | -------- | ----------- | ----- | --------- |
| NJSLA ELA/Math, PARCC           | L4-5     | L3          | L1-2  | L1        |
| NJSLA Science                   | L3-4     | L2          | L1    | L1        |
| Florida FAST, EOC, Science, FSA | L3-5     | L2          | L1    | L1        |
| NJGPA                           | L2       | none        | L1    | L1        |

- `performance_band_label_number` is the state's `performance_level`.
- `mastery_level` is At/Above when the row is proficient; Approaching when its
  level is directly below the test's lowest proficient level and that level is 3
  or higher; Below otherwise. A test whose lowest proficient level is 2 (NJGPA)
  has no Approaching band, so level 1 is Below (Anthony Walters, 2026-12-04).
- `is_far_below` is level 1 and not proficient.
- Known differences from STAT's workbook B/FB: Florida level 2 and NJSLA Science
  level 2 are Approaching here and B/FB in STAT. The Cube validation records
  them as a known difference, not a defect.

### Test grade range

- New column `test_grade_range`: `HS` when the test code is ALG02, GEO01, MATGP,
  ELA09, ELA10, ELA11, ELAGP or SCI11, or is ALG01 taken in grade 9 or higher;
  `3-8` otherwise. Null on internal and vendor rows.
- The grade is the state file's (`grade_level_when_assessed` for NJ,
  `test_grade` for Florida), not the enrollment grade STAT uses. Since 2018 the
  two disagree on fewer than 10 of about 2,900 Algebra I scores. No state test
  falls below grade 3.
- STAT's model keeps its own CASE: its preliminary-score branch reads
  `int_pearson__student_list_report`, not the int.

### Student groups

| Fact column (proposed)                  | From                                      | Type   |
| --------------------------------------- | ----------------------------------------- | ------ |
| `state_race_ethnicity`                  | `race_ethnicity`, the state's letter code | string |
| `is_state_current_multilingual_learner` | `lep_status`                              | bool   |
| `is_state_iep`                          | `iep_status = 'Has IEP'`                  | bool   |
| `is_state_504`                          | `is_504`                                  | bool   |

Null on Florida, internal and vendor rows. Race keeps the state's codes (my
call): the file's own values, decoded in Cube if a label is needed.

### Where it goes

- `int_assessments__state_scores`: add `mastery_level`, `is_far_below`,
  `test_grade_range` and an `is_iep` boolean from `iep_status`, with
  descriptions.
- `fct_assessment_scores_enrollment_scoped`: the state branch selects the int's
  columns in place of today's null pads and adds the 5 new columns. The internal
  and vendor branches pad the new columns with typed nulls (S17).
- The fact's YAML: describe and PII-tag the 5 new columns. Rewrite the
  `performance_band_label_number`, `mastery_level` and `is_far_below`
  descriptions, which say "Illuminate and Focus Assessments only".

### Side effect

Once state rows carry levels, a Cube query on the band measures that does not
filter by source includes state tests. Before merge, the builder lists the
current Cube users of those members (validation files, Cube-backed dashboards)
and says in the PR whether any changes.

## Left to the builder

- How the int finds each test's lowest proficient level: a window over the test,
  or upstream `is_approaching_int` after confirming it marks the same level on
  every test in the fact's window. It is not touched by the NJGPA defect, which
  is in `is_below_int`.
- A unit test on the int covering each row of the band table, NJGPA included,
  and the Algebra I grade split.
- Verification: a `--defer` dev build of the int and the fact; state row counts
  by `mastery_level` match the band table; internal and vendor rows unchanged on
  the 3 band columns.
