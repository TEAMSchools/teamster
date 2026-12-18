---
paths:
  - "**/src/dbt/kipptaf/models/marts/**"
---

# dbt marts

Loads on the first read under kipptaf `models/marts/`. The section between the
snippet markers is published on `docs/reference/dbt-conventions.md`, right after
the architecture rules. Mart operations (hash-change discipline,
materialization, FK declarations, pre-merge checklist):
`src/dbt/kipptaf/models/marts/CLAUDE.md`. Nullable FK hashing:
`.claude/rules/dbt-sql.md` → _Nullable surrogate keys_.

<!-- --8<-- [start:marts] -->

## Marts

Dimensional marts (star schema) are consumed by Cube, Tableau, and the `rpt_`
layer. Bridge models (`bridge_*`) resolve a many-to-many relationship. They have
4 uses: link 2 dimensions, link a fact to a group of dimension rows, list every
path through a ragged hierarchy, or record who was expected to have an event (an
expectation row: `bridge_assessment_expectations_student_scoped`). A bridge
whose relationship changes over time carries effective dates, like a type 2
dimension.

### Grain

The bullets run in the order a new mart is reviewed: what kind of model it is,
whether its grain already exists, its name, its keys, then its columns.

- Fact or dimension. Each FK on a fact row names at most 1 row of its dimension
  or parent fact (_Parent-fact inheritance_), so a dimension is only something
  each event row carries a key to at most 1 row of. Rows of measures about a
  population that no event rows here hold (published comparison figures such as
  a state's proficiency rate) are a fact; a rate computed from KTAF's own fact
  rows is a Cube measure (_Every column has a reader_), and a published cut
  score is a decode (_Goal or decode_ below). Classify by that test, not by an
  existing model's `dim_` or `fct_` prefix.
- 1 fact per grain. Before adding a fact, check whether an existing fact has its
  grain and keys (`fct_assessment_scores_enrollment_scoped` holds 1 row per
  score sat, for every source). If one does, add the values there under
  source-agnostic names (R1). A value that applies to 1 source is null on the
  others, and its description says which; a sparse column is not a reason for a
  new fact. The PR lists each fact it checked and why that fact does not hold
  the new grain.
- Build a fact on a source's event rows (1 row per lesson, per test sat) when
  the source sends them. A vendor's pre-aggregated export (a weekly summary, a
  year-to-date total) is a rollup Cube computes from those rows. A fact on the
  export needs a query in the PR showing the event rows cannot reproduce it.
- Every fact row records an event or a measured value. Who was expected to have
  one (the denominator of a rate: every student owed a test, enrolled for a
  week) is an expectation row in a bridge, at that bridge's grain, not a fact
  row with null measures. A population at a grain no bridge has is a new
  expectation grain, which the data model owner decides before any code is
  written, as for a new mart (_Data model owner decisions_ in
  `.claude/rules/dbt-architecture.md`). Never put 2 grains in 1 bridge.
- Name a fact by its grain (`fct_student_subject_status_annual`), never by a row
  pick (`_latest`) or a source system (R1 applies to model names). A period
  suffix (`_annual`, `_daily`, `_term`) tells apart sibling facts at different
  periods; with no sibling, the name carries what is distinctive about the grain
  instead.
- "Latest" and "as of" values. When the value is an event's own value (the
  latest test's score), keep it on the event fact and flag the event with an
  upstream `is_latest_*` column; Cube filters on the flag. A flag is not a pick
  and needs no A5 exemption; only a model that filters to the flagged row picks.
  A periodic snapshot fact, with the period as its grain, is only for a value no
  single event row holds (a balance, or a status as of a date).
- A fact reaches many rows of a dimension only through a bridge. An FK target
  finer than the fact (an enrollment stint key on a year-grain fact, when a
  student can hold 2 stints in a year) makes the fact pick a row; change the FK
  or the fact's grain instead.
- A fact stores its values. It never carries a key to another fact's row to
  reach a value, because consumers would then join 2 facts.
- Natural grain. Every attribute lives on the model whose grain gives it exactly
  1 true value, and only there; consumers reach it by joining, never by copying.
  The test: at what grain does this value have 1 answer without choosing a row?
  If that is not the model's grain, the column belongs elsewhere.
  - Down: a parent's attribute is not copied onto a child (R9).
  - Up: a child's attribute (an enrollment's grade or school, a section
    enrollment's homeroom) is not copied onto the parent dimension through a
    "latest", "current", or "primary" row pick. Flag that row on the child (A5),
    as `dim_student_section_enrollments.is_current_homeroom` does, and let Cube
    join the parent to the flagged child rows.
  - Across: a value that varies by subject, assessment, or period goes in a fact
    at that grain, not on the dimension.
