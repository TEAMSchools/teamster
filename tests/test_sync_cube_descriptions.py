"""Tests for scripts/sync_cube_descriptions.py."""

import difflib
import importlib.util
import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml as _yaml  # for reading the patched output

_SCRIPT = Path("scripts/sync_cube_descriptions.py")
_FIXTURE_DIR = Path("tests/fixtures/cube_yaml")
_MODULE_NAME = "sync_cube_descriptions"


def _load_script():
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


def test_script_module_loads() -> None:
    assert _load_script() is not None


def test_resolve_bare_column() -> None:
    mod = _load_script()
    assert mod._resolve_dbt_column("attendance_value") == "attendance_value"


def test_resolve_cube_qualified() -> None:
    mod = _load_script()
    assert mod._resolve_dbt_column("{CUBE}.`name`") == "name"


def test_resolve_cube_unquoted() -> None:
    mod = _load_script()
    assert mod._resolve_dbt_column("{CUBE}.location_key") == "location_key"


def test_resolve_expression_returns_none() -> None:
    mod = _load_script()
    assert mod._resolve_dbt_column("CAST(date_key AS TIMESTAMP)") is None


def test_resolve_non_string_returns_none() -> None:
    mod = _load_script()
    assert mod._resolve_dbt_column(None) is None


def test_resolve_table_kipptaf_marts() -> None:
    mod = _load_script()
    assert mod._resolve_table_from_sql_table("kipptaf_marts.fct_sample") == "fct_sample"


def test_resolve_table_other_schema_returns_none() -> None:
    mod = _load_script()
    assert mod._resolve_table_from_sql_table("other_schema.x") is None


def test_resolve_table_no_dot_returns_none() -> None:
    mod = _load_script()
    assert mod._resolve_table_from_sql_table("kipptaf_marts") is None


def test_resolve_table_none_input_returns_none() -> None:
    mod = _load_script()
    assert mod._resolve_table_from_sql_table(None) is None


def test_load_dbt_descriptions_from_fixture(tmp_path) -> None:
    """Reads a fake mart YAML and returns column→description for non-empty descriptions only."""
    mod = _load_script()
    facts = tmp_path / "facts" / "properties"
    facts.mkdir(parents=True)
    shutil.copy(_FIXTURE_DIR / "dbt_fct_sample.yml", facts / "fct_sample.yml")
    result = mod._load_dbt_descriptions("fct_sample", [facts])
    assert result == {
        "sample_key": "Surrogate key.",
        "attendance_value": "Daily attendance value (0.0–1.0).",
        "name": "Canonical name.",
    }
    assert "computed_col" not in result


def test_load_dbt_descriptions_missing_returns_none(tmp_path) -> None:
    mod = _load_script()
    empty = tmp_path / "empty"
    empty.mkdir()
    assert mod._load_dbt_descriptions("not_there", [empty]) is None


def test_load_dbt_descriptions_searches_multiple_dirs(tmp_path) -> None:
    mod = _load_script()
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    shutil.copy(_FIXTURE_DIR / "dbt_fct_sample.yml", b / "fct_sample.yml")
    result = mod._load_dbt_descriptions("fct_sample", [a, b])
    assert result is not None
    assert "sample_key" in result


def _patch_cube_with_fixture(tmp_path, cube_fixture: str) -> tuple[Path, dict]:
    """Copy the cube fixture into tmp_path, run the patcher, return path and counts."""
    mod = _load_script()
    cube_path = tmp_path / "cube.yml"
    shutil.copy(_FIXTURE_DIR / cube_fixture, cube_path)
    facts = tmp_path / "facts" / "properties"
    facts.mkdir(parents=True)
    shutil.copy(_FIXTURE_DIR / "dbt_fct_sample.yml", facts / "fct_sample.yml")
    counts = mod._patch_cube_file(cube_path, search_dirs=[facts])
    return cube_path, counts


def test_patch_inserts_descriptions_on_matched_dimensions(tmp_path) -> None:
    cube_path, counts = _patch_cube_with_fixture(tmp_path, "cube_sample.yml")
    doc = _yaml.safe_load(cube_path.read_text())
    dims = {d["name"]: d for d in doc["cubes"][0]["dimensions"]}
    assert dims["sample_key"]["description"] == "Surrogate key."
    assert (
        dims["attendance_value"]["description"] == "Daily attendance value (0.0–1.0)."
    )
    assert dims["bare_name"]["description"] == "Canonical name."
    assert counts["updated"] == 3


def test_patch_skips_expression_dimension(tmp_path) -> None:
    cube_path, counts = _patch_cube_with_fixture(tmp_path, "cube_sample.yml")
    doc = _yaml.safe_load(cube_path.read_text())
    dims = {d["name"]: d for d in doc["cubes"][0]["dimensions"]}
    assert "description" not in dims["attendance_date"]
    assert counts["skipped_expr"] == 1


