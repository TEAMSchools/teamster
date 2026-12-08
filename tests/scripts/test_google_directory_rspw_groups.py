from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / "scripts/google_directory_rspw_groups.py"
)


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "google_directory_rspw_groups", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["google_directory_rspw_groups"] = module
    spec.loader.exec_module(module)
    return module


mod = _load_module()


def test_groups_from_rows_dedupes():
    rows = [{"group_key": "rspw-a@x", "org_unit_path": "/S/A"}] * 2
    assert mod.groups_from_rows(rows) == [("rspw-a@x", "/S/A")]


def test_groups_from_rows_refuses_slug_collision():
    rows = [
        {"group_key": "rspw-a@x", "org_unit_path": "/S/R1/A"},
        {"group_key": "rspw-a@x", "org_unit_path": "/S/R2/A"},
    ]
    with pytest.raises(ValueError, match="rspw-a@x"):
        mod.groups_from_rows(rows)
