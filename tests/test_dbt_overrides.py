"""Drift guard for src/dbt/dbt_overrides' fork of dbt's test materialization.

The fork must equal the installed dbt built-in with PATCHES applied. When a dbt
upgrade changes the built-in, these tests fail: re-sync the fork from the new
upstream macro and re-apply PATCHES.
"""

import re
from pathlib import Path

import dbt

# dbt v2 ships its built-in macros inside its compiled core library, not as files
CORE_LIBRARY = next(Path(dbt.__file__).parent.glob("_core*.so"), None)
UPSTREAM_MACRO = re.compile(
    rb"\{%- materialization test, default -%\}.*?\{%- endmaterialization -%\}",
    re.DOTALL,
)
OURS = (
    Path(__file__).parents[1] / "src/dbt/dbt_overrides/macros/materialization_test.sql"
)


def read_upstream() -> str:
    assert CORE_LIBRARY, "dbt's core library moved; find where it embeds its macros"
    match = UPSTREAM_MACRO.search(CORE_LIBRARY.read_bytes())
    assert match, f"no built-in test materialization found in {CORE_LIBRARY}"
    return match.group().decode() + "\n"


PATCHES = [
    # a dbt v2 porting note, not part of the macro's logic
    (
        "  {# DIVERGENCE: FIXME: support REQUIRE_SQL_HEADER_IN_TEST_CONFIGS flag #}\n",
        "",
    ),
    # upstream leaves a stray `%}` after this tag; it renders as discarded text,
    # but sqlfmt (the pre-commit formatter) cannot tokenize the file with it
    (
        "type=store_failures_as) -%} %}",
        "type=store_failures_as) -%}",
    ),
    (
        "{%- materialization test, default -%}",
        "{%- materialization test, adapter='bigquery' -%}",
    ),
    (
        "    {% if old_relation %}\n",
        "    {# create or replace swaps a same-type relation in one step;"
        " dropping first leaves a gap a concurrent run can hit #}\n"
        "    {% if old_relation and old_relation.type != target_relation.type %}\n",
    ),
]


def test_upstream_has_each_patch_site_once():
    upstream = read_upstream()
    for old, _ in PATCHES:
        assert upstream.count(old) == 1, (
            f"dbt changed its built-in test materialization ({CORE_LIBRARY}); "
            f"patch site {old!r} no longer appears exactly once. Re-sync {OURS}."
        )


def test_override_matches_patched_upstream():
    patched = read_upstream()
    for old, new in PATCHES:
        patched = patched.replace(old, new, 1)

    ours = OURS.read_text()
    body = ours[ours.index("{%- materialization") :]

    assert body == patched, (
        f"{OURS} differs from the patched built-in in {CORE_LIBRARY}. "
        "Re-sync it from upstream and re-apply PATCHES."
    )
