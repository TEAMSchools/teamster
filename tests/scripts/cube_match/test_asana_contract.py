"""Hold cube-match's verdicts and members files to what asana_sync.py reads."""

import importlib.util
import shutil
import sys
from pathlib import Path

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import cli, model_meta

FIXTURE = Path(__file__).parent / "fixtures" / "model_meta"


def _asana_sync():
    script = Path(__file__).resolve().parents[3] / "scripts" / "asana_sync.py"
    spec = importlib.util.spec_from_file_location("asana_sync_contract", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["asana_sync_contract"] = module
    spec.loader.exec_module(module)
    return module


def test_asana_sync_reads_the_verdicts_cube_match_writes(tmp_path):
    sync = _asana_sync()
    shutil.copytree(FIXTURE, tmp_path / "m")
    model, marts = tmp_path / "m" / "model", tmp_path / "m" / "marts"
    for member, state in (
        ("demo_view.count_students", "pass"),
        ("demo_view.pct_proficient", "blocked"),
    ):
        model_meta.write_validation(
            model_meta.locate(member, model, marts),
            {
                "state": state,
                "checked_on": "2026-12-22",
                "dashboards": {"lit_dashboard": state},
                "sql_fingerprints": {"demo_view": "a1"},
                "mart_fingerprint": "m1",
            },
        )
    files = [(str(p), p.read_text()) for p in sorted(model.rglob("*.yml"))]
    verdicts = sync.read_model_verdicts(files)
    assert sync.want_validated({"demo_view.count_students"}, verdicts) == (True, [])
    assert sync.want_validated({"pct_proficient"}, verdicts) == (
        False,
        ["pct_proficient"],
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


def test_both_parsers_name_the_same_view_members_on_the_real_model(tmp_path):
    import yaml

    sync = _asana_sync()
    repo = Path(__file__).resolve().parents[3]
    model = tmp_path / "model"
    shutil.copytree(repo / "src" / "cube" / "model", model)
    measures_of = {
        c["name"]: {m["name"] for m in c.get("measures") or []}
        for p in model.rglob("*.yml")
        for c in (yaml.safe_load(p.read_text()) or {}).get("cubes") or []
    }
    index = model_meta._view_index(model)
    measures = {vm for vm, (c, m, _, _) in index.items() if m in measures_of.get(c, ())}
    loc = model_meta.locate(min(measures), model, repo / "src/dbt/kipptaf/models/marts")
    model_meta.write_validation(loc, {"state": "pass"})
    files = [(str(p), p.read_text()) for p in sorted(model.rglob("*.yml"))]
    assert measures <= set(sync.read_model_verdicts(files))
