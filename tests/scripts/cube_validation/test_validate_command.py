import contextlib
import json

import pytest
import tableauserverclient as TSC

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import cli, config, explain, pipeline, results, sort, validate

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.cube_client import CubeError

from .test_cli import (  # noqa: F401 (`fakes` is a fixture the tests use)
    DEFINED,
    YML,
    Clock,
    FakeCube,
    _file,
    _latest_run,
    _saved_fingerprints,
    _sort_json,
    _with_decision,
    fakes,
)


@pytest.fixture
def deps(request):
    """The command line's fakes (`test_cli.fakes`)."""
    return request.getfixturevalue("fakes")


def _sorts(bq, since):
    """Whether a reconcile query ran after the first `since` queries."""
    return any("-- outer" in sql for sql in bq.ran[since:])


def test_validate_compares_then_sorts_on_one_cube(deps, tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(
        cli, "make_cube", lambda url, secret, email: made.append(url) or deps.cube
    )
    events = []
    compiled, meta = deps.cube.compiled, deps.cube.meta
    monkeypatch.setattr(
        deps.cube, "compiled", lambda q: events.append("compiled") or compiled(q)
    )
    monkeypatch.setattr(deps.cube, "meta", lambda: events.append("meta") or meta())
    path = _file(tmp_path)

    assert cli.main(["validate", str(path)]) == 0

    run_json = _latest_run(tmp_path)
    assert (run_json.parent / sort.FILE).exists()
    assert len(made) == 1
    # The sort asks for the model after the compare compiled its queries.
    assert events.index("compiled") < len(events) - 1 - events[::-1].index("meta")


def test_validate_says_once_that_a_dev_build_rekeys_nothing(
    deps, tmp_path, monkeypatch, capsys
):
    # Read as a dev build while the fakes still answer the production fact, so
    # compare makes a run and the re-key is asked again.
    monkeypatch.setattr(cli.verdicts, "from_production", lambda cfg, own: False)

    cli.main(["validate", str(_file(tmp_path))])

    assert capsys.readouterr().out.count("nothing re-keyed: decisions belong") == 1


def test_validate_skips_the_sort_when_nothing_changed(deps, tmp_path, capsys):
    path = _file(tmp_path)
    assert cli.main(["validate", str(path)]) == 0
    before = len(deps.bq.ran)
    capsys.readouterr()

    assert cli.main(["validate", str(path)]) == 0

    out = capsys.readouterr().out
    assert "Nothing to sort" in out
    assert not _sorts(deps.bq, before)


def test_validate_sorts_after_an_explanation_changed(
    deps, tmp_path, capsys, monkeypatch
):
    path = _file(tmp_path)
    assert cli.main(["validate", str(path)]) == 0
    sorted_once = _sort_json(tmp_path).read_text()
    monkeypatch.setattr(explain, "run_stored", lambda cfg, run, d, **k: [])
    folder = explain.explanations_dir(path, "v")
    folder.mkdir(parents=True)
    (folder / "ada-region__miami.sql").write_text("select 1\n")
    capsys.readouterr()

    assert cli.main(["validate", str(path)]) == 0

    assert "Nothing to sort" not in capsys.readouterr().out
    assert _sort_json(tmp_path).read_text() != sorted_once


def test_validate_applies_changed_decisions_before_sorting(deps, tmp_path, capsys):
    path = _file(tmp_path)
    assert cli.main(["validate", str(path)]) == 0
    _with_decision(_saved_fingerprints(tmp_path), tmp_path, call="deliberate")
    capsys.readouterr()

    assert cli.main(["validate", str(path)]) == 0

    captured = capsys.readouterr()
    assert "Re-applied decisions" in captured.out
    # The re-key waits for them, and says the command applies them.
    assert "`validate` applies them below, then re-keys" in captured.out
    assert "reapply` it" not in captured.out + captured.err


def test_validate_stops_before_the_sort_when_compare_refuses(deps, tmp_path, capsys):
    deps.cube.dropped = {"v.attendance_value"}
    path = _file(tmp_path)

    assert cli.main(["validate", str(path)]) == 1

    err = capsys.readouterr().err
    assert "refused at compare: " in err
    assert "refused: " not in err
    assert not list((tmp_path / "cache").glob("**/sort.json"))


def test_validate_without_a_cube_refuses_before_comparing(deps, tmp_path, monkeypatch):
    monkeypatch.delenv("CUBE_REST_URL")

    assert cli.main(["validate", str(_file(tmp_path))]) == 1

    assert deps.bq.ran == []


def _formula_decision(path, run_json, *, reapply=True):
    """Record a formula decision on the run's formula difference, as `decide`
    would, then re-apply it; without `reapply`, as a hand edit leaves it."""
    measure = json.loads(run_json.read_text())["measure_fingerprints"]["ada-region"]
    config.write_decision(
        path,
        {
            "id": "ada-formula",
            "comparison": "ada-region",
            "formula": True,
            "call": "deliberate",
            "reason": "The dashboard rounds before it averages.",
            "task": "",
            "fingerprints": {
                "kinds": "all_rows_matched",
                "measure": measure,
                "sheet": "abc",
            },
        },
    )
    if reapply:
        assert cli.main(["reapply", str(path)]) == 0
    return measure


def test_validate_rekeys_before_comparing(deps, tmp_path, monkeypatch, capsys):
    deps.bq.cells = [{"regions_region_name": "Newark", "value": 0.95}]
    path = _file(tmp_path, DEFINED)
    assert cli.main(["compare", str(path)]) == 0
    old = _formula_decision(path, _latest_run(tmp_path))
    # The validator now reads the same formula as another fingerprint.
    monkeypatch.setattr(pipeline, "measure_fingerprint", lambda cfg, c, ex: "m-new")
    capsys.readouterr()

    assert cli.main(["validate", str(path)]) == 0

    out = capsys.readouterr().out
    assert "Re-keyed ada-region" in out
    (decision,) = config.load_view_config(path).decisions
    assert decision.fingerprints["measure"] == "m-new" != old
    run = json.loads(_latest_run(tmp_path).read_text())
    assert run["applied"]["reconfirm"] == []
    items = json.loads(_sort_json(tmp_path).read_text())["items"]
    assert "ada-region:formula" not in {i["id"] for i in items}


def test_validate_rekeys_a_hand_written_decision_in_one_run(
    deps, tmp_path, monkeypatch, capsys
):
    deps.bq.cells = [{"regions_region_name": "Newark", "value": 0.95}]
    path = _file(tmp_path, DEFINED)
    assert cli.main(["compare", str(path)]) == 0
    old = _formula_decision(path, _latest_run(tmp_path), reapply=False)
    monkeypatch.setattr(pipeline, "measure_fingerprint", lambda cfg, c, ex: "m-new")
    capsys.readouterr()

    assert cli.main(["validate", str(path)]) == 0

    out = capsys.readouterr().out
    assert out.index("Re-applied decisions") < out.index("Re-keyed ada-region")
    (decision,) = config.load_view_config(path).decisions
    assert decision.fingerprints["measure"] == "m-new" != old
    run = json.loads(_latest_run(tmp_path).read_text())
    assert run["applied"]["reconfirm"] == []
    assert run["measure_fingerprints"]["ada-region"] == "m-new"
    items = json.loads(_sort_json(tmp_path).read_text())["items"]
    assert "ada-region:formula" not in {i["id"] for i in items}


def test_validate_rewrites_stale_verdicts_when_it_skips_the_sort(
    deps, tmp_path, capsys
):
    path = _file(tmp_path)
    assert cli.main(["validate", str(path)]) == 0
    cfg = config.load_view_config(path)
    written = cli.verdicts.path(cfg, path.parent)
    # As a sort whose verdict write declined, or stopped before it, leaves it.
    assert cli.verdicts.mark_stale(cfg, path.parent) == written
    assert json.loads(written.read_text())["stale"] is True
    capsys.readouterr()

    assert cli.main(["validate", str(path)]) == 0

    assert "Nothing to sort" in capsys.readouterr().out
    assert json.loads(written.read_text())["stale"] is False


def test_validate_all_sorts_the_run_it_compares(deps, tmp_path, capsys):
    path = _file(tmp_path)
    assert cli.main(["validate", str(path)]) == 0
    capsys.readouterr()

    assert cli.main(["validate", str(path), "--all"]) == 0

    out = capsys.readouterr().out
    assert "Nothing to sort" not in out
    assert f"Saved {_sort_json(tmp_path)}" in out


def test_should_sort_is_true_for_a_narrowed_saved_sort(deps, tmp_path, monkeypatch):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    monkeypatch.setattr(explain, "run_stored", lambda cfg, run, d, **k: [])
    argv = ["sort", str(path), "--no-trace", "--comparison", "ada-region"]
    assert cli.main(argv) == 0
    assert sort.INPUTS_KEY not in json.loads(_sort_json(tmp_path).read_text())
    cfg = config.load_view_config(path)
    run, run_json = results.latest_run(cfg, tmp_path / "cache")

    assert validate.should_sort(
        cfg,
        run,
        run_json,
        base=path.parent,
        explanations=explain.explanations_dir(path, cfg.key),
        sorted_on={"cube_host": "cube.test", "tree": None},
    )


@pytest.fixture
def local_main(deps, monkeypatch, tmp_path):
    """`--local-main` served by the fakes' Cube from main's tree `t1`, offline:
    the session itself is replaced (no fetch, export or server), and the
    verdict writes' read of main's tree (`verdicts.main_tree_of`) gets `t1`
    with no git call."""

    @contextlib.contextmanager
    def session(args, known, check):
        check("t1")
        yield (deps.cube, "localhost:4000", {"commit": "abc", "tree": "t1"})

    monkeypatch.setattr(cli, "_local_main_session", session)
    monkeypatch.setattr(cli.local_main, "repo_root", lambda path: tmp_path)
    monkeypatch.setattr(cli.local_main, "main_tree", lambda repo: "t1")
    return deps


class UnreachableCube(FakeCube):
    """A Cube Cloud that answers every compile with an error."""

    def compiled(self, query):
        raise CubeError("Cube GET did not answer: timed out")


def _validated(base, monkeypatch, cloud=None):
    """Run `validate --local-main` on a fresh file and cache under `base`, on
    a fresh clock, and return its exit code and verdicts file text. Without
    `cloud`, Cube Cloud's secret is unset, so the deployed check is skipped."""
    base.mkdir()
    monkeypatch.setattr(cli, "cache_root", lambda: base / "cache")
    monkeypatch.setattr(cli, "utcnow", Clock())
    if cloud is None:
        monkeypatch.delenv("CUBE_API_SECRET", raising=False)
    else:
        monkeypatch.setenv("CUBE_API_SECRET", "not-a-secret")
        monkeypatch.setattr(cli, "make_cube", lambda url, secret, email: cloud)
    path = _file(base)
    code = cli.main(["validate", str(path), "--local-main"])
    written = cli.verdicts.path(config.load_view_config(path), path.parent)
    return code, written.read_text()


def test_deployed_check_never_fails_the_command(
    local_main, tmp_path, monkeypatch, capsys
):
    skipped_code, skipped = _validated(tmp_path / "skipped", monkeypatch)
    assert skipped_code == 0
    assert (
        "Cube Cloud not checked: set CUBE_REST_URL and CUBE_API_SECRET"
        in capsys.readouterr().out
    )

    code, checked = _validated(tmp_path / "checked", monkeypatch, UnreachableCube())

    assert code == 0
    out = capsys.readouterr().out
    assert out.index("== Sort ==") < out.index("== Cube Cloud ==")
    assert "Cube Cloud (cube.test) compiles 0 of 1 comparisons the same." in out
    assert "ada-region: Cube Cloud cannot compile it: Cube GET did not answer" in out
    # The verdicts are what the same run writes with the check skipped.
    assert checked == skipped
    assert json.loads(checked)["stale"] is False
    deployed = json.loads(
        next((tmp_path / "checked" / "cache").glob("**/deployed.json")).read_text()
    )
    assert deployed == {
        "cube_host": "cube.test",
        "tree": "t1",
        "same": [],
        "differs": [],
        "cannot_compile": ["ada-region"],
    }


def test_deployed_check_reports_an_error_and_exits_0(
    local_main, tmp_path, monkeypatch, capsys
):
    def broken(url, secret, email):
        raise ValueError("no client")

    monkeypatch.setattr(cli, "make_cube", broken)

    assert cli.main(["validate", str(_file(tmp_path)), "--local-main"]) == 0

    assert "Cube Cloud not checked: ValueError: no client" in capsys.readouterr().out


def test_deployed_check_error_drops_userinfo_from_urls(
    local_main, tmp_path, monkeypatch, capsys
):
    def broken(url, secret, email):
        raise ValueError("cannot reach https://u:p@cube.test/cubejs-api")

    monkeypatch.setattr(cli, "make_cube", broken)

    assert cli.main(["validate", str(_file(tmp_path)), "--local-main"]) == 0

    out = capsys.readouterr().out
    assert "cannot reach https://cube.test/cubejs-api" in out
    assert "u:p@" not in out


def test_deployed_check_needs_production_cube(
    local_main, tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("CUBE_REST_URL", "http://other.test/cubejs-api/v1")

    assert cli.main(["validate", str(_file(tmp_path)), "--local-main"]) == 0

    out = capsys.readouterr().out
    assert "Cube Cloud not checked: the Cube URL names other.test" in out
    assert not list((tmp_path / "cache").glob("**/deployed.json"))


def test_deployed_check_is_skipped_without_local_main(deps, tmp_path, capsys):
    assert cli.main(["validate", str(_file(tmp_path))]) == 0

    out = capsys.readouterr().out
    assert "== Cube Cloud ==" in out
    assert "Cube Cloud was queried directly; main's model was not checked." in out
    assert not list((tmp_path / "cache").glob("**/deployed.json"))


def test_validate_checks_sheets_before_the_sort(local_main, tmp_path, capsys):
    path = _file(tmp_path)

    assert cli.main(["validate", str(path), "--local-main"]) == 0

    out = capsys.readouterr().out
    assert out.index("== Sheets ==") < out.index("== Sort ==")
    assert (tmp_path / "cache" / "v" / "coverage.json").exists()


def test_validate_goes_on_when_tableau_errs_on_the_sheet_check(
    local_main, tmp_path, monkeypatch, capsys
):
    # Only the coverage step calls this; compare reads the same fake.
    def boom(twb, views):
        raise TSC.ServerResponseError("404", "Resource Not Found", "gone")

    monkeypatch.setattr(cli.sheet_coverage, "published_worksheets", boom)
    path = _file(tmp_path)

    assert cli.main(["validate", str(path), "--local-main"]) == 0

    captured = capsys.readouterr()
    assert "Sheets not checked: workbook wb-1: 404 Resource Not Found" in captured.out
    assert "refused at" not in captured.err
    assert "== Sort ==" in captured.out
