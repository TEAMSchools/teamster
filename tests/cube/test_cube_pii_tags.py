"""Every dbt column of a mart a cube reads carries ``config.meta.contains_pii``."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from cube.test_cube_schema import (
    _NEEDS_CUBE,
    _compile_model,
    _cube_docs,
    _members,
    _staff_pii_scoped_members,
)

_SCRIPT = Path("scripts/sync_cube_descriptions.py")
_MODULE_NAME = "sync_cube_descriptions"


def _load_script():
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


_MOD = _load_script()
_MARTS = _MOD._cube_read_marts()


@pytest.mark.parametrize("mart", _MARTS, ids=_MARTS)
def test_cube_read_mart_columns_are_tagged(mart: str) -> None:
    tags = _MOD._load_dbt_pii_tags(mart)
    assert tags is not None, f"no dbt properties YAML defines {mart}"
    untagged = sorted(col for col, tag in tags.items() if not isinstance(tag, bool))
    assert not untagged, f"{mart} columns missing config.meta.contains_pii: {untagged}"


def test_every_cube_member_is_tagged() -> None:
    missing = [
        f"{cube_name}.{name}"
        for cube_name, cube in _cube_docs().items()
        for name, member in _members(cube).items()
        if not isinstance((member.get("meta") or {}).get("contains_pii"), bool)
    ]
    assert not missing, "members missing meta.contains_pii:\n" + "\n".join(missing)


def test_sync_is_clean() -> None:
    assert _MOD.main(["--check"]) == 0


def test_staff_pii_scope_members_are_true() -> None:
    # The staff_pii view reads these from more than one staff cube
    # (status_reason lives on staff_work_history), so check every staff cube
    # that defines the member, and require at least one.
    staff_cubes = {
        name: _members(cube)
        for name, cube in _cube_docs().items()
        if name.startswith("staff")
    }
    wrong = []
    for m in sorted(_staff_pii_scoped_members()):
        defs = {c: ms[m] for c, ms in staff_cubes.items() if m in ms}
        if not defs:
            wrong.append(f"{m} (no staff cube defines it)")
        wrong += [
            f"{c}.{m}"
            for c, member in defs.items()
            if (member.get("meta") or {}).get("contains_pii") is not True
        ]
    assert not wrong, f"staff_pii_scope members not tagged true: {wrong}"


@_NEEDS_CUBE
def test_compiled_members_are_tagged() -> None:
    out = _compile_model()
    assert out.returncode == 0, out.stderr[-2000:]
    missing = []
    for cube in json.loads(out.stdout)["cubes"]:
        for member in cube["dimensions"] + cube["measures"]:
            meta = member.get("meta") or {}
            tag = meta.get("contains_pii", meta.get("containsPii"))
            if not isinstance(tag, bool):
                missing.append(member["name"])
    assert not missing, "compiled members missing contains_pii:\n" + "\n".join(missing)
