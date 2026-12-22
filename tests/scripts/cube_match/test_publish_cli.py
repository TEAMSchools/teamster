import dataclasses
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import cli, dashfile, model_meta, publish
from cube_match.run import RunResult


def _dashboard():
    sheet = dashfile.Sheet(
        name="BAN 1",
        measure="pct",
        cube_query={"measures": ["v.pct"], "dimensions": ["v.region_name"]},
        sql="SELECT region{dims}, 1 AS value FROM t WHERE {where} GROUP BY region{dims}",
        keys=["region"],
        decimals=1,
        percent=True,
    )
    rules = [
        dashfile.Rule(
            "sc",
            "Cube leaves out self-contained-only students.",
            "dashboard",
            "SELECT 1 AS student",
            (20, 40),
            "deliberate",
            None,
            ["BAN 1"],
        ),
        dashfile.Rule(
            "roster",
            "Should growth cover only expected students?",
            "cube",
            "SELECT 1 AS student",
            (10, 30),
            "owner_question",
            "https://app.asana.com/0/0/1",
            ["BAN 1"],
        ),
        dashfile.Rule(
            "blank",
            "The dashboard shows a blank flag before testing.",
            "cube",
            "SELECT 1 AS student",
            (10, 30),
            "dashboard_fix",
            "https://app.asana.com/0/0/2",
            ["BAN 1"],
        ),
    ]
    return dashfile.Dashboard(
        key="lit_dashboard",
        workbook="wb",
        views=["v"],
        owner_role="Teaching & Learning",
        asana_task="1",
        sheets=[sheet],
        rules=rules,
    )


RESULT = {
    "dashboard": "lit_dashboard",
    "checked_at": "2026-12-17T16:00:00+00:00",
    "validated": False,
    "confidence_line": "At 95% confidence, fewer than 5% of filter combinations of 10 or more students differ.",
}


def test_docs_page_lists_owner_questions_by_role():
    page = publish.docs_page(_dashboard(), RESULT)
    assert "Waiting on Teaching & Learning" in page
    assert "Should growth cover only expected students?" in page
    assert "Cube leaves out self-contained-only students." in page
    assert "The dashboard shows a blank flag before testing." in page
    assert "fewer than 5%" in page


def test_ai_context_only_from_deliberate_rules():
    drafts = publish.ai_context(_dashboard())
    assert drafts == {
        "v.pct": "Differs from lit_dashboard on purpose: Cube leaves out "
        "self-contained-only students."
    }


def test_asana_text_has_date_and_confidence():
    text = publish.asana_text(_dashboard(), RESULT)
    assert "2026-12-17" in text and "fewer than 5%" in text


def _fake_run(validated):
    def fake(d, cube, wh, published, target, budget_s=900, seed=None, **_):
        r = RunResult(d.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)
        if not validated:
            r.unexplained = {"BAN 1": 3}
        return r

    return fake


def _wire(monkeypatch, tmp_path, validated):
    path = tmp_path / "lit_dashboard.yml"
    dashfile.save(_dashboard(), path)
    monkeypatch.setattr(cli, "make_cube", lambda args: object())
    monkeypatch.setattr(cli, "make_warehouse", lambda: object())
    monkeypatch.setattr(
        cli, "workbook_published", lambda d: datetime(2026, 12, 16, tzinfo=UTC)
    )
    monkeypatch.setattr(cli, "published_sheets", lambda d: ["BAN 1"])
    monkeypatch.setattr(cli, "sheet_fingerprints", lambda d: {"BAN 1": "fp"})
    monkeypatch.setattr(cli.run_mod, "run", _fake_run(validated))
    _wire_model(monkeypatch, tmp_path)
    return path


FIXTURE = Path(__file__).parent / "fixtures" / "model_meta"
M = "demo_view.count_students"


def _wire_model(monkeypatch, tmp_path, differs=(), fetched=True):
    root = tmp_path / "repo"
    if not root.exists():
        shutil.copytree(FIXTURE, root)
    dirs = (root, root / "model", root / "marts", root)
    monkeypatch.setattr(cli, "verdict_dirs", lambda: dirs)
    monkeypatch.setattr(
        cli.model_meta,
        "sql_fingerprints",
        lambda members, cube_dir: dict.fromkeys(members, "a1"),
    )
    monkeypatch.setattr(
        cli.model_meta, "differs_from_main", lambda paths, repo: list(differs)
    )
    monkeypatch.setattr(cli.model_meta, "fetch_main", lambda repo: fetched)
    # The fake run records no Cube host.
    monkeypatch.setattr(cli, "PRODUCTION_CUBE_HOST", "")
    return dirs


