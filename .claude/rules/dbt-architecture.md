---
paths:
  - "**/src/dbt/**/models/**"
---

# dbt architecture

Loads on the first read under any dbt project's `models/`. The section between
the snippet markers is the published standard
(`docs/reference/dbt-conventions.md` includes it); cite rules by ID in reviews.
SQL style rules are in `.claude/rules/dbt-sql.md`.

<!-- --8<-- [start:architecture] -->

## Architecture

### Layers

Data flows from source to consumer through these layers. Each layer has 1 job.

| Layer         | Does                                                                                                                                                       | Lives in (kipptaf)       |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------ |
| `stg_`        | 1 source table: rename, cast, filter soft-deletes, dedup source duplicates, unpivot a source that arrives wide, decode or correct a value from its own row | `<source>/staging/`      |
| Source `int_` | Logic within 1 source system                                                                                                                               | `<source>/intermediate/` |
| Domain `int_` | Cross-source business entities, identity resolution, and conforming 2 source systems' values to 1 shared set                                               | Domain folders (A11)     |
| Marts         | `dim_`, `fct_`, `bridge_`: the core every consumer reads                                                                                                   | `marts/`                 |
| `rpt_`        | Thin shaping of marts for 1 tool, including that tool's pivots                                                                                             | `extracts/<tool>/`       |

Source packages hold `stg_` and source `int_` only. District projects hold
package config, district-only source models, and `rpt_` wrappers over kipptaf
extracts. Cross-region business logic lives only in kipptaf.

### Allowed edges

| Model         | May read                                                                                                                                                                                                                   |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `stg_`        | `source()`, except a district `int_` or `base_`                                                                                                                                                                            |
| Source `int_` | `stg_`, source `int_`, and `snapshot_` of a model in the same source folder; `source()` for district union wrappers                                                                                                        |
| Domain `int_` | `stg_`, any source `int_`, domain `int_`, `snapshot_`                                                                                                                                                                      |
| Marts         | Domain `int_` other than `int_extracts__` (A12), other marts                                                                                                                                                               |
| `rpt_`        | Marts, domain `int_`; in a district project, its kipptaf `rpt_` through `source("kipptaf_extracts", …)`; a wrapper that reconciles against its target system (kippmiami `rpt_focus__*`) may also read that system's `stg_` |
| Exposures     | `rpt_`, marts; Cube reads marts only                                                                                                                                                                                       |

