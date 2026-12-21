"""Hold cube-match's result and members files to what asana_sync.py reads."""

import importlib.util
import json
import sys
from pathlib import Path

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import cli, report, run
from test_run import PUBLISHED, FakeCube, FakeWarehouse, _dashboard


def _asana_sync():
    script = Path(__file__).resolve().parents[3] / "scripts" / "asana_sync.py"
    spec = importlib.util.spec_from_file_location("asana_sync_contract", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["asana_sync_contract"] = module
    spec.loader.exec_module(module)
    return module


def test_asana_sync_reads_the_result_file_check_writes():
    sync = _asana_sync()

    class ProductionCube(FakeCube):
        host = sync.PRODUCTION_CUBE_HOST

    r = run.run(
        _dashboard(), ProductionCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    text = json.dumps(report.result_json(r))
    by_dash, unlinked, malformed, named = sync.read_results(
        [(f"{sync.RESULTS_PATH}/lit.json", text)]
    )
    assert (unlinked, malformed) == ([], [])
    assert named == [("lit", _dashboard().asana_task)]
    assert {m.split(".")[-1] for m in r.members} == set(
        by_dash[_dashboard().asana_task]
    )


def test_asana_sync_reads_the_members_file_members_writes(monkeypatch, tmp_path):
    sync = _asana_sync()

    class ProductionMembers:
        host = sync.PRODUCTION_CUBE_HOST

        def members(self):
            return {
                "v.m": {
                    "type": "number",
                    "kind": "measure",
                    "sql_text": "",
                    "view": True,
                }
            }

    monkeypatch.setattr(cli, "make_cube", lambda args: ProductionMembers())
    out = tmp_path / "members.json"
    assert cli.main(["members", "--out", str(out)]) == 0
    shipped, known = sync.shipped_from_members(str(out))
    assert "v.m" in shipped and "m" in known