def test_patch_preserves_existing_description_and_skips_no_match(tmp_path) -> None:
    cube_path, counts = _patch_cube_with_fixture(tmp_path, "cube_sample.yml")
    doc = _yaml.safe_load(cube_path.read_text())
    dims = {d["name"]: d for d in doc["cubes"][0]["dimensions"]}
    assert dims["existing_desc"]["description"] == "Hand-authored, do not touch."
    assert "description" not in dims["no_match"]
    assert counts["skipped_already"] == 1
    assert counts["skipped_no_match"] == 1


def test_patch_leaves_measures_untouched(tmp_path) -> None:
    cube_path, _counts = _patch_cube_with_fixture(tmp_path, "cube_sample.yml")
    doc = _yaml.safe_load(cube_path.read_text())
    measures = doc["cubes"][0]["measures"]
    assert all("description" not in m for m in measures)


def test_patch_skips_wrong_schema(tmp_path) -> None:
    mod = _load_script()
    cube_path = tmp_path / "cube.yml"
    shutil.copy(_FIXTURE_DIR / "cube_other_schema.yml", cube_path)
    counts = mod._patch_cube_file(cube_path, search_dirs=[])
    assert counts["skipped_wrong_schema"] == 1
    assert counts["skipped_no_dbt_yaml"] == 0
    assert counts["updated"] == 0
    # File contents unchanged.
    text_after = cube_path.read_text()
    text_before = (_FIXTURE_DIR / "cube_other_schema.yml").read_text()
    assert text_after == text_before


def test_patch_skips_no_dbt_yaml(tmp_path) -> None:
    """sql_table is kipptaf_marts.<x> but no matching dbt YAML exists."""
    mod = _load_script()
    cube_path = tmp_path / "cube.yml"
    cube_text = (
        "cubes:\n"
        "  - name: orphan\n"
        "    public: false\n"
        "    sql_table: kipptaf_marts.fct_does_not_exist\n"
        "\n"
        "    dimensions:\n"
        "      - name: x\n"
        "        sql: x\n"
        "        type: string\n"
    )
    cube_path.write_text(cube_text, encoding="utf-8")
    empty = tmp_path / "empty"
    empty.mkdir()
    counts = mod._patch_cube_file(cube_path, search_dirs=[empty])
    assert counts["skipped_no_dbt_yaml"] == 1
    assert counts["skipped_wrong_schema"] == 0
    assert counts["updated"] == 0
    # File contents unchanged on skip — no write should occur.
    assert cube_path.read_text(encoding="utf-8") == cube_text