`base_` models count as `int_` until
[#2541](https://github.com/TEAMSchools/teamster/issues/2541) renames them;
classify each as source or domain by what it reads, as for any `int_`. Do not
create new `base_` models.

### Rules

#### A1. Read only the layers your layer allows

A model reads only what the _Allowed edges_ table lists for its layer. An `rpt_`
never reads another `rpt_`, except a district wrapper over its kipptaf
counterpart.

- Why: when every layer reads from its own place, logic has 1 home and a
  reviewer knows where to look for it.
- Good: `rpt_tableau__<dashboard>` reads
  `fct_student_attendance_enrollment_daily`.
- Bad: `rpt_tableau__<dashboard>` reads `stg_powerschool__attendance`.
- Enforced by: `dbt-layer-check`, with a baseline of existing violations.

#### A2. An `rpt_` reads a mart when 1 covers the entity

Read a domain `int_` only while no mart covers the entity, and link an issue for
the missing mart in the PR.

- Why: marts are the 1 shared definition; an `rpt_` built on an `int_` rebuilds
  logic the mart already owns.
- Good: `rpt_gsheets__<roster>` reads `dim_staff`.
- Bad: `rpt_gsheets__<roster>` reads `int_people__staff_roster` when `dim_staff`
  has the columns.
- Enforced by: review. The baseline can record a known A2 gap with rule `A2` and
  its mart issue; `dbt-layer-check` keeps the line while the read exists and
  fails it once the read is gone.

#### A3. An intermediate either builds or reshapes

A build model keeps a grain and assembles columns (joins, decodes, cleanup); its
name has no suffix. A reshape model changes the grain; its name ends in
`_pivot`, `_unpivot`, `_rollup`, `_scaffold`, or `_union`. A model that makes
more rows takes `_unpivot` when the new rows come from the source's columns, and
`_scaffold` when they come from a cross join with another list (subjects,
weeks). A crosswalk is a build model whose entity is a mapping. Existing names
stay.

- Why: the name tells a reader what happens to the grain before they open the
  file.
- Good: `int_people__staff_roster` (build),
  `int_kippadb__standardized_test_unpivot` (reshape).
- Bad: `int_<concern>__scores_unpivoted`.
- Enforced by: `dbt-layer-check` (new models).

#### A4. 1 model per grain

Each grain has 1 model within a source folder, and 1 across the domain folders.
A reshape model is the canonical model for its output grain. Before adding an
intermediate, check whether a model already has that grain; extend it instead of
adding a sibling.

- Why: 2 models at 1 grain drift apart, and the next author cannot tell which is
  right.
- Good: a new staff column goes into `int_people__staff_roster`, not a second
  model at 1 row per staff member.
- Bad: `int_<source>__scores` and `int_<source>__scores_clean` in 1 source
  folder at the same grain.
- Enforced by: review; `dbt-layer-check` warns on a shared uniqueness grain.

#### A5. Dedup only in `stg_` or source `int_`

- Why: a dedup further down hides an upstream bug instead of fixing it.
- Good: `dbt_utils.deduplicate` in a staging model over a source that resends
  rows.
- Good: a source `int_` ranks its rows (`rn_measure_year`), and a domain `int_`
  filters `rn_measure_year = 1`. A filter on an upstream `rn_` column is not a
  pick.
- Good: a domain `int_` ranks the rows of a value it computes (a round's
  verdict, repeated on each measure row), and a downstream model filters the
  rank to `= 1` to reach the round's grain. That is a grain projection, not a
  dedup: no row is a duplicate the source sent, and the rank only chooses which
  row carries the value.
- Bad: `dbt_utils.deduplicate` on the PK at the end of a mart.
- Bad: a domain `int_` or a mart that collapses rows differing only in a value
  their source repeats on every row (`group by` keeping 1 agreed value,
  `count(distinct) = 1`). That is a dedup too; put it in `stg_` or a source
  `int_`. A `group by` that aggregates a measure (`sum`, `count`) is not a
  collapse.
- Enforced by: review for a collapse with no rank or dedup macro, which the
  check below cannot see. `dbt-layer-check` (lines the PR changes) errors on
  `dbt_utils.deduplicate`, `qualify row_number()`, or a `row_number()` alias the
  model filters to `= 1`. That includes an edit inside a pick an older model
  already has. A pick that is the business rule (latest test per student)
  declares `standard_exempt: {A5: {<pick>: {reason: <reason>, sha: <sha>}}}`,
  naming the pick's alias (or `dbt_utils.deduplicate`) and pinning a hash of its
  code, which the check prints. The exemption holds only while the pick's code
  matches the hash, whitespace aside. Any later edit to the pick, a column
  rename included, fails again until its author re-reads the pick and pins the
  new hash, so the reviewer sees each change to a pick.

#### A6. Long in the core, wide at the edge

Intermediates and marts stay long: 1 row per fact at its natural grain. A pivot
to a wide layout for 1 tool lives inside that tool's `rpt_`. An `int_` pivot is
fine when its output grain is reused. A goals dimension may carry a fixed list
(goal levels, raw and adjusted variants) as columns; see _Grain_ in
`.claude/rules/dbt-marts.md`.

- Why: long data serves every consumer; a wide layout serves 1.
- Good: a fact with 1 row per student, test, and subject.
- Bad: `int_deanslist__students__custom_fields__pivot` read only by
  `rpt_tableau__community_service`.
- Enforced by: review.

#### A7. Identity in the domain `int_`; keys through their macro

Decide which source records are the same person or thing in the domain `int_`.
When an entity has a key macro (`{{ student_key(...) }}`), hash its surrogate
key in a mart only through that macro, never with a direct
`generate_surrogate_key` call.

- Why: 1 macro holds each key's inputs, so a key cannot drift between the marts
  that hash it.
- Good: `{{ student_key("s.student_number") }} as student_key`.
- Bad:
  `{{ dbt_utils.generate_surrogate_key(["s.student_number"]) }} as student_key`.
- Enforced by: `dbt-layer-check` (lines the PR changes).

#### A8. Exposures read only `rpt_` and marts

A tool reads an `rpt_` or a mart. Cube reads marts only.

- Why: the consumer layer absorbs schema change; a tool on an `int_` breaks when
  the `int_` changes.
- Good: a Tableau exposure `depends_on: ref("rpt_tableau__<dashboard>")`.
- Bad: a Tableau exposure `depends_on: ref("int_topline__student_metrics")`.
- Enforced by: `dbt-layer-check`, with a baseline.

#### A9. No `select *` in the final select of an `rpt_`, a mart, or a view

The view rule covers every layer. A `dbt_utils.union_relations` wrapper is
exempt, because its star is the column superset and it rebuilds on its own.

- Why: the column list is the consumer's contract; a star hides it. A view also
  fixes its columns when it is created, and a view whose own SQL never changes
  is never recreated, so a star view never picks up a column added upstream.
- Good: `select student_key, academic_year, … from final`.
- Bad: `select * from final`; `select u.*, c.days_in_term from u left join c` in
  a view.
- Enforced by: `dbt-layer-check` (lines the PR changes).

#### A10. Join unioned regional models on `_dbt_source_project`

When 2 models both union regional datasets, add
`a._dbt_source_project = b._dbt_source_project` to the join.

A model unions regional datasets when it reads 2 or more district dbt projects,
through a `sources-kipp*.yml` source or a district `union_relations`. A
`_dbt_source_project` column alone does not make it one. The name is ambiguous:
many models derive the column from a region name or a location crosswalk
(amplify mClass), and the values match a real union's.

- Why: ids repeat across regions; without it, rows match across regions.
- Good:
  `on a.student_number = b.student_number and a._dbt_source_project = b._dbt_source_project`.
- Bad: `on a.student_number = b.student_number` between 2 cross-region unions.
- Enforced by: review.

#### A11. Domain folders are listed

A kipptaf folder holding domain `int_` models is listed in `DOMAIN_FOLDERS` in
`scripts/check_dbt_standard.py`. Every other `int_` is a source `int_`. Adding a
domain is normal: add the folder and its list entry in 1 PR.

- Why: the list is how the check tells a domain `int_` from a source `int_`. It
  lives in the script, not in `dbt_project.yml`, because a `+meta` tag marks
  every model in the folder modified and rebuilds them all in CI.
- Good: `"students"` in `DOMAIN_FOLDERS`.
- Bad: a new `enrollments/` folder of cross-source models missing from the list.
- Enforced by: `dbt-layer-check`.

#### A12. Marts never depend on `int_extracts__` models

An `int_extracts__` model is a wide roster shaped for the `rpt_` layer. A mart
does not read one, directly or through any intermediate. When a mart needs logic
an extract holds, move that logic into the domain `int_` both read.

- Why: an extract changes when a dashboard changes; a mart that depends on it
  changes with every dashboard edit, and its meaning follows the dashboard's.
- Good: `int_extracts__student_enrollments` and a mart both read
  `int_students__enrollment_stints`.
- Bad: a domain `int_` reads `int_extracts__student_enrollments` and a mart
  reads that `int_`.
- Enforced by: `dbt-layer-check`, with a baseline.

#### A13. Single-source logic sits upstream of the domain `int_`

Ask first whether a filter decides which real records a mart reports on (a grade
band, a date cutoff). That filter is a business rule about the mart, not about 1
source: it stays in the domain `int_`, listed for the domain owner to confirm,
whatever columns it reads. Dropping rows that are not real records (soft
deletes, a vendor's test records) is source cleanup, not that rule. Any other
filter, decode, or reshape that reads 1 source system's columns only goes in
that source's `stg_` or source `int_`; picking an export's own row type
(i-Ready's `date_range = 'Weekly'`) is one. A domain `int_` joins sources,
resolves identity, and conforms values to a shared set. Tell a decode from
conforming by whose mapping it is. When the source's own codebook says what a
code means (Focus `KG` is grade 0, a race code's federal category, a placement
label's level), it is a decode and goes upstream. When KTAF chooses how sources
line up (i-Ready's `Reading` to KTAF's discipline `ELA`), it is conforming and
may stay in the domain `int_`.

- Why: logic about 1 source belongs where every reader of that source gets it;
  inside a domain `int_` it is hidden from the next model that reads the source.
- Good: `stg_iready__diagnostic_results` decodes the placement label to
  `overall_relative_placement_int`, and the domain `int_` reads the integer.
- Bad: the domain `int_` decodes i-Ready's placement label with its own `case`.
- Enforced by: review.

<!-- --8<-- [end:architecture] -->

## Claude-only notes

- Apply the A, S, and R rules only to lines you add or change. Never propose a
  sweep of untouched models. An existing A1, A2, A8, or A12 edge is not a
  finding. A1, A8, and A12 edges are tracked in `standard-baseline.tsv`. An A2
  edge is tracked only when someone added an `A2` line for it there; the check
  never adds one, so call any other A2 edge untracked.
- A refactor that moves an existing domain `int_` read from one model to
  another, adding no new consumer of that data, is not a new A2 edge and needs
  no mart-gap issue. A new A2 edge's issue is part of the A2 fix: ask the user
  before filing it (root CLAUDE.md, _Pull requests and CI_).
- Key macros live in `src/dbt/kipptaf/macros/`; an entity with none yet uses
  `generate_surrogate_key`.
- Mart column naming, strict-chain traversal, and PK/FK shapes:
  `.claude/rules/dbt-marts.md` (loads under kipptaf `models/marts/`).

## Data model owner decisions

The data model owner is the `@TEAMSchools/data-model` team on the
`models/marts/` line of `.github/CODEOWNERS`. These choices are the owner's: a
new or changed mart's grain, keys, columns, or FK edges; a new dim, fact, or
bridge; and how a domain `int_` combines source systems (branch shape, shared
columns, keys). Business rules and what a metric means belong to the domain
owner the relevant skill names.

Unless the user says they are the data model owner:

- Keep building everything else. Move the owner-scoped part to a stacked PR, or
  to a follow-up issue when no code exists yet or the parent PR will stay open
  for days, so the rest merges without waiting on it. A stacked PR gets no
  `claude-review` or dbt Cloud CI until it targets `main`. A new mart, or a new
  expectation grain (_Grain_ in `.claude/rules/dbt-marts.md`), is the exception:
  write no code for it, stacked PR included, until the owner answers. A fact
  that needs a new expectation grain waits with it, and so does a domain `int_`
  only the waiting model needs. Post its grain, name, keys, and FK edges as a
  comment on its issue (a new issue if none exists), tagging
  `@TEAMSchools/data-model`. The PR then lists only what changed since that
  answer.
- List each choice under an "Owner decisions" heading in that PR's Reviewer
  Notes, as a proposal, and add the `needs-model-owner` label. The label is how
  the owner finds the PR: CODEOWNERS requests the owner's review only for
  `models/marts/`.
- A choice the PR cannot work without (the grain of a new domain `int_` it
  needs) stays in the PR, except one only a waiting new mart or expectation
  grain needs. Follow the existing conventions and list it under "Owner
  decisions" the same way.
- Before treating a choice as open, read the latest comments on its issue. A
  decision recorded there settles it, even while the issue stays open.

In every session, owner or not: a filter that decides which rows a mart holds (a
grade band, a date cutoff, dropping rows outside a calendar) is a business rule.
List each one in the PR for the domain owner to confirm; a code comment (S20 in
`.claude/rules/dbt-sql.md`) names it but does not approve it. A fixed year where
a source's data starts or a system cutover happens is not one of these: its S20
comment is enough. Any item listed for the domain owner to confirm (this filter,
or a threshold the reviewer cannot classify as goal or decode) blocks the merge
until the domain owner confirms it in the PR or its issue; the rest of the PR
keeps building meanwhile. Quote an answer given on the issue in a PR comment,
since the review bot reads only the PR.

The label decides who approves a choice, not whether it is checked. Author and
reviewer still test each owner-scoped choice against the A, S, and R rules and
_Grain_ in `.claude/rules/dbt-marts.md`, and report a violation as a finding. An
owner decision cannot waive a rule. A choice that breaks one blocks the merge
until the choice changes or a separate PR changes the rule. Its size (a handful
of rows) and models that already break the same rule do not make it acceptable.