def _measure_dashboard(path):
    d = _dashboard()
    d.sheets[0] = dataclasses.replace(
        d.sheets[0], cube_query={"measures": [M], "dimensions": ["v.region_name"]}
    )
    d.sheets[0].formulas = [dashfile.Formula("n", "a", "b", "2026-12-22", "", {})]
    d.rules = []
    d.sheets.append(dataclasses.replace(d.sheets[0], name="Other Sheet"))
    dashfile.save(d, path)
    return d


def test_check_on_branch_writes_no_result_file(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    assert cli.main(["check", str(path), "--target", "my-branch"]) == 0
    assert not (tmp_path / "results").exists()
    assert "my-branch" in capsys.readouterr().out


def test_check_on_production_writes_the_result_file(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    assert cli.main(["check", str(path)]) == 0
    written = json.loads((tmp_path / "results" / "lit_dashboard.json").read_text())
    assert written["target"] == "production"


def test_check_exits_0_when_not_validated(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=False)
    assert cli.main(["check", str(path), "--target", "b"]) == 0
    assert "NOT VALIDATED" in capsys.readouterr().out


def test_check_refuses_an_invalid_file(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    d = _dashboard()
    d.owner_role = "someone@example.org"
    dashfile.save(d, path)
    assert cli.main(["check", str(path)]) == 2
    assert "role" in capsys.readouterr().err


def test_local_cube_never_writes_the_production_file(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    code = cli.main(
        ["check", str(path), "--cube-url", "http://localhost:4000/cubejs-api/v1"]
    )
    assert code == 2
    assert not (tmp_path / "results").exists()
    assert "--target" in capsys.readouterr().err


def test_tableau_failure_still_runs_and_reports(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)

    def boom(d):
        raise RuntimeError("Tableau refused the sign-in: 401")

    monkeypatch.setattr(cli, "workbook_published", boom)
    monkeypatch.setattr(cli, "published_sheets", boom)
    seen = {}

    def fake(d, cube, wh, published, target, budget_s=900, seed=None, **kw):
        seen["published"] = published
        seen["sheets"] = kw.get("published_sheets", "missing")
        return RunResult(d.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)

    monkeypatch.setattr(cli.run_mod, "run", fake)
    assert cli.main(["check", str(path), "--target", "b"]) == 0
    assert seen["published"] is None
    assert seen["sheets"] is None


def test_check_hands_the_published_sheets_to_the_run(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    monkeypatch.setattr(cli, "published_sheets", lambda d: ["BAN 1", "Roster"])
    seen = {}

    def fake(d, cube, wh, published, target, budget_s=900, seed=None, **kw):
        seen["sheets"] = kw.get("published_sheets")
        return RunResult(d.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)

    monkeypatch.setattr(cli.run_mod, "run", fake)
    assert cli.main(["check", str(path), "--target", "b"]) == 0
    assert seen["sheets"] == ["BAN 1", "Roster"]


def test_check_one_sheet_runs_only_it(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    d = _dashboard()
    d.sheets.append(dataclasses.replace(d.sheets[0], name="Other Sheet"))
    dashfile.save(d, path)
    seen = {}

    def fake(dash, cube, wh, published, target, budget_s=900, seed=None, **_):
        seen["live"] = [s.name for s in dash.sheets if not s.skip]
        r = RunResult(dash.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)
        return r

    monkeypatch.setattr(cli.run_mod, "run", fake)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    assert seen["live"] == ["BAN 1"]
    out = capsys.readouterr().out
    assert "only the named sheets" in out
    assert "NOT VALIDATED" in out


def test_a_partial_production_check_writes_the_result_file(
    monkeypatch, tmp_path, capsys
):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    written = json.loads((tmp_path / "results" / "lit_dashboard.json").read_text())
    assert list(written["entries"]) == ["BAN 1"]
    assert written["validated"] is False
    loc = model_meta.locate(M, tmp_path / "repo" / "model", tmp_path / "repo" / "marts")
    assert model_meta.read_validation(loc)["state"] == "in_progress"
    assert f"{M}: (none) -> in_progress" in capsys.readouterr().out


def test_a_second_partial_check_keeps_the_first_entry(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    assert cli.main(["check", str(path), "--sheet", "Other Sheet"]) == 0
    written = json.loads((tmp_path / "results" / "lit_dashboard.json").read_text())
    assert sorted(written["entries"]) == ["BAN 1", "Other Sheet"]
    loc = model_meta.locate(M, tmp_path / "repo" / "model", tmp_path / "repo" / "marts")
    assert model_meta.read_validation(loc)["state"] == "pass"


def test_check_refuses_verdicts_when_the_model_differs_from_main(
    monkeypatch, tmp_path, capsys
):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    _wire_model(monkeypatch, tmp_path, differs=[tmp_path / "repo" / "model"])
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    assert not (tmp_path / "results").exists()
    loc = model_meta.locate(M, tmp_path / "repo" / "model", tmp_path / "repo" / "marts")
    assert model_meta.read_validation(loc) is None
    assert "differs from origin/main" in capsys.readouterr().out


def test_reset_marks_stale_measures_in_progress(monkeypatch, tmp_path, capsys):
    _, model_dir, marts_dir, _ = _wire_model(monkeypatch, tmp_path)
    loc = model_meta.locate(M, model_dir, marts_dir)
    model_meta.write_validation(
        loc,
        {
            "state": "pass",
            "checked_on": "2026-12-22",
            "dashboards": {"lit_dashboard": "pass"},
            "sql_fingerprints": {"demo_view": "old"},
            "mart_fingerprint": "m1",
        },
    )
    assert cli.main(["reset"]) == 0
    block = model_meta.read_validation(loc)
    assert block["state"] == "in_progress"
    assert block["dashboards"] == {"lit_dashboard": "in_progress"}
    assert block["checked_on"] == "2026-12-22"
    assert M in capsys.readouterr().out


def test_setup_one_sheet_publishes_and_exports_only_it(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    d = _dashboard()
    d.sheets.append(dataclasses.replace(d.sheets[0], name="Other Sheet"))
    dashfile.save(d, path)
    seen = {}

    def fake_setup(dash, tbl, wh, **_):
        seen["live"] = [s.name for s in dash.sheets if not s.skip]
        return []

    import cube_match.setup_sheets as setup_mod

    monkeypatch.setattr(setup_mod, "setup", fake_setup)
    monkeypatch.setattr(cli, "make_tableau", lambda: object())
    assert cli.main(["setup", str(path), "--sheet", "Other Sheet"]) == 0
    assert seen["live"] == ["Other Sheet"]


def test_check_hands_sheet_fingerprints_to_the_run(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    monkeypatch.setattr(cli, "sheet_fingerprints", lambda d: {"BAN 1": "abc"})
    seen = {}

    def fake(d, cube, wh, published, target, budget_s=900, seed=None, **kw):
        seen["fps"] = kw.get("sheet_fingerprints")
        return RunResult(d.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)

    monkeypatch.setattr(cli.run_mod, "run", fake)
    assert cli.main(["check", str(path), "--target", "b"]) == 0
    assert seen["fps"] == {"BAN 1": "abc"}


def test_members_file_records_the_cube_host_and_view_members(monkeypatch, tmp_path):
    class FakeMembersCube:
        host = "example.cubecloudapp.dev"

        def members(self):
            return {
                "v.m": {
                    "type": "number",
                    "kind": "measure",
                    "sql_text": "",
                    "view": True,
                }
            }

    monkeypatch.setattr(cli, "make_cube", lambda args: FakeMembersCube())
    monkeypatch.setenv("CUBE_REST_URL", "https://elsewhere.example/cubejs-api/v1")
    out = tmp_path / "members.json"
    assert cli.main(["members", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["cube_host"] == "example.cubecloudapp.dev"
    assert data["members"] == [
        {"name": "v.m", "view": True, "kind": "measure", "type": "number"}
    ]


def test_check_measure_runs_only_its_sheets(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    d = _measure_dashboard(path)
    d.sheets.append(
        dataclasses.replace(
            d.sheets[0],
            name="Share",
            cube_query={
                "measures": ["demo_view.pct_proficient"],
                "dimensions": ["v.region_name"],
            },
        )
    )
    dashfile.save(d, path)
    seen = {}

    def fake(dash, cube, wh, published, target, budget_s=900, seed=None, **_):
        seen["live"] = [s.name for s in dash.sheets if not s.skip]
        return RunResult(dash.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)

    monkeypatch.setattr(cli.run_mod, "run", fake)
    assert cli.main(["check", str(path), "--measure", M, "--target", "b"]) == 0
    assert seen["live"] == ["BAN 1", "Other Sheet"]


def test_check_pending_skips_checked_sheets(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    seen = {}

    def fake(dash, cube, wh, published, target, budget_s=900, seed=None, **_):
        seen["live"] = [s.name for s in dash.sheets if not s.skip]
        return RunResult(dash.key, target, "2026-12-17T16:00:00+00:00", steps_reached=7)

    monkeypatch.setattr(cli.run_mod, "run", fake)
    assert cli.main(["check", str(path), "--pending"]) == 0
    assert seen["live"] == ["Other Sheet"]


def test_status_prints_measures_offline(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    capsys.readouterr()
    assert cli.main(["status", str(path)]) == 0
    assert f"{M}  in_progress  1/2 sheets" in capsys.readouterr().out


def test_an_unlocatable_measure_does_not_drop_its_sheet(monkeypatch, tmp_path):
    path = _wire(monkeypatch, tmp_path, validated=True)
    d = _measure_dashboard(path)
    d.sheets[1] = dataclasses.replace(
        d.sheets[1],
        cube_query={"measures": [M, "demo_view.nope"], "dimensions": ["v.region_name"]},
    )
    dashfile.save(d, path)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    loc = model_meta.locate(M, tmp_path / "repo" / "model", tmp_path / "repo" / "marts")
    assert model_meta.read_validation(loc)["state"] == "in_progress"


def test_a_failed_fetch_is_named_before_comparing(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    _wire_model(monkeypatch, tmp_path, fetched=False)
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    assert "could not fetch origin/main" in capsys.readouterr().out


def test_docs_page_and_asana_count_measures_from_every_run():
    d = _dashboard()
    result = dict(RESULT, entries={"BAN 1": {"state": "pass", "measures": ["v.pct"]}})
    page = publish.docs_page(d, result)
    assert "1 of 1 measures pass" in page
    assert "| v.pct | pass |" in page
    assert "1 of 1 measures pass" in publish.asana_text(d, result)


def test_docs_page_counts_only_current_entries():
    d = _dashboard()
    result = dict(RESULT, entries={"BAN 1": {"state": "pass", "measures": ["v.pct"]}})
    assert "0 of 1 measures pass" in publish.docs_page(d, result, current={})


def test_a_compile_failure_still_writes_the_result_file(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)

    def boom(members, cube_dir):
        raise RuntimeError("compile-sql.js failed: bad member")

    monkeypatch.setattr(cli.model_meta, "sql_fingerprints", boom)
    assert cli.main(["check", str(path)]) == 0
    assert (tmp_path / "results" / "lit_dashboard.json").exists()
    assert "No verdicts written" in capsys.readouterr().out


def test_a_non_production_cube_writes_no_verdicts(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    _measure_dashboard(path)
    monkeypatch.setattr(cli, "PRODUCTION_CUBE_HOST", "prod.host")
    assert cli.main(["check", str(path), "--sheet", "BAN 1"]) == 0
    assert not (tmp_path / "results").exists()
    assert "not production's Cube" in capsys.readouterr().out


def test_check_pending_with_only_draft_sheets_says_so(monkeypatch, tmp_path, capsys):
    path = _wire(monkeypatch, tmp_path, validated=True)
    d = _measure_dashboard(path)
    for s in d.sheets:
        s.formulas = [dashfile.Formula("n", "a", "b", "draft", "", {})]
    dashfile.save(d, path)
    assert cli.main(["check", str(path), "--pending"]) == 0
    assert "waiting on formula confirmation" in capsys.readouterr().out