def test_patch_raises_on_multiple_cubes_per_file(tmp_path) -> None:
    """Each cube YAML should declare exactly one cube; multi-cube files raise."""
    mod = _load_script()
    cube_path = tmp_path / "two_cubes.yml"
    cube_path.write_text(
        "cubes:\n"
        "  - name: a\n"
        "    sql_table: kipptaf_marts.a\n"
        "    dimensions:\n"
        "      - name: x\n"
        "        sql: x\n"
        "        type: string\n"
        "  - name: b\n"
        "    sql_table: kipptaf_marts.b\n"
        "    dimensions:\n"
        "      - name: y\n"
        "        sql: y\n"
        "        type: string\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="expected exactly one cube"):
        mod._patch_cube_file(cube_path, search_dirs=[])


def _write_model(tmp_path, body: str) -> Path:
    d = tmp_path / "props"
    d.mkdir()
    (d / "dim_x.yml").write_text(body, encoding="utf-8")
    return d


def test_load_pii_tags_reads_config_meta(tmp_path) -> None:
    mod = _load_script()
    d = _write_model(
        tmp_path,
        "models:\n"
        "  - name: dim_x\n"
        "    columns:\n"
        "      - name: a\n"
        "        config:\n"
        "          meta:\n"
        "            contains_pii: true\n"
        "      - name: b\n"
        "        config:\n"
        "          meta:\n"
        "            contains_pii: false\n"
        "      - name: c\n",
    )
    assert mod._load_dbt_pii_tags("dim_x", [d]) == {"a": True, "b": False, "c": None}


def test_load_pii_tags_ignores_top_level_meta_and_strings(tmp_path) -> None:
    mod = _load_script()
    d = _write_model(
        tmp_path,
        "models:\n"
        "  - name: dim_x\n"
        "    columns:\n"
        "      - name: a\n"
        "        meta:\n"
        "          contains_pii: true\n"
        "      - name: b\n"
        "        config:\n"
        "          meta:\n"
        '            contains_pii: "true"\n',
    )
    assert mod._load_dbt_pii_tags("dim_x", [d]) == {"a": None, "b": None}


def test_load_pii_tags_missing_model_returns_none(tmp_path) -> None:
    mod = _load_script()
    assert mod._load_dbt_pii_tags("dim_nope", [tmp_path]) is None


def test_cube_read_marts_lists_sql_tables(tmp_path) -> None:
    mod = _load_script()
    (tmp_path / "a.yml").write_text(
        "cubes:\n  - name: a\n    sql_table: kipptaf_marts.dim_x\n",
        encoding="utf-8",
    )
    (tmp_path / "b.yml").write_text(
        "cubes:\n  - name: b\n    extends: a\n", encoding="utf-8"
    )
    assert mod._cube_read_marts(tmp_path) == ["dim_x"]


_PII_DBT = (
    "models:\n"
    "  - name: dim_x\n"
    "    columns:\n"
    "      - name: first_name\n"
    "        config:\n"
    "          meta:\n"
    "            contains_pii: true\n"
    "      - name: region\n"
    "        config:\n"
    "          meta:\n"
    "            contains_pii: false\n"
    "      - name: loose\n"
)

_PII_CUBE = (
    "cubes:\n"
    "  - name: x\n"
    "    sql_table: kipptaf_marts.dim_x\n"
    "    dimensions:\n"
    "      - name: first_name\n"
    "        sql: first_name\n"
    "        type: string\n"
    "      - name: region\n"
    "        sql: '{CUBE}.region'\n"
    "        type: string\n"
    "        meta:\n"
    "          contains_pii: true\n"
    "      - name: with_ctx\n"
    "        sql: region\n"
    "        type: string\n"
    "        meta:\n"
    "          ai_context: >-\n"
    "            Keep this text.\n"
    "    measures:\n"
    "      - name: n\n"
    "        type: count\n"
    "      - name: ratio\n"
    "        type: number\n"
    "        sql: 1\n"
    "      - name: label\n"
    "        type: string\n"
    "        sql: region\n"
)


def _pii_setup(tmp_path, cube_text: str = _PII_CUBE, dbt_text: str = _PII_DBT):
    cube_dir = tmp_path / "cubes"
    view_dir = tmp_path / "views"
    dbt_dir = tmp_path / "props"
    for d in (cube_dir, view_dir, dbt_dir):
        d.mkdir()
    cube_path = cube_dir / "x.yml"
    cube_path.write_text(cube_text, encoding="utf-8")
    (dbt_dir / "dim_x.yml").write_text(dbt_text, encoding="utf-8")
    return cube_dir, view_dir, dbt_dir, cube_path


def _members(path: Path, kind: str) -> dict:
    doc = _yaml.safe_load(path.read_text(encoding="utf-8"))
    return {m["name"]: m for m in doc["cubes"][0][kind]}


def test_pii_direct_dimension_takes_dbt_tag(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path)
    changed = mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert changed == [cube_path]
    dims = _members(cube_path, "dimensions")
    assert dims["first_name"]["meta"]["contains_pii"] is True
    assert dims["region"]["meta"]["contains_pii"] is False


def test_pii_dbt_tag_overwrites_cube_tag(tmp_path) -> None:
    mod = _load_script()
    cube_text = (
        "cubes:\n"
        "  - name: x\n"
        "    sql_table: kipptaf_marts.dim_x\n"
        "    dimensions:\n"
        "      - name: first_name\n"
        "        sql: first_name\n"
        "        type: string\n"
        "        meta:\n"
        "          contains_pii: false\n"
    )
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path, cube_text)
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    dims = _members(cube_path, "dimensions")
    assert dims["first_name"]["meta"]["contains_pii"] is True


def test_pii_untagged_column_raises(tmp_path) -> None:
    mod = _load_script()
    cube_text = (
        "cubes:\n"
        "  - name: x\n"
        "    sql_table: kipptaf_marts.dim_x\n"
        "    dimensions:\n"
        "      - name: loose_dim\n"
        "        sql: loose\n"
        "        type: string\n"
    )
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path, cube_text)
    with pytest.raises(mod.UntaggedColumnError, match="loose"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_pii_aggregate_measure_is_false(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path)
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    measures = _members(cube_path, "measures")
    assert measures["n"]["meta"]["contains_pii"] is False
    assert measures["ratio"]["meta"]["contains_pii"] is False
    assert "meta" not in measures["label"]


def test_pii_tag_sits_beside_ai_context(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path)
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    meta = _members(cube_path, "dimensions")["with_ctx"]["meta"]
    assert meta["ai_context"].strip() == "Keep this text."
    assert meta["contains_pii"] is False
    assert list(meta) == ["contains_pii", "ai_context"]


def test_check_mode_does_not_write(tmp_path, monkeypatch) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path)
    monkeypatch.setattr(mod, "_CUBE_MODEL_DIR", cube_dir)
    monkeypatch.setattr(mod, "_CUBE_VIEW_DIR", view_dir)
    monkeypatch.setattr(mod, "_DBT_MART_DIRS", (dbt_dir,))
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.yml")}
    assert mod.main(["--check"]) == 1
    assert {p: p.read_bytes() for p in tmp_path.rglob("*.yml")} == before


