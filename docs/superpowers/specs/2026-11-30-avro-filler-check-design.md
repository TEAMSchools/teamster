# Avro schema check: skip vendor filler columns

Refs #6149.

## Intent

The `avro_schema_valid` check warns on every load of 4 assets (College Board
`psat` and `sat`, Pearson `student_test_update` for Camden and Newark). Every
extra it names is a vendor spacer column, `filler_1` to `filler_N`. The schema
already folds these into 1 `filler` field on purpose, and the Avro writer drops
the raw columns. The warning is a false alarm, and it hides any real new column
in the same files.

## Goals

- The check passes on a file whose only extras are `filler_<number>` columns,
  when the schema declares `filler`.
- The check still warns on any other extra column, in these files and in every
  other asset.

## Non-goals

- Changing the Pydantic models, the generated Avro schemas, or the asset
  builders.
- Checking nested struct fields (the check compares top-level keys only).

## Anti-goals

- A general allowlist or pattern list that another integration could grow
  without anyone noticing.

## Approaches

1. **Narrow rule in the check (picked).** `check_avro_schema_valid` ignores keys
   that match `^filler_\d+$`, but only when the schema has a field named
   `filler`. A few lines in one function, and every other schema stays strict.
2. **Carry the aliases into the Avro schema.** The 4 code-location `schema.py`
   files add `aliases` to the `filler` field, and the check accepts any field's
   aliases. More general, but it touches 4 more files, and a future alias stays
   invisible to the check unless someone remembers this step.
3. **Pass the Pydantic model to the check.** Rejected: every SFTP asset builder
   would need a new argument.

Charlie picked approach 1.

## Design

- In `src/teamster/core/asset_checks.py`, `check_avro_schema_valid` drops record
  keys matching `^filler_\d+$` from `extras` when `"filler"` is a schema field
  name. A one-line comment names the convention (`FILLER_FIELD` in the
  collegeboard and pearson library schemas).
- Unit tests in `tests/`: filler-only extras pass with a `filler` field; a real
  extra alongside fillers still warns and is the only name in `extras`; filler
  extras warn when the schema has no `filler` field.
- Update the _Avro schema validation_ paragraph in `src/teamster/CLAUDE.md`: the
  fix is still to declare the field, with this one exception for positional
  fillers folded into `filler`.

## Left to the builder

- Test file location and names, following the existing tests for
  `core/asset_checks.py` if any exist.