- A goal set for a group (a share proficient, a count of students needed, a cut
  score KTAF holds every student in a grade to) is a row in 1 goals dimension
  (`dim_assessment_goals`) at the grain the goal is set at. An event row carries
  a key to it only when the fact-or-dimension test holds: each event falls under
  at most 1 goals row. A goal level above that grain (a region's version of the
  same goal) is a column holding the same value on every row it covers; a
  different goal (a share goal beside a per-student threshold) is its own goals
  row at its own grain. Consumers aggregate a level column with `max`, or with a
  nested aggregate where it must be summed. Rollups of verdicts (a share met,
  expected students with no event) are Cube measures over the expectation
  bridge.
- Goal or decode. A threshold the vendor's own data or documentation names (a
  placement level such as i-Ready's "Early On Grade Level", a cut in its score
  guide) is a decode of the score. Any other threshold every student in a group
  is held to (2 lessons passed a week) is a KTAF goal: a goals row, never a
  literal in SQL, with its verdict per the `is_mastery` bullet below. When the
  reviewer cannot tell which, the domain owner confirms. A target set for 1
  student is neither: it is a column on that student's event row (`is_mastery`
  bullet). When KTAF also keeps a vendor's cut in a sheet (College Board
  benchmarks in the CARAT Scaffold), it is still a decode, and the SQL reads it
  from the sheet's staging model, never a second copy as a literal. A verdict
  against that cut (`is_proficient`) is stored on the event row, computed in the
  domain `int_` that joins the score to the sheet's staging model.
- A goals dimension is wide on structure and long on data. A fixed list (goal
  levels, raw and adjusted variants, the student groups the goal sheet has
  columns for) may be columns. A list someone extends by adding sheet rows
  (subjects, module types) is part of the grain.
- When each event row needs its own verdict against the goal (met or not), dbt
  computes it upstream and the event row stores the result (`is_mastery`). A
  target set for 1 student is a column on that student's event row.
- Every column has a reader. A PR that adds a mart column names the consumer
  that reads it (a Cube member, an `rpt_` model, an exposure), and that consumer
  exists when the PR merges: when the reader is not in the same PR, its PR
  stacks on the mart's PR and the 2 merge together. Leave the column out when a
  consumer can derive it: through an FK (R9), or by a fixed formula over other
  columns on the same row (a ratio of 2 counts; `next_window` when it is always
  the window after `window`). A verdict against a goals row or a sheet-kept cut
  is not derivable this way: it needs a join, so it is stored (the `is_mastery`
  bullet). Matching a dashboard label is not a reason on its own. A rollup of
  another fact's rows (KTAF's own rate beside its comparison figures) is a Cube
  measure over that fact, not a stored mart column; store it only when Cube
  cannot compute it, and say why in the PR.
- A column and the key input it stands for hold the same value. When an exposed
  column differs from the value the surrogate key hashes, change the key and
  migrate its consumers (`src/dbt/kipptaf/models/marts/CLAUDE.md`, _Hash-change
  discipline_); do not expose a column that disagrees with its key.

### Column-naming rubric

Applied to every mart column a PR adds, renames, or changes.

- R1. Strip source-system prefixes/names (`powerschool_`, `adp_`, `deanslist_`,
  `focus_`, `finalsite_`) unless disambiguating unified columns. Source-agnostic
  naming is load-bearing — the mart surface must not change when Focus replaces
  PowerSchool or Finalsite replaces PowerSchool enrollment.
- R2. No KIPP-specific language (`teammate`, `employee_number`, `microgoal`,
  `dcid`, `oid`, `lep`).
- R3. Boolean fields use `is_` / `has_` prefix. On fact tables, countable 0/1
  flags may use `INT64` rather than `BOOLEAN` so `SUM(is_x)` / `AVG(is_x)` read
  naturally without casting. Weighted non-binary measures drop `is_` (e.g.
  `present_weight`).
