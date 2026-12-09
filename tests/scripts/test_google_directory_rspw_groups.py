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


def _http_error(status: int):
    import httplib2
    from googleapiclient.errors import HttpError

    return HttpError(resp=httplib2.Response({"status": str(status)}), content=b"no")


class _Request:
    def __init__(self, outcomes: list):
        self.outcomes = outcomes

    def execute(self):
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_wait_for_returns_once_the_group_appears(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    outcomes = [_http_error(403), _http_error(404), {"name": "groups/1"}]

    found = mod.wait_for(lambda: _Request(outcomes), "Cloud Identity", "g@x")

    assert found == {"name": "groups/1"}
    assert outcomes == []


def test_wait_for_exits_with_the_last_error_after_12_misses(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    outcomes = [_http_error(403)] * 12

    with pytest.raises(SystemExit, match="g@x.*403"):
        mod.wait_for(lambda: _Request(outcomes), "Cloud Identity", "g@x")