def test_pii_pass_is_idempotent(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path)
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    first = cube_path.read_bytes()
    assert mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True) == []
    assert cube_path.read_bytes() == first


def test_expression_refs_parses_all_forms() -> None:
    mod = _load_script()
    sql = (
        "CONCAT(CAST(start_date AS TIMESTAMP), {CUBE}.`name`, "
        "{dates.academic_year}, {_max_goal}, 'region')"
    )
    cols, members = mod._expression_refs(sql, "x", {"start_date", "name", "region"})
    assert cols == {"start_date", "name"}
    assert members == {("dates", "academic_year"), ("x", "_max_goal")}


def _expr_dbt(**tags: bool) -> str:
    out = "models:\n  - name: dim_x\n    columns:\n"
    for col, tag in tags.items():
        out += (
            f"      - name: {col}\n"
            "        config:\n"
            "          meta:\n"
            f"            contains_pii: {str(tag).lower()}\n"
        )
    return out


def _expr_cube(name: str, dims: str, extra: str = "") -> str:
    return (
        "cubes:\n"
        f"  - name: {name}\n"
        "    sql_table: kipptaf_marts.dim_x\n"
        f"{extra}"
        "    dimensions:\n"
        f"{dims}"
    )


def _dim(name: str, sql: str, meta: str = "") -> str:
    return f'      - name: {name}\n        sql: "{sql}"\n        type: string\n{meta}'