- R4. Dates end `_date`; timestamps end `_timestamp`.
- R6. Ed-Fi Unified Data Model nomenclature is the default for IDs, entity
  names, standard attributes. Deviate toward plain English for awkward
  descriptors.
- R7. Keep ubiquitous acronyms; spell out internal ones. Ubiquitous, user-facing
  acronyms (`gpa`, `ada`, `fte`, etc.) stay verbatim; niche source-system
  acronyms (`dcid`, `oid`, `lep`) get spelled out or removed.
- R8. Plumbing removed from mart SELECTs — see definition below.
- R9. Remove dimension attributes reachable via FK (natural grain, downward
  case). Includes natural keys that duplicate a surrogate FK, and date columns
  that duplicate a date-key FK. When another dimension owns the attribute but no
  FK to it exists yet, add the FK; do not copy the attribute.
- R10. Entity qualification. Qualify a descriptive column with the model's
  entity prefix only when removing it creates a real downstream-join ambiguity
  (e.g. `full_name` on every person dim — not `student_name`). Otherwise default
  to unqualified. Don't entity-qualify bare reserved-word columns to satisfy BI
  field-list readability — Cube `title:` aliases BI presentation. Evaluate R10 /
  reserved-word rename decisions against raw-SQL ergonomics only.

### Degenerate-dim rule

A degenerate attribute is any column on a fact or dimension that has no
dimension of its own, whatever its data type (`incident_type`, `academic_year`,
`window_start_date`). It follows _Grain_ like every other attribute: it sits on
the 1 model whose grain gives it 1 value, and R9 applies where an FK already
reaches the same value.

Text degenerate attributes drop `_code` / `_name` suffixes (`consequence_type`).
Exception: when a code AND a human name coexist in the same table (e.g.
`term_code` + `term_name`, `status_code` + `status_name`), both suffixes stay.
Under R10, both halves also keep their entity prefix so the pair stays
consistent.

### Plumbing definition

Removed from all mart SELECTs:

- `_dbt_source_relation` (dbt internal, union-model metadata)
- Source-system internal row IDs used only for upstream joins (DeansList `lid`,
  PowerSchool `dcid`, Amplify record IDs, iReady submission IDs, etc.)
- Any column whose only historical use was as a join key in intermediate layers

Plumbing remains in `staging/` and `intermediate/` — only stripped from the mart
SELECT.

### Strict-chain traversal

Facts, bridges, and child dims FK to their direct parent(s) only; deeper
dimensional context is reached by traversing the FK chain, not by denormalizing
it into the row.

- No diamond paths. A fact should never have two FK routes to the same ultimate
  dim. If a fact needs attributes of a deep dim (e.g. `dim_regions` from a staff
  observation), traversal goes through the chain
  (`fct_staff_observations → dim_locations → dim_regions`), not via a direct
  `region_key` on the fact.
- Parent-fact inheritance. A child fact that FKs to a parent fact inherits the
  parent's dimensional context and does not repeat it. Example:
  `fct_behavioral_consequences` carries `behavioral_incident_key` only; student
  / location / region come through the parent, not duplicated here.

Watch for common diamond triggers: a new `region_key` on a fact that already FKs
to a location or staff-work-assignment; role-playing date FKs pointed at the
same `dim_dates` row without a role qualifier (`created_date_key` vs
`solved_date_key`, not both `date_key`). If you find yourself adding an FK to
avoid a join, the chain is probably already there — use it instead.

### PK / FK / date column shapes

- Primary key: `<entity>_key`, hashed through the entity's key macro (A7), or
  `generate_surrogate_key([...])` for an entity with no macro yet.
- Foreign key: `<target>_key` when unambiguous; `<role>_<target>_key` when
  multiple FKs to the same target coexist (e.g. `submitter_staff_key` +
  `assignee_staff_key` on `fct_support_tickets`). Never expose the raw natural
  key alongside its surrogate (R9).
- FK declaration form: every mart, view or table, records each outgoing FK under
  the column's `config.meta.foreign_key`, with the ref-aware `to: ref(...)` +
  `to_columns:` shape. No mart declares a `foreign_key` constraint
  (`src/dbt/kipptaf/models/marts/CLAUDE.md` says why).
- Date FK (`_date_key`): raw DATE value matching `dim_dates.date_key`, not a
  hash. Never also expose the same date as a degenerate `_date` column next to
  its `_date_key` (R9).

<!-- --8<-- [end:marts] -->
