from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / "scripts/check_view_authorizations.py"
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_view_authorizations", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_view_authorizations"] = module
    spec.loader.exec_module(module)
    return module


mod = _load()
P = "teamster-332318"


def model(name, schema, materialized="view", parents=(), grant_to=(), grants=None):
    return {
        f"model.kipptaf.{name}": {
            "resource_type": "model",
            "database": P,
            "schema": schema,
            "original_file_path": f"models/{name}.sql",
            "depends_on": {"nodes": list(parents)},
            "config": {
                "materialized": materialized,
                "grant_access_to": [{"project": P, "dataset": d} for d in grant_to],
                "grants": grants or {},
            },
        }
    }


def source(name, schema):
    return {
        f"source.kipptaf.{name}": {
            "resource_type": "source",
            "database": P,
            "schema": schema,
            "config": {},
        }
    }


def manifest(*parts):
    nodes, sources = {}, {}
    for part in parts:
        for uid, node in part.items():
            (sources if uid.startswith("source.") else nodes)[uid] = node
    return {"nodes": nodes, "sources": sources}


def required(m):
    return {
        uid.split(".")[-1]: {d for _, d in ds}
        for uid, ds in mod.required_datasets(m).items()
    }


def test_walks_views_and_stops_at_tables():
    m = manifest(
        model("rpt", "kipptaf_tableau", parents=["model.kipptaf.int_a"]),
        model("int_a", "kipptaf_gpa", parents=["model.kipptaf.tbl"]),
        model("tbl", "kipptaf_students", "table", parents=["source.kipptaf.src"]),
        source("src", "kipptaf_raw"),
    )
    assert required(m) == {"rpt": {"kipptaf_gpa"}, "int_a": {"kipptaf_students"}}


def test_ephemeral_parent_is_inlined():
    m = manifest(
        model("rpt", "kipptaf_tableau", parents=["model.kipptaf.eph"]),
        model("eph", "kipptaf_gpa", "ephemeral", parents=["model.kipptaf.tbl"]),
        model("tbl", "kipptaf_focus", "table"),
    )
    assert required(m) == {"rpt": {"kipptaf_focus"}}


def test_source_parent_in_another_dataset_is_required():
    m = manifest(
        model("rpt", "kipptaf_tableau", parents=["source.kipptaf.src"]),
        source("src", "kippnewark_powerschool"),
    )
    assert required(m) == {"rpt": {"kippnewark_powerschool"}}


def test_same_dataset_parent_needs_no_entry():
    m = manifest(
        model("rpt", "kipptaf_tableau", parents=["model.kipptaf.tbl"]),
        model("tbl", "kipptaf_tableau", "table"),
    )
    assert required(m) == {}


def test_marts_views_are_roots_for_cube():
    m = manifest(
        model("dim", "kipptaf_marts", parents=["model.kipptaf.t"]),
        model("t", "kipptaf_powerschool", "table"),
    )
    assert required(m) == {"dim": {"kipptaf_powerschool"}}


def test_tableau_grant_makes_a_root():
    grants = {"roles/bigquery.dataViewer": [mod.TABLEAU_SA]}
    m = manifest(
        model("v", "kipptaf_extracts", parents=["model.kipptaf.t"], grants=grants),
        model("t", "kipptaf_kippadb", "table"),
        model("unreached", "kipptaf_extracts", parents=["model.kipptaf.t"]),
    )
    assert required(m) == {"v": {"kipptaf_kippadb"}}


def test_main_reports_missing_and_passes_when_granted(tmp_path, capsys):
    def run(grant_to):
        m = manifest(
            model(
                "rpt", "kipptaf_tableau", parents=["model.kipptaf.t"], grant_to=grant_to
            ),
            model("t", "kipptaf_gpa", "table"),
        )
        path = tmp_path / "manifest.json"
        path.write_text(json.dumps(m))
        return mod.main(["--project-dir", str(tmp_path), "--manifest", str(path)])

    assert run([]) == 1
    assert f"lacks {P}.kipptaf_gpa" in capsys.readouterr().out
    assert run(["kipptaf_gpa"]) == 0