def test_expression_true_if_any_ref_true(tmp_path) -> None:
    mod = _load_script()
    cube = _expr_cube("x", _dim("e", "CONCAT(first_name, region)"))
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, cube, _expr_dbt(first_name=True, region=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def test_expression_false_if_all_refs_false(tmp_path) -> None:
    mod = _load_script()
    cube = _expr_cube("x", _dim("e", "CONCAT(region, {CUBE}.grade)"))
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, cube, _expr_dbt(region=False, grade=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is False


def test_expression_cross_cube_ref(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path,
        _expr_cube("a_first", _dim("e", "{z_other.flag}")),
        _expr_dbt(flag=True),
    )
    # z_other sorts after a_first, so its tag is not known when a_first loads.
    (cube_dir / "z_other.yml").write_text(
        _expr_cube("z_other", _dim("flag", "flag")), encoding="utf-8"
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def test_expression_same_cube_member_ref(tmp_path) -> None:
    mod = _load_script()
    dims = _dim("e", "UPPER({base})") + _dim("base", "first_name")
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, _expr_cube("x", dims), _expr_dbt(first_name=True)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def test_expression_no_refs_keeps_hand_false(tmp_path) -> None:
    mod = _load_script()
    hand = "        meta:\n          contains_pii: false\n"
    dims = _dim("lit", "'x'", hand) + _dim("bare", "'y'")
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, _expr_cube("x", dims), _expr_dbt(first_name=True)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    out = _members(path, "dimensions")
    assert out["lit"]["meta"]["contains_pii"] is False
    assert "meta" not in out["bare"]


def test_expression_unmatched_brace_is_unresolved(tmp_path) -> None:
    mod = _load_script()
    cols, members = mod._expression_refs(
        "CONCAT({CUBE}.region, {a.b.c})", "x", {"region"}
    )
    assert cols == {"region"}
    assert members
    cube = _expr_cube("x", _dim("e", "CONCAT({CUBE}.region, {a.b.c})"))
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path, cube, _expr_dbt(region=False))
    with pytest.raises(mod.UnresolvedExpressionError, match="x.e"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_expression_partly_unresolved_with_hand_false_raises(tmp_path) -> None:
    mod = _load_script()
    hand = "        meta:\n          contains_pii: false\n"
    cube = _expr_cube("x", _dim("e", "CONCAT(region, {gone.member})", hand))
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path, cube, _expr_dbt(region=False))
    with pytest.raises(mod.UnresolvedExpressionError, match="gone.member"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_expression_partly_unresolved_with_hand_true_keeps_true(tmp_path) -> None:
    mod = _load_script()
    hand = "        meta:\n          contains_pii: true\n"
    cube = _expr_cube("x", _dim("e", "CONCAT(region, {gone.member})", hand))
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, cube, _expr_dbt(region=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def test_expression_refs_case_insensitive() -> None:
    mod = _load_script()
    cols, _ = mod._expression_refs(
        "CAST(Start_Date AS TIMESTAMP) || {CUBE}.NAME", "x", {"start_date", "name"}
    )
    assert cols == {"start_date", "name"}


def test_expression_cycle_raises(tmp_path) -> None:
    mod = _load_script()
    dims = _dim("a", "{b}") + _dim("b", "{a}")
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(
        tmp_path, _expr_cube("x", dims), _expr_dbt(first_name=True)
    )
    with pytest.raises(ValueError, match="x.a"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_pii_missing_mart_yaml_raises(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, path = _pii_setup(tmp_path)
    (dbt_dir / "dim_x.yml").unlink()
    with pytest.raises(mod.MissingMartYamlError, match="x.*dim_x"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


_VIEW = (
    "views:\n"
    "  - name: v\n"
    "    cubes:\n"
    "      - join_path: {path}\n"
    "        prefix: true\n"
    "        includes:\n"
    "          - region\n"
    "          - name: first_name\n"
    "            meta:\n"
    "              ai_context: keep me\n"
    "          - name: region\n"
    "            title: R\n"
)


def test_view_override_gets_source_tag(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path)
    view = view_dir / "v.yml"
    view.write_text(_VIEW.replace("{path}", "x"), encoding="utf-8")
    changed = mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert view in changed
    inc = _yaml.safe_load(view.read_text(encoding="utf-8"))["views"][0]["cubes"][0][
        "includes"
    ]
    assert inc[0] == "region"
    assert inc[1]["meta"]["contains_pii"] is True
    assert inc[1]["meta"]["ai_context"] == "keep me"
    assert "meta" not in inc[2]
    assert mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True) == []


def test_view_override_follows_extends(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path)
    (cube_dir / "child.yml").write_text(
        "cubes:\n  - name: child\n    extends: x\n    public: false\n",
        encoding="utf-8",
    )
    view = view_dir / "v.yml"
    view.write_text(_VIEW.replace("{path}", "x.child"), encoding="utf-8")
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    inc = _yaml.safe_load(view.read_text(encoding="utf-8"))["views"][0]["cubes"][0][
        "includes"
    ]
    assert inc[1]["meta"]["contains_pii"] is True


_TAG_LINE_RE = re.compile(r"^\s*contains_pii: (true|false)\b")
_ADDED_LINE_RE = re.compile(r"^\s*(contains_pii: (true|false)|meta:)\n$")


def _strip_pii_tags(text: str) -> str:
    """Undo the PII writer: drop ``contains_pii`` lines, then any ``meta:``
    left with no keys under it."""
    lines = [ln for ln in text.splitlines(keepends=True) if not _TAG_LINE_RE.match(ln)]
    out = []
    for i, line in enumerate(lines):
        if line.strip() == "meta:":
            indent = len(line) - len(line.lstrip())
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if not nxt.strip() or len(nxt) - len(nxt.lstrip()) <= indent:
                continue
        out.append(line)
    return "".join(out)


def test_pii_writer_preserves_formatting(tmp_path) -> None:
    """On the real Cube model, the PII pass only adds ``contains_pii`` and
    ``meta:`` lines; every original line survives, in order."""
    mod = _load_script()
    cube_dir = tmp_path / "cubes"
    view_dir = tmp_path / "views"
    for src, dst in ((mod._CUBE_MODEL_DIR, cube_dir), (mod._CUBE_VIEW_DIR, view_dir)):
        for path in Path(src).rglob("*.yml"):
            out = dst / path.relative_to(src)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(_strip_pii_tags(path.read_text(encoding="utf-8")))
    before = {p: p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.yml")}

    changed = mod._patch_pii(cube_dir, view_dir, mod._DBT_MART_DIRS, write=True)

    assert changed
    for path, old in before.items():
        old_lines = old.splitlines(keepends=True)
        new_lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            if op == "equal":
                continue
            assert op == "insert", (path, op, old_lines[i1:i2], new_lines[j1:j2])
            for line in new_lines[j1:j2]:
                assert _ADDED_LINE_RE.match(line), (path, line)
    after = {p: p.read_bytes() for p in before}
    assert mod._patch_pii(cube_dir, view_dir, mod._DBT_MART_DIRS, write=True) == []
    assert {p: p.read_bytes() for p in before} == after


def test_pii_writer_flips_tag_in_place(tmp_path) -> None:
    mod = _load_script()
    cube_text = _PII_CUBE.replace(
        "          contains_pii: true\n", "          contains_pii: true  # keep\n"
    )
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path, cube_text)
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    lines = cube_path.read_text(encoding="utf-8").splitlines()
    assert "          contains_pii: false  # keep" in lines
    assert "          contains_pii: true  # keep" not in lines


def test_view_override_strips_folded_join_path(tmp_path) -> None:
    """A folded ``join_path: >`` keeps a trailing newline; the override must
    still resolve and take the source tag over its own."""
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path)
    view = view_dir / "v.yml"
    view.write_text(
        "views:\n"
        "  - name: v\n"
        "    cubes:\n"
        "      - join_path: >\n"
        "          x\n"
        "        includes:\n"
        "          - name: first_name\n"
        "            meta:\n"
        "              contains_pii: false\n",
        encoding="utf-8",
    )
    assert view in mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    inc = _yaml.safe_load(view.read_text(encoding="utf-8"))["views"][0]["cubes"][0][
        "includes"
    ]
    assert inc[0]["meta"]["contains_pii"] is True


def test_view_override_unresolved_raises(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path)
    view = view_dir / "v.yml"
    view.write_text(
        "views:\n"
        "  - name: v\n"
        "    cubes:\n"
        "      - join_path: x\n"
        "        includes:\n"
        "          - name: gone\n"
        "            meta:\n"
        "              contains_pii: false\n",
        encoding="utf-8",
    )
    with pytest.raises(mod.UnresolvedViewMemberError, match=r"v\b.*gone"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_expression_qualified_identifier_is_unresolved(tmp_path) -> None:
    mod = _load_script()
    _, members = mod._expression_refs(
        "IF(region IN (other_table.region), 1, 0)", "x", {"region"}
    )
    assert any(owner == "?" for owner, _ in members)
    cube = _expr_cube("x", _dim("e", "IF(region IN (other_table.region), 1, 0)"))
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path, cube, _expr_dbt(region=False))
    with pytest.raises(mod.UnresolvedExpressionError, match="x.e"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


@pytest.mark.parametrize(
    "sql",
    [
        "region IN (SELECT r FROM t)",
        "region IN (select r from t)",
        "EXISTS (SELECT 1)",
    ],
)
def test_expression_subquery_keyword_is_unresolved(sql: str) -> None:
    mod = _load_script()
    _, members = mod._expression_refs(sql, "x", {"region"})
    assert any(owner == "?" for owner, _ in members)


def test_expression_keyword_inside_identifier_or_literal_is_fine() -> None:
    mod = _load_script()
    _, members = mod._expression_refs(
        "IF(selected_from = 'SELECT x FROM y', 1.5, 0)",
        "x",
        {"selected_from"},
    )
    assert members == set()


def test_expression_unresolved_qualified_keeps_hand_true(tmp_path) -> None:
    mod = _load_script()
    hand = "        meta:\n          contains_pii: true\n"
    cube = _expr_cube("x", _dim("e", "IF(region IN (other.region), 1, 0)", hand))
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, cube, _expr_dbt(region=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def test_expression_hand_true_survives_all_false_refs(tmp_path) -> None:
    """An expression can combine non-PII columns into something identifying,
    so a hand ``true`` stands even when every reference is ``false``."""
    mod = _load_script()
    hand = "        meta:\n          contains_pii: true\n"
    cube = _expr_cube("x", _dim("e", "CONCAT(region, {CUBE}.grade)", hand))
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, cube, _expr_dbt(region=False, grade=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def test_expression_hand_false_overwritten_by_derived_true(tmp_path) -> None:
    mod = _load_script()
    hand = "        meta:\n          contains_pii: false\n"
    cube = _expr_cube("x", _dim("e", "CONCAT(first_name, region)", hand))
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, cube, _expr_dbt(first_name=True, region=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "dimensions")["e"]["meta"]["contains_pii"] is True


def _measure(name: str, kind: str, sql: str, meta: str = "") -> str:
    return f'      - name: {name}\n        sql: "{sql}"\n        type: {kind}\n{meta}'


def test_min_max_are_not_aggregate_types() -> None:
    mod = _load_script()
    assert not {"min", "max"} & mod.AGGREGATE_MEASURE_TYPES


def test_min_max_measure_takes_tag_of_what_it_reads(tmp_path) -> None:
    """``min``/``max`` of a string or date column returns a raw row value."""
    mod = _load_script()
    dims = (
        _dim("goal", "region")
        + "    measures:\n"
        + _measure("first", "min", "first_name")
        + _measure("last_region", "max", "{CUBE}.region")
        + _measure("top_goal", "max", "{goal}")
    )
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, _expr_cube("x", dims), _expr_dbt(first_name=True, region=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    out = _members(path, "measures")
    assert out["first"]["meta"]["contains_pii"] is True
    assert out["last_region"]["meta"]["contains_pii"] is False
    assert out["top_goal"]["meta"]["contains_pii"] is False


def test_min_max_measure_unresolved_raises(tmp_path) -> None:
    mod = _load_script()
    dims = (
        _dim("goal", "region")
        + "    measures:\n"
        + _measure("m", "max", "{gone.member}")
    )
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(
        tmp_path, _expr_cube("x", dims), _expr_dbt(region=False)
    )
    with pytest.raises(mod.UnresolvedExpressionError, match="x.m"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_min_max_measure_unresolved_keeps_hand_true(tmp_path) -> None:
    mod = _load_script()
    hand = "        meta:\n          contains_pii: true\n"
    dims = (
        _dim("goal", "region")
        + "    measures:\n"
        + _measure("m", "min", "{gone.member}", hand)
    )
    cube_dir, view_dir, dbt_dir, path = _pii_setup(
        tmp_path, _expr_cube("x", dims), _expr_dbt(region=False)
    )
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(path, "measures")["m"]["meta"]["contains_pii"] is True


def _child_cube(dim_sql: str) -> str:
    return (
        "cubes:\n"
        "  - name: child\n"
        "    extends: x\n"
        "    dimensions:\n"
        "      - name: own\n"
        f"        sql: {dim_sql}\n"
        "        type: string\n"
    )


def test_extends_child_direct_dimension_takes_parent_mart_tag(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path)
    child = cube_dir / "child.yml"
    child.write_text(_child_cube("first_name"), encoding="utf-8")
    mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert _members(child, "dimensions")["own"]["meta"]["contains_pii"] is True


def test_extends_child_untagged_column_names_parent_mart(tmp_path) -> None:
    mod = _load_script()
    cube_dir, view_dir, dbt_dir, _ = _pii_setup(tmp_path)
    (cube_dir / "child.yml").write_text(_child_cube("loose"), encoding="utf-8")
    with pytest.raises(mod.UntaggedColumnError, match=r"child\.own.*loose.*dim_x"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)


def test_pii_flow_style_member_raises(tmp_path) -> None:
    mod = _load_script()
    cube_text = (
        "cubes:\n"
        "  - name: x\n"
        "    sql_table: kipptaf_marts.dim_x\n"
        "    dimensions:\n"
        "      - {name: first_name, sql: first_name, type: string}\n"
    )
    cube_dir, view_dir, dbt_dir, cube_path = _pii_setup(tmp_path, cube_text)
    with pytest.raises(ValueError, match="first_name.*flow"):
        mod._patch_pii(cube_dir, view_dir, [dbt_dir], write=True)
    assert cube_path.read_text(encoding="utf-8") == cube_text


def _strip_descriptions(text: str, names: set[str]) -> str:
    """Drop the ``description:`` entry, continuation lines included, of every
    dimension in ``names``."""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    member: str | None = None
    skip_indent: int | None = None
    for line in lines:
        indent = len(line) - len(line.lstrip(" "))
        if skip_indent is not None:
            if not line.strip() or indent > skip_indent:
                continue
            skip_indent = None
        match = re.match(r"^\s*- name: (\S+)", line)
        if match:
            member = match.group(1)
        if (
            member in names
            and line.lstrip().startswith("description:")
            and not line.lstrip().startswith("- ")
        ):
            skip_indent = indent
            continue
        out.append(line)
    return "".join(out)


def test_description_writer_preserves_formatting(tmp_path) -> None:
    """On the real Cube model, filling a missing description only inserts the
    ``description:`` lines; every original line survives, in order, and a
    second run changes nothing."""
    mod = _load_script()
    stripped: dict[Path, tuple[str, set[str]]] = {}
    for src in sorted(Path(mod._CUBE_MODEL_DIR).rglob("*.yml")):
        original = src.read_text(encoding="utf-8")
        doc = _yaml.safe_load(original) or {}
        names: set[str] = set()
        for cube in doc.get("cubes") or []:
            table = mod._resolve_table_from_sql_table(cube.get("sql_table"))
            descs = mod._load_dbt_descriptions(table) if table else None
            for dim in cube.get("dimensions") or []:
                col = mod._resolve_dbt_column(dim.get("sql"))
                if descs and col in descs and "description" in dim:
                    names.add(dim["name"])
        if not names:
            continue
        out = tmp_path / src.relative_to(mod._CUBE_MODEL_DIR)
        out.parent.mkdir(parents=True, exist_ok=True)
        text = _strip_descriptions(original, names)
        out.write_text(text, encoding="utf-8")
        stripped[out] = (text, names)
    assert stripped

    for path, (old, names) in stripped.items():
        counts = mod._patch_cube_file(path, write=True)
        assert counts["updated"] == len(names), path
        new = path.read_text(encoding="utf-8")
        old_lines = old.splitlines(keepends=True)
        new_lines = new.splitlines(keepends=True)
        matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            if op == "equal":
                continue
            assert op == "insert", (path, op, old_lines[i1:i2], new_lines[j1:j2])
            assert new_lines[j1].lstrip().startswith("description:"), (
                path,
                new_lines[j1:j2],
            )
            for line in new_lines[j1 + 1 : j2]:
                assert len(line.rstrip("\n")) <= 80 or " " not in line.strip(), (
                    path,
                    line,
                )
        doc = _yaml.safe_load(new)
        cube = doc["cubes"][0]
        descs = mod._load_dbt_descriptions(
            mod._resolve_table_from_sql_table(cube["sql_table"])
        )
        for dim in cube["dimensions"]:
            if dim["name"] in names:
                col = mod._resolve_dbt_column(dim["sql"])
                assert dim["description"] == descs[col], (path, dim["name"])
        assert mod._patch_cube_file(path, write=True)["updated"] == 0
        assert path.read_text(encoding="utf-8") == new


def test_description_writer_quotes_special_text(tmp_path) -> None:
    mod = _load_script()
    facts = tmp_path / "props"
    facts.mkdir()
    (facts / "fct_sample.yml").write_text(
        "models:\n"
        "  - name: fct_sample\n"
        "    columns:\n"
        "      - name: a\n"
        "        description: 'Key: value # not a comment'\n",
        encoding="utf-8",
    )
    cube_path = tmp_path / "cube.yml"
    cube_path.write_text(
        "cubes:\n"
        "  - name: sample\n"
        "    sql_table: kipptaf_marts.fct_sample\n"
        "    dimensions:\n"
        "      - name: a  # keep\n"
        "        sql: a\n"
        "        type: string\n",
        encoding="utf-8",
    )
    mod._patch_cube_file(cube_path, search_dirs=[facts], write=True)
    lines = cube_path.read_text(encoding="utf-8").splitlines()
    assert lines[4] == "      - name: a  # keep"
    dim = _yaml.safe_load("\n".join(lines))["cubes"][0]["dimensions"][0]
    assert dim["description"] == "Key: value # not a comment"


_LONG = (
    "Counts each enrolled student once per school day, including days with no "
    "attendance recorded yet, so a rate divides by measured days instead"
)


@pytest.mark.parametrize(
    "text",
    [
        _LONG.replace("student once", "student  once").replace("yet, so", "yet,  so"),
        _LONG + "\n\n" + _LONG,
        _LONG + "\n\n\n" + _LONG + "  " + _LONG,
        _LONG + '\twith "quotes" and a \\ backslash',
        _LONG + "\n  " + _LONG,
    ],
    ids=["double-spaced", "two-paragraph", "blank-lines", "tab-quote", "edges"],
)
def test_description_writer_respects_width_for_any_text(tmp_path, text) -> None:
    mod = _load_script()
    props = tmp_path / "props"
    props.mkdir()
    model = {"name": "fct_s", "columns": [{"name": "a", "description": text}]}
    (props / "fct_s.yml").write_text(
        _yaml.safe_dump({"models": [model]}), encoding="utf-8"
    )
    old = (
        "cubes:\n"
        "  - name: s\n"
        "    sql_table: kipptaf_marts.fct_s\n"
        "    dimensions:\n"
        "      - name: a\n"
        "        sql: a\n"
        "        type: string\n"
    )
    cube_path = tmp_path / "cube.yml"
    cube_path.write_text(old, encoding="utf-8")
    assert (
        mod._patch_cube_file(cube_path, search_dirs=[props], write=True)["updated"] == 1
    )
    new = cube_path.read_text(encoding="utf-8")
    dbt_text = mod._load_dbt_descriptions("fct_s", [props])["a"]
    dim = _yaml.safe_load(new)["cubes"][0]["dimensions"][0]
    assert dim["description"] == dbt_text
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    inserted = [
        ln
        for op, _, _, j1, j2 in matcher.get_opcodes()
        if op != "equal"
        for ln in new_lines[j1:j2]
    ]
    assert inserted and all(len(ln.rstrip("\n")) <= 80 for ln in inserted), inserted
    assert (
        mod._patch_cube_file(cube_path, search_dirs=[props], write=True)["updated"] == 0
    )
    assert cube_path.read_text(encoding="utf-8") == new


def test_load_dbt_columns_returns_model_columns(tmp_path) -> None:
    mod = _load_script()
    (tmp_path / "dim_x.yml").write_text(
        "models:\n  - name: other\n  - name: dim_x\n    columns:\n      - name: c\n",
        encoding="utf-8",
    )
    assert mod._load_dbt_columns("dim_x", [tmp_path]) == [{"name": "c"}]
    assert mod._load_dbt_columns("dim_y", [tmp_path]) is None
