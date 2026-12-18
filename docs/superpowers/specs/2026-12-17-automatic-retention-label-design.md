# Automatic Retention label on the Promotional Status Dashboard — Design

Issue: #6776. Builds on
[the policy engine design](2026-07-02-promo-status-policy-engine-design.md).

## Why

New Jersey K-8 policy retains a student automatically, with no summer school
option, in two cases: attendance below 70% of enrolled days, and, in Camden
grades 5–8, failing three or more core courses. On 12/17 C3 asked that these
students stand out on the Promotional Status Dashboard all year, as an early
warning for families. Margaret will also use the list for the year-end letters.
Report cards and DeansList keep today's "At-Risk for Retention" wording.

Owner's rule for this family: any rule that can live in the policy sheet lives
there. The dashboard shows what the sheet decides; it does not decide anything
itself.

## The gap this also closes

The policy sheet already flags the under-70% students Off-Track (rows added
12/17, live in prod). The dashboard hides them. Its display calc
(`Promo Status Detail`, and its twin `Promo Status HS Detail`) rebuilds the
status itself: a student Off-Track on attendance but On-Track academically shows
"On-Track (Attendance Warning)", whatever `promo_status_overall` says.

Measured 12/17 on `rpt_tableau__promo_status` (enrolled NJ K-8 students): 21 in
Q2 and 16 in Q1 are Off-Track in the data but show as "On-Track (Attendance
Warning)". DeansList shows them At-Risk. They reach the dashboard with the 12/18
extract refresh.

## Goals

- These students show "Automatic Retention" on the dashboard's roster and bars.
- The label comes from the policy sheet, so a later rule or label change is a
  sheet edit.
- An Off-Track student never shows as On-Track on the dashboard.

## Non-goals

- DeansList, report cards, and `rpt_deanslist__promo_status`: unchanged.
- Moving the rest of the workbook's display logic (the Warning labels, the HS
  routing) into dbt. That is approach C below, a possible follow-up.
- The workbook's unused calcs (`Is On-Track Int`, `Promo Status Detail (copy)`).
- Miami (excluded from the dashboard; #6265).

## Anti-goals

- A second copy of the 70% cutoff or the 3-course rule anywhere outside the
  sheet.
- Any change to who is Off-Track. The label renames how an Off-Track student is
  shown; the counts of On-Track and Off-Track students stay the same.

## Approaches

- **A. The sheet names the label, dbt carries it, the workbook shows it.**
  Picked. The rule and its label live only in the sheet. It costs two workbook
  edits and one Desktop step for the owner.
- **B. The workbook checks the rule itself** (grade ≤ 8 and attendance < 70%).
  One workbook edit and no dbt change, but the cutoff would live in two places,
  the drift that hid this rule. Rejected under the owner's rule.
- **C. dbt owns the whole display status**, and the workbook only shows it. This
  ends the drift for good, but it rewrites the Warning and HS Detail logic and
  is too big for the 12/22 due date. A possible follow-up.

## Design

### Policy sheet

- Rows 49–51 (Newark, Camden, Paterson; grades 0–8; overall group 3;
  `ada_term_running` less than 0.7) get `detail_label` "Automatic Retention".
- New row: 2026, Camden, grades 5–8, All, overall, group 4, `n_failing_core`
  `greater_than_or_equal` 3, `not_met`, "Automatic Retention". It changes no
  one's status, since group 2 (2+ core failures) already makes these students
  Off-Track. Its only job is to carry the label.

### dbt

- `int_students__promotional_status`: overall rule groups carry `detail_label`,
  as attendance groups do. A new column, `overall_status_detail`, holds the
  label of the lowest-numbered fired, labeled overall group. Otherwise it holds
  the `overall_status` text. This mirrors `attendance_status_hs_detail`.
- `rpt_tableau__promo_status`: passes it as `promo_status_overall_detail`
  (contract yml updated).
- Unit test: overall label precedence. A labeled group beats an unlabeled one;
  the lowest labeled group wins; with no label, the column falls back to the
  status. Existing `expect` rows gain the column.
- Descriptions: the stg `detail_label` description now says labels apply to
  attendance and overall groups. The int and rpt column descriptions are new.
- `rpt_deanslist__promo_status`: untouched.

### Workbook (Promotional Status Dashboard), via the `tableau-workbook-xml` loop

Edit 1 needs no new data and can ship first:

- In both display calcs, a Warning applies only when `promo_status_overall` is
  On-Track. The under-70% students then show Off-Track.
- In both display calcs, remove the "MS and 2+ core failures → Off-Track"
  branch. It copies sheet group 2; measured 12/17, every student it catches is
  already Off-Track on the sheet. With the guard in place, removing it changes
  no one's display.
- Side effect: a few out-of-district high-school-grade students (school level
  "OD", fewer than 10) who are Off-Track under the HS rules show Off-Track
  instead of "On-Track (Attendance Warning)". That is a correct fix.

Edit 2 runs after the dbt change is live in prod:

- The owner refreshes the data source in Desktop so the extract picks up
  `promo_status_overall_detail`, then republishes. Adding an extract column by
  XML is outside what the skill has verified.
- Both display calcs gain one branch after the exemption and manual-retention
  checks: when `promo_status_overall` is Off-Track and
  `promo_status_overall_detail` differs from "Off-Track", show
  `promo_status_overall_detail`. Any future sheet label then shows without a
  calc edit. Exempt students keep showing their exemption.
- Color "Automatic Retention" `#c85200`, the darker orange already used for
  "Already reached threshold", in both color maps. Roster shape `KPI/09.png`,
  the Off-Track icon.

Each edit follows the skill's loop. Pull fresh, write the assertion first, edit,
check, and repack. Publish a `ZZ-REVIEW` copy to a non-production project (asked
before the first publish) and render the roster and bars. Production publishes
only on the owner's explicit instruction and confirmation.

### Order of work

1. Workbook edit 1, pulled after the 12/18 refresh so the render shows the
   under-70% students.
2. Sheet labels and the Camden row. Overall labels are ignored until the dbt
   change ships, so this is safe in prod now, and it lets the dev build verify
   against the live sheet.
3. dbt PR (Closes #6776): SQL, yml, unit test, build and test, merge.
4. Owner refreshes the workbook's data source and republishes.
5. Workbook edit 2.

## Left to the builder

- Exact calc text and anchors in the `.twb`, including each worksheet's copy of
  the calc formulas.
- Where the new unit-test fixtures sit among the existing three tests.
- Render checks: which crops, and what the color sampling asserts.
