from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts/asana_sync.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("asana_sync", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["asana_sync"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mod(monkeypatch):
    # No token: importing must still do nothing.
    monkeypatch.delenv("ASANA_PAT", raising=False)
    return _load()


def test_import_has_no_side_effects(mod):
    assert callable(mod.main)


def test_dashboard_gids_reads_the_tag(mod):
    tasks = [
        {"gid": "1", "tags": [{"name": "dashboard"}]},
        {"gid": "2", "tags": []},
        {"gid": "3", "tags": [{"name": "Dashboard"}, {"name": "x"}]},
    ]
    assert mod.dashboard_gids(tasks) == ["1", "3"]


def test_row_kind_from_tags(mod):
    assert mod.row_kind({"tags": [{"name": "measure"}]}) == "measure"
    assert mod.row_kind({"tags": [{"name": "needs-data"}, {"name": "dimension"}]}) == (
        "dimension"
    )
    assert mod.row_kind({"tags": []}) is None


def test_want_status_table_rules(mod):
    mart = {"kind": "mart", "completed": False}
    view = {"kind": "view", "completed": False}
    assert (
        mod.want_status(live=False, stage_blockers=[mart, view], needs_line=None)
        == "needs-data"
    )
    assert (
        mod.want_status(live=False, stage_blockers=[view], needs_line=None)
        == "needs-cube"
    )
    assert (
        mod.want_status(live=False, stage_blockers=[], needs_line="data")
        == "needs-data"
    )
    assert mod.want_status(live=True, stage_blockers=[mart], needs_line=None) is None
    assert mod.want_status(live=False, stage_blockers=[], needs_line=None) is None


def test_want_status_ignores_done_blockers(mod):
    done_mart = {"kind": "mart", "completed": True}
    assert (
        mod.want_status(live=False, stage_blockers=[done_mart], needs_line="cube")
        == "needs-cube"
    )


def _tags(*names):
    return [{"name": n} for n in names]


_gids = iter(range(1, 10**6))


def task(name, tags=(), notes="", completed=False):
    return {
        "gid": f"t{next(_gids)}",
        "name": name,
        "tags": _tags(*tags),
        "notes": notes,
        "completed": completed,
    }


def test_row_under_a_work_issue_under_the_hub_takes_the_issue_status(mod):
    hub = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    work = task("#7001 | feat(dbt): add tier · fct_x", completed=False)
    row = task("pct_tier", tags=["measure"])
    rows, _ = mod.rows_under(
        {"gid": "D"}, {"D": [hub], hub["gid"]: [work], work["gid"]: [row]}
    )
    assert rows == [(row, work)]
    assert (
        mod.want_status_pr(live=False, parent=work, parent_blockers=[]) == "needs-data"
    )


def test_row_under_a_pr_task_under_the_build_task_takes_the_pr_status(mod):
    build = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    pr = task("#7101 | feat(dbt): add tier to fct_x")
    row = task("pct_tier", tags=["measure"])
    rows, _ = mod.rows_under(
        {"gid": "D"}, {"D": [build], build["gid"]: [pr], pr["gid"]: [row]}
    )
    assert rows == [(row, pr)]
    assert mod.want_status_pr(live=False, parent=pr, parent_blockers=[]) == "needs-data"


def test_approval_subtasks_under_the_decisions_task_are_not_rows(mod):
    build = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    decisions = task("Decisions: Literacy Dashboard")
    approvals = [
        task("Half-days count as absences (fix the dashboard)"),
        task("Tier comes from the latest benchmark (deliberate)"),
    ]
    assert mod.rows_under(
        {"gid": "D"},
        {
            "D": [build],
            build["gid"]: [decisions],
            decisions["gid"]: approvals,
        },
    ) == ([], [])


def test_row_directly_under_the_hub_has_no_work_parent(mod):
    hub = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    row = task("pct_tier", tags=["measure"], notes="Needs: cube")
    rows, _ = mod.rows_under({"gid": "D"}, {"D": [hub], hub["gid"]: [row]})
    assert rows == [(row, None)]


def test_validate_task_is_not_a_work_item_but_an_owner_review_is(mod):
    assert not mod.is_work_item(task("#6641 | test(cube): validate CARAT in Cube"))
    assert mod.is_work_item(
        task("#7100 | Validate CARAT in Cube: owner review 2026-12-08")
    )


def test_legacy_layouts_keep_their_status(mod):
    placeholder = task("PR (dbt): add tier · fct_x")
    promoted = task("#6280 | feat(cube): add bucket")
    r1, r2 = task("a", tags=["measure"]), task("b", tags=["dimension"])
    rows, _ = mod.rows_under(
        {"gid": "D"},
        {
            "D": [placeholder, promoted],
            placeholder["gid"]: [r1],
            promoted["gid"]: [r2],
        },
    )
    assert rows == [(r1, placeholder), (r2, promoted)]


def test_untagged_subtask_of_a_pr_under_the_hub_is_reported(mod):
    hub = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    work = task("#7002 | feat(cube): add bucket · fct_x")
    loose = task("check the sheet")
    _, untagged = mod.rows_under(
        {"gid": "D"}, {"D": [hub], hub["gid"]: [work], work["gid"]: [loose]}
    )
    assert untagged == [(loose, work)]


def test_pr_type_from_bracket(mod):
    assert mod.pr_type("PR SW1 (dbt): fct_sight_words") == "dbt"
    assert mod.pr_type("PR SW2 (Cube): sight_words cube and sight_words_view") == "cube"


def test_pr_type_from_synced_name(mod):
    assert mod.pr_type("#6461 | feat(cube): build Literacy Dashboard in Cube") == "cube"
    assert (
        mod.pr_type("#6394 | feat(dbt,cube): make assessment tagging checks possible")
        == "dbt"
    )
    assert mod.pr_type("Validate Literacy Dashboard in Cube") is None
    assert mod.pr_type("Already in Cube") is None


def test_rows_under_finds_both_depths(mod):
    dash = {"gid": "D"}
    direct = {"gid": "m1", "name": "% Proficient", "tags": _tags("measure")}
    pr = {"gid": "P", "name": "PR L1 (Cube): percentile", "tags": []}
    work = {"gid": "w", "name": "PM design: answer", "tags": []}
    dim = {"gid": "d1", "name": "national_percentile", "tags": _tags("dimension")}
    rows, untagged = mod.rows_under(dash, {"D": [direct, pr, work], "P": [dim]})
    assert rows == [(direct, None), (dim, pr)]
    assert untagged == []


def test_rows_under_skips_table_tasks(mod):
    table = {"gid": "T", "name": "fct_sight_words", "tags": []}
    row = {"gid": "r", "name": "Sight word", "tags": _tags("dimension")}
    rows, untagged = mod.rows_under({"gid": "D"}, {"D": [table], "T": [row]})
    assert rows == [] and untagged == []


def test_untagged_subtask_of_a_pr_is_reported_and_of_a_work_item_is_not(mod):
    pr = {"gid": "P", "name": "PR SW2 (Cube): sight_words cube", "tags": []}
    item = {"gid": "H", "name": "Already in Cube", "tags": []}
    a = {"gid": "a", "name": "quiz number", "tags": []}
    b = {"gid": "b", "name": "value group", "tags": []}
    rows, untagged = mod.rows_under({"gid": "D"}, {"D": [pr, item], "P": [a], "H": [b]})
    assert rows == []
    assert untagged == [(a, pr)]


def test_direct_rows_include_an_untagged_used_by_child_as_a_dimension(mod):
    deferred = {
        "gid": "d",
        "name": "MTSS enrollment",
        "tags": [],
        "notes": "Used by: https://app.asana.com/0/0/1213823922716082/f\nDeferred: no data.",
    }
    legacy = {"gid": "m", "name": "% proficient", "tags": [], "notes": "Status: open"}
    tagged = {"gid": "t", "name": "Tier", "tags": _tags("measure"), "notes": ""}
    pr = {"gid": "p", "name": "PR (dbt): open fields · fct_a", "tags": [], "notes": ""}
    table = {"gid": "T", "name": "fct_a", "tags": _tags("dimension"), "notes": ""}
    assert mod.direct_rows([deferred, legacy, tagged, pr, table]) == [
        (deferred, "dimension"),
        (legacy, "measure"),
        (tagged, "measure"),
    ]


def test_open_dbt_blocker_is_needs_data(mod):
    parent = {"name": "PR PM4 (Cube): PM cubes", "completed": False}
    dbt = {"name": "PR PM1 to PM3 (dbt): DIBELS PM facts", "completed": False}
    done_dbt = dict(dbt, completed=True)
    assert (
        mod.want_status_pr(live=False, parent=parent, parent_blockers=[dbt])
        == "needs-data"
    )
    assert (
        mod.want_status_pr(live=False, parent=parent, parent_blockers=[done_dbt])
        == "needs-cube"
    )
    assert (
        mod.want_status_pr(live=False, parent=parent, parent_blockers=[])
        == "needs-cube"
    )


def test_open_dbt_parent_is_needs_data(mod):
    parent = {"name": "PR SW1 (dbt): fct_sight_words", "completed": False}
    assert (
        mod.want_status_pr(live=False, parent=parent, parent_blockers=[])
        == "needs-data"
    )


def test_merged_parent_not_live_is_needs_cube(mod):
    parent = {"name": "PR L1 (Cube): national_percentile", "completed": True}
    assert (
        mod.want_status_pr(live=False, parent=parent, parent_blockers=[])
        == "needs-cube"
    )


def test_live_row_has_no_status(mod):
    parent = {"name": "PR L1 (Cube): national_percentile", "completed": False}
    assert mod.want_status_pr(live=True, parent=parent, parent_blockers=[]) is None


# ---------------------------------------------------------------- main() with git and Asana stubbed
D = "1213823922716082"
PR = "9000000000000001"
ROW = "9000000000000002"
VIEW_YML = (
    "views:\n  - name: v\n    cubes:\n"
    "      - join_path: student_assessment_scores\n        includes:\n"
    "          - pct_proficient\n"
)
CUBE_YML = (
    "cubes:\n  - name: student_assessment_scores\n    measures:\n"
    "      - name: pct_proficient\n"
)


def _stub_main(
    mod,
    monkeypatch,
    *,
    views=True,
    row_done=False,
    notes="Where it lives: pct_proficient",
    extra_tags=(),
    verdicts=None,
    git_calls=None,
):
    """Stub git and Asana for main(); `verdicts` is `{path: text}` of the verdict
    files on origin/main, and `git_calls` collects each git call's args."""
    writes = []
    verdicts = verdicts or {}

    def git(*args, check=False):
        if git_calls is not None:
            git_calls.append(args)
        if args[0] == "ls-tree" and args[-1] == mod.VERDICTS_PATH:
            return "".join(f"{p}\n" for p in verdicts)
        if args[0] == "show" and args[1].startswith("origin/main:" + mod.VERDICTS_PATH):
            return verdicts.get(args[1].split(":", 1)[1], "")
        if args[0] == "ls-tree":
            if args[-1].endswith("views"):
                return "src/cube/model/views/v.yml\n" if views else ""
            return "src/cube/model/cubes/c.yml\n"
        if args[0] == "show":
            return VIEW_YML if args[1].endswith("v.yml") else CUBE_YML
        return ""

    row = {
        "gid": ROW,
        "name": "% Proficient",
        "completed": row_done,
        "notes": notes,
        "tags": [{"name": "measure", "gid": mod.MEASURE_TAG}]
        + [{"name": n, "gid": f"tag-{n}"} for n in extra_tags],
        "dependencies": [],
    }
    data = {
        f"/workspaces/{mod.WORKSPACE}/tags": [
            {"name": n, "gid": f"tag-{n}"}
            for n in ("needs-data", "needs-cube", "validated", "dimension")
        ],
        f"/projects/{mod.PROJECT}/tasks": [
            {"gid": D, "name": "Literacy Dashboard", "tags": [{"name": "dashboard"}]}
        ],
        f"/tasks/{D}/subtasks": [
            {
                "gid": PR,
                "name": "PR L1 (Cube): percentile",
                "completed": False,
                "notes": "",
                "tags": [],
                "num_subtasks": 1,
            }
        ],
        f"/tasks/{PR}/subtasks": [row],
    }
    monkeypatch.setattr(mod, "git", git)
    monkeypatch.setattr(mod, "get_all", lambda path, params: data.get(path, []))
    monkeypatch.setattr(mod, "write", lambda desc, *a: writes.append(desc))
    monkeypatch.setenv("ASANA_PAT", "test-token")
    return writes


def test_a_validated_tag_on_a_row_is_left_alone(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch, extra_tags=["validated"])
    assert mod.main(["--only", D, "--apply"]) == 0
    assert _row_writes(writes)
    assert not [w for w in writes if "validated" in w]


@pytest.mark.parametrize("flag", ["--only", "--section"])
def test_only_or_section_without_a_value_stops(mod, monkeypatch, flag):
    writes = _stub_main(mod, monkeypatch)
    with pytest.raises(SystemExit, match=flag):
        mod.main([flag])
    with pytest.raises(SystemExit, match=flag):
        mod.main(["--apply", flag])
    assert writes == []


def test_main_lists_an_untagged_task_under_a_work_pr(mod, monkeypatch, capsys):
    _stub_main(mod, monkeypatch)
    inner = mod.get_all
    loose = {
        "gid": "9000000000000012",
        "name": "check the sheet",
        "completed": False,
        "notes": "",
        "tags": [],
        "dependencies": [],
    }

    def get_all(path, params):
        if path == f"/tasks/{PR}/subtasks":
            return inner(path, params) + [loose]
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--only", D]) == 0
    out = capsys.readouterr().out
    section = out.split("Tasks under a PR with no measure or dimension tag")[1]
    assert (
        "check the sheet (9000000000000012) under PR L1 (Cube): percentile"
        in section.split("\n\n")[0]
    )


def test_empty_cube_read_stops_before_any_write(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch, views=False, row_done=True)
    with pytest.raises(SystemExit, match="no Cube view files"):
        mod.main(["--only", D])
    assert writes == []


def test_main_asks_for_no_umbrella_task(mod, monkeypatch):
    # table tasks are all top-level; a hard-coded parent task that is gone 404s the run
    _stub_main(mod, monkeypatch)
    seen = []
    inner = mod.get_all

    def get_all(path, params):
        seen.append(path)
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--only", D]) == 0
    assert not [p for p in seen if p.startswith("/tasks/1219235117880911")]


def test_measure_row_on_a_table_keeps_its_measure_tag(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch)
    table = "9000000000000003"
    row = {
        "gid": "9000000000000004",
        "name": "% sight words mastered",
        "completed": False,
        "notes": f"Used by: https://app.asana.com/0/0/{D}/f",
        "tags": [{"name": "measure", "gid": mod.MEASURE_TAG}],
        "dependencies": [],
    }
    inner = mod.get_all

    def get_all(path, params):
        if path == f"/projects/{mod.PROJECT}/tasks":
            return inner(path, params) + [
                {"gid": table, "name": "fct_sight_words", "tags": []}
            ]
        if path == f"/tasks/{table}/subtasks":
            return [row]
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--only", D]) == 0
    assert not [w for w in writes if "% sight words mastered" in w and "dimension" in w]


def test_dashboards_in_section(mod):
    tasks = [
        {
            "gid": "1",
            "tags": [{"name": "dashboard"}],
            "memberships": [{"section": {"name": "1 · Assessments"}}],
        },
        {
            "gid": "2",
            "tags": [{"name": "dashboard"}],
            "memberships": [{"section": {"name": "1 · Attendance"}}],
        },
        {
            "gid": "3",
            "tags": [],
            "memberships": [{"section": {"name": "1 · Assessments"}}],
        },
    ]
    assert mod.dashboards_in_section(tasks, "1 · Assessments") == ["1"]
    assert mod.dashboards_in_section(tasks, None) == ["1", "2"]


def test_untagged_row_with_used_by_under_pr_is_a_dimension(mod):
    pr = {"gid": "P", "name": "PR SW2 (Cube): sight_words cube", "tags": []}
    field = {
        "gid": "f",
        "name": "Quiz number",
        "tags": [],
        "notes": "Used by: https://app.asana.com/0/0/1213823922716082/f",
    }
    loose = {"gid": "x", "name": "check the sheet", "tags": [], "notes": ""}
    rows, untagged = mod.rows_under({"gid": "D"}, {"D": [pr], "P": [field, loose]})
    assert rows == [(field, pr)]
    assert untagged == [(loose, pr)]


def _with_table(mod, monkeypatch, writes_list):
    table = "9000000000000005"
    dim = {
        "gid": "9000000000000006",
        "name": "Region",
        "completed": True,
        "notes": f"Used by: https://app.asana.com/0/0/{D}/f\nWhere it lives: pct_proficient",
        "tags": [{"name": "dimension", "gid": "tag-dimension"}],
        "dependencies": [],
    }
    inner = mod.get_all

    def get_all(path, params):
        if path == f"/projects/{mod.PROJECT}/tasks":
            return inner(path, params) + [
                {"gid": table, "name": "dim_regions", "tags": []}
            ]
        if path == f"/tasks/{table}/subtasks":
            return [dim]
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    return table


def test_no_dashboard_gets_table_blocker_links(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch)
    _with_table(mod, monkeypatch, writes)
    inner = mod.get_all

    def get_all(path, params):
        if path == f"/tasks/{D}/subtasks":
            return []  # a dashboard with no PR tasks
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--only", D]) == 0
    assert not [w for w in writes if "block it" in w]


def test_section_limits_the_run(mod, monkeypatch):
    _stub_main(mod, monkeypatch)
    inner = mod.get_all
    other = "9000000000000009"

    def get_all(path, params):
        if path == f"/projects/{mod.PROJECT}/tasks":
            return [
                {
                    "gid": D,
                    "name": "Literacy Dashboard",
                    "tags": [{"name": "dashboard"}],
                    "memberships": [{"section": {"name": "1 · Assessments"}}],
                },
                {
                    "gid": other,
                    "name": "Attendance Dashboard",
                    "tags": [{"name": "dashboard"}],
                    "memberships": [{"section": {"name": "1 · Attendance"}}],
                },
            ]
        if path == f"/tasks/{other}/subtasks":
            raise AssertionError("read a dashboard outside the section")
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--section", "1 · Assessments"]) == 0


def test_work_items_under_a_pr_are_not_reported_as_rows(mod, monkeypatch, capsys):
    _stub_main(mod, monkeypatch)
    inner = mod.get_all
    item = {
        "gid": "9000000000000010",
        "name": "#4393 | feat(dbt): an earlier PR",
        "completed": True,
        "notes": "",
        "tags": [],
        "dependencies": [],
    }

    def get_all(path, params):
        if path == f"/tasks/{PR}/subtasks":
            return inner(path, params) + [item]
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--only", D]) == 0
    assert "no measure or dimension tag" not in capsys.readouterr().out


def test_main_tags_an_untagged_used_by_row_under_a_pr(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch)
    inner = mod.get_all
    field = {
        "gid": "9000000000000011",
        "name": "Quiz number",
        "completed": False,
        "notes": f"Used by: https://app.asana.com/0/0/{D}/f",
        "tags": [],
        "dependencies": [],
    }

    def get_all(path, params):
        if path == f"/tasks/{PR}/subtasks":
            return inner(path, params) + [field]
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    assert mod.main(["--only", D]) == 0
    assert "[dimension] Quiz number: add 'dimension' tag" in writes


def _nested_main(mod, monkeypatch, container, row):
    writes = _stub_main(mod, monkeypatch)
    inner = mod.get_all
    box = {**container, "gid": "9000000000000020", "num_subtasks": 1, "tags": []}

    def get_all(path, params):
        if path == f"/tasks/{D}/subtasks":
            return [box]
        if path == f"/tasks/{box['gid']}/subtasks":
            return [row]
        return inner(path, params)

    monkeypatch.setattr(mod, "get_all", get_all)
    return writes


def _needs_row(gid):
    return {
        "gid": gid,
        "name": "Quiz number",
        "completed": False,
        "notes": "Needs: cube",
        "tags": [{"name": "measure", "gid": "tag-measure"}],
        "dependencies": [],
    }


def test_main_syncs_a_row_under_the_hub_by_its_needs_line(mod, monkeypatch):
    row = _needs_row("9000000000000021")
    writes = _nested_main(
        mod,
        monkeypatch,
        {
            "name": "#6461 | feat(cube): build Literacy Dashboard in Cube",
            "completed": False,
            "notes": "",
        },
        row,
    )
    assert mod.main(["--only", D]) == 0
    assert [w for w in writes if "needs-cube" in w and "Quiz number" in w]


def test_main_syncs_a_row_under_a_holder_by_its_needs_line(mod, monkeypatch):
    row = _needs_row("9000000000000022")
    writes = _nested_main(
        mod,
        monkeypatch,
        {"name": "Already in Cube", "completed": False, "notes": ""},
        row,
    )
    assert mod.main(["--only", D]) == 0
    assert [w for w in writes if "needs-cube" in w and "Quiz number" in w]


def test_row_under_a_completed_dbt_work_issue_needs_cube(mod):
    hub = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    work = task("#7001 | feat(dbt): add tier · fct_x", completed=True)
    row = task("pct_tier", tags=["measure"])
    rows, _ = mod.rows_under(
        {"gid": "D"}, {"D": [hub], hub["gid"]: [work], work["gid"]: [row]}
    )
    assert rows == [(row, work)]
    assert (
        mod.want_status_pr(live=False, parent=work, parent_blockers=[]) == "needs-cube"
    )


PROD = "safe-hollsopple.gcp-us-central1.cubecloudapp.dev"


def test_members_file_gives_view_members_only(mod, tmp_path):
    p = tmp_path / "members.json"
    p.write_text(
        json.dumps(
            {
                "members": [
                    {"name": "scores_view.pct_tier", "view": True},
                    {"name": "fct_scores.pct_tier", "view": False},
                ],
                "cube_host": PROD,
            }
        )
    )
    shipped, _ = mod.shipped_from_members(p)
    assert shipped == {"scores_view.pct_tier", "pct_tier"}


@pytest.mark.parametrize("text", [None, "not json", '{"members": []}'])
def test_unusable_members_file_stops_before_any_write(mod, monkeypatch, tmp_path, text):
    writes = _stub_main(mod, monkeypatch, row_done=True)
    p = tmp_path / "members.json"
    if text is not None:
        p.write_text(text)
    with pytest.raises(SystemExit, match="members.json"):
        mod.main(["--only", D, "--members", str(p), "--apply"])
    assert writes == []


def test_members_file_replaces_the_origin_main_read_of_views_only(
    mod, monkeypatch, tmp_path
):
    calls = []
    writes = _stub_main(
        mod,
        monkeypatch,
        verdicts=_verdicts("a", D, {"pct_proficient": "pass"}),
        git_calls=calls,
    )
    p = tmp_path / "members.json"
    p.write_text(
        json.dumps(
            {
                "members": [
                    {"name": "v.pct_proficient", "view": True},
                    {"name": "student_assessment_scores.pct_proficient", "view": False},
                ],
                "cube_host": PROD,
            }
        )
    )
    assert mod.main(["--only", D, "--members", str(p), "--apply"]) == 0
    assert any("done" in w.lower() or "complet" in w.lower() for w in writes)
    # Verdicts still come from origin/main; no view or cube file is read.
    assert ("fetch", "origin", "main", "-q") in calls
    assert all(
        mod.VERDICTS_PATH in " ".join(c) for c in calls if c[0] in ("ls-tree", "show")
    )
    assert _validated_writes(writes) == ["[measure] % Proficient: add 'validated'"]


def test_a_failed_fetch_stops_before_any_write(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch, extra_tags=["validated"])
    stubbed = mod.git

    def git(*args, check=False):
        if args[0] == "fetch":
            assert check, "the fetch must be checked"
            raise SystemExit("git fetch origin main failed")
        return stubbed(*args)

    monkeypatch.setattr(mod, "git", git)
    with pytest.raises(SystemExit, match="fetch"):
        mod.main(["--only", D, "--apply"])
    assert writes == []


def test_git_with_check_exits_on_a_failed_command(mod, monkeypatch):
    class Done:
        returncode = 128
        stdout = ""
        stderr = "fatal: unable to access the remote"

    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: Done())
    assert mod.git("status") == ""
    with pytest.raises(SystemExit, match="unable to access"):
        mod.git("fetch", "origin", "main", "-q", check=True)


def _members(tmp_path, members, skipped=(), host=PROD, cube_source=None):
    p = tmp_path / "members.json"
    body = {"members": members, "skipped": list(skipped)}
    if host is not None:
        body["cube_host"] = host
    if cube_source is not None:
        body["cube_source"] = cube_source
    p.write_text(json.dumps(body))
    return p


LIVE_MEMBER = [{"name": "v.pct_proficient", "cube": "v", "view": True}]


def test_a_members_file_from_production_is_read(mod, tmp_path):
    shipped, _ = mod.shipped_from_members(_members(tmp_path, LIVE_MEMBER))
    assert "pct_proficient" in shipped


LOCAL_MAIN = {"commit": "c" * 40, "tree": "t" * 40}


def test_members_from_local_main_with_current_tree_are_read(mod, tmp_path):
    p = _members(tmp_path, LIVE_MEMBER, host="localhost:4123", cube_source=LOCAL_MAIN)
    shipped, _ = mod.shipped_from_members(p, main_tree=lambda: "t" * 40)
    assert "pct_proficient" in shipped


def test_members_from_local_main_with_stale_tree_exit(mod, tmp_path):
    p = _members(tmp_path, LIVE_MEMBER, host="localhost:4123", cube_source=LOCAL_MAIN)
    with pytest.raises(SystemExit, match="src/cube changed"):
        mod.shipped_from_members(p, main_tree=lambda: "u" * 40)


def test_members_from_hand_started_local_cube_exit(mod, tmp_path):
    p = _members(tmp_path, LIVE_MEMBER, host="localhost:4000")
    with pytest.raises(SystemExit, match="not production.*--local-main"):
        mod.shipped_from_members(p, main_tree=lambda: "t" * 40)


def test_a_production_file_never_reads_main_tree(mod, tmp_path):
    def boom():
        raise AssertionError("git called")

    mod.shipped_from_members(_members(tmp_path, LIVE_MEMBER), main_tree=boom)


def test_main_tree_is_read_from_origin_main(mod, monkeypatch):
    seen = []
    listing = (
        "100644 blob " + "a" * 40 + "\tsrc/cube/cube.js\0"
        "100644 blob " + "b" * 40 + "\tsrc/cube/validation/v.yml\0"
    )
    monkeypatch.setattr(mod, "git", lambda *a, **k: seen.append((a, k)) or listing)
    served = mod.served_fingerprint("100644 blob " + "a" * 40 + "\tsrc/cube/cube.js\0")
    assert mod.main_cube_tree() == served and len(served) == 40
    assert seen == [
        (
            ("ls-tree", "-r", "-z", "--full-tree", "origin/main", "--", "src/cube/"),
            {"check": True},
        )
    ]


@pytest.mark.parametrize(
    "host, match",
    [
        ("localhost:4000", "localhost:4000"),
        (None, "no Cube host"),
    ],
)
def test_a_members_file_not_from_production_stops_before_any_write(
    mod, monkeypatch, tmp_path, host, match
):
    writes = _stub_main(mod, monkeypatch, row_done=True)
    p = _members(tmp_path, LIVE_MEMBER, host=host)
    with pytest.raises(SystemExit) as stopped:
        mod.main(["--only", D, "--members", str(p), "--apply"])
    message = str(stopped.value)
    assert str(p) in message and match in message
    assert "rerun `members` against production Cube, or with --local-main." in message
    assert message.endswith("Stopping before any change.")
    assert writes == []


def _row_writes(writes):
    return [w for w in writes if w.startswith("[measure] % Proficient")]


def test_a_prefixed_join_row_stays_live_on_the_members_file(mod, monkeypatch, tmp_path):
    # The view lists `locations_location_name`; the notes name the cube's own member.
    writes = _stub_main(
        mod, monkeypatch, row_done=True, notes="Where it lives: locations.location_name"
    )
    p = _members(
        tmp_path,
        [
            {"name": "v.locations_location_name", "cube": "v", "view": True},
            {"name": "locations.location_name", "cube": "locations", "view": False},
        ],
    )
    assert mod.main(["--only", D, "--members", str(p), "--apply"]) == 0
    assert not [w for w in _row_writes(writes) if "untick" in w]


def test_a_skipped_measure_stays_live_on_the_members_file(mod, monkeypatch, tmp_path):
    # Cube could not compile it, so members.json lists it under `skipped`.
    writes = _stub_main(mod, monkeypatch, row_done=True)
    p = _members(
        tmp_path,
        [{"name": "v.n_students", "cube": "v", "view": True}],
        [{"name": "v.pct_proficient", "reason": "cannot bind"}],
    )
    assert mod.main(["--only", D, "--members", str(p), "--apply"]) == 0
    assert not [w for w in _row_writes(writes) if "untick" in w]


def test_a_done_row_live_in_the_members_file_gets_no_untick(mod, monkeypatch, tmp_path):
    writes = _stub_main(mod, monkeypatch, row_done=True)
    p = _members(tmp_path, [{"name": "v.pct_proficient", "cube": "v", "view": True}])
    assert mod.main(["--only", D, "--members", str(p), "--apply"]) == 0
    assert not [w for w in _row_writes(writes) if "untick" in w]


def test_a_row_missing_from_production_is_unticked_as_not_in_production(
    mod, monkeypatch, tmp_path
):
    writes = _stub_main(mod, monkeypatch, row_done=True)
    p = _members(
        tmp_path,
        [
            {"name": "v.n_students", "cube": "v", "view": True},
            {"name": "c.pct_proficient", "cube": "c", "view": False},
        ],
    )
    assert mod.main(["--only", D, "--members", str(p)]) == 0
    (untick,) = [w for w in _row_writes(writes) if "untick" in w]
    assert "not in production: pct_proficient" in untick
    assert "on main" not in untick


def test_members_without_a_path_stops(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch)
    with pytest.raises(SystemExit, match="--members"):
        mod.main(["--only", D, "--members"])
    assert writes == []


def test_open_rows_under_a_work_issue_list_the_members_they_miss(
    mod, monkeypatch, capsys
):
    _stub_main(mod, monkeypatch, notes="Where it lives: pct_proficient, pct_tier")
    inner_git = mod.git

    def git(*args, check=False):
        if args[0] == "show" and not args[1].endswith("v.yml"):
            return CUBE_YML + "      - name: pct_tier\n"
        return inner_git(*args)

    monkeypatch.setattr(mod, "git", git)
    assert mod.main(["--only", D]) == 0
    out = capsys.readouterr().out
    section = out.split("Not live yet under a PR task")[1].split("\n\n")[0]
    assert "% Proficient" in section and "missing pct_tier" in section
    assert "pct_proficient" not in section.split("missing", 1)[1]


# ---------------------------------------------------------------- 5. validated
D2 = "1213823922716099"
VERDICTS = "src/cube/validation/verdicts"


COVERED = {"checked": "2026-12-11T00:00:00Z", "not_covered": []}
NO_SHEETS = object()


def _verdicts(key, dashboard, members, view="v", stale=False, sheets=COVERED):
    """A committed validator verdicts file, as `{path on origin/main: text}`.

    `sheets=NO_SHEETS` omits the key, as a file written before the sheet check has it.
    """
    body = {
        "key": key,
        "view": view,
        "asana_dashboard": dashboard,
        "moment": "2026-12-08T120000Z",
        "stale": stale,
        "members": {
            f"{view}.{m}": {
                "verdict": v,
                "role": "measure",
                "comparisons": ["c"],
                "why": "",
            }
            for m, v in members.items()
        },
    }
    if sheets is not NO_SHEETS:
        body["sheets"] = sheets
    return {f"{VERDICTS}/{key}.json": json.dumps(body)}


def _files(*verdicts):
    return [pair for v in verdicts for pair in v.items()]


def test_read_verdicts_unions_files_per_dashboard_by_member_and_view(mod):
    by_dash, unlinked, malformed, stale, named, uncovered = mod.read_verdicts(
        _files(
            _verdicts("a", D, {"pct_proficient": "pass", "pct_tier": "pass"}),
            _verdicts("b", D, {"pct_tier": "fail", "n_students": "pass"}),
            _verdicts("b2", D, {"pct_tier": "pass"}, view="w"),
            _verdicts("c", None, {"pct_tier": "pass"}),
            {f"{VERDICTS}/d.json": "not json"},
        )
    )

    assert by_dash == {
        D: {
            "pct_proficient": {"v": "pass"},
            "pct_tier": {"v": "fail", "w": "pass"},
            "n_students": {"v": "pass"},
        }
    }
    assert unlinked == ["c"]
    assert len(malformed) == 1 and f"{VERDICTS}/d.json" in malformed[0]
    assert stale == []
    assert named == [("a", D), ("b", D), ("b2", D)]
    assert uncovered == {}


def test_read_verdicts_reads_a_file_without_sheets_as_not_checked(mod):
    for sheets in (NO_SHEETS, None):
        _, _, malformed, _, _, uncovered = mod.read_verdicts(
            _files(_verdicts("a", D, {"m": "pass"}, sheets=sheets))
        )
        assert malformed == [] and uncovered == {D: ["a: not checked"]}


def test_read_verdicts_lists_a_file_with_sheets_not_covered(mod):
    sheets = {"checked": "2026-12-11T00:00:00Z", "not_covered": ["S1", "S2"]}
    _, _, _, _, _, uncovered = mod.read_verdicts(
        _files(
            _verdicts("a", D, {"m": "pass"}, sheets=sheets),
            _verdicts("b", D, {"m": "pass"}),
        )
    )
    assert uncovered == {D: ["a: 2 sheets not covered"]}


@pytest.mark.parametrize("sheets", ["yes", [], {"checked": "x"}, {"not_covered": "S1"}])
def test_read_verdicts_marks_a_malformed_sheets_value(mod, sheets):
    by_dash, _, malformed, _, _, uncovered = mod.read_verdicts(
        _files(_verdicts("a", D, {"m": "pass"}, sheets=sheets))
    )
    assert by_dash == {} and uncovered == {} and len(malformed) == 1


def test_want_validated_needs_the_dashboards_sheets_covered(mod):
    by_dash = {D: {"a": {"v": "pass"}}, D2: {"a": {"v": "pass"}}}
    assert mod.want_validated({"a"}, [D], by_dash, None) == (True, [])
    assert mod.want_validated({"a"}, [D], by_dash, {}) == (True, [])
    assert mod.want_validated({"a"}, [D], by_dash, {D: ["x: not checked"]}) == (
        False,
        [],
    )
    # another dashboard that is covered and has every member still validates the row
    assert mod.want_validated({"a"}, [D, D2], by_dash, {D: ["x: not checked"]}) == (
        True,
        [],
    )


def test_a_verdict_file_marked_stale_fails_every_member(mod):
    by_dash, _, _, stale, _, _ = mod.read_verdicts(
        _files(
            _verdicts("a", D, {"pct_proficient": "pass"}, stale=True),
            _verdicts("b", D, {"n_students": "pass"}),
        )
    )

    assert by_dash == {
        D: {"pct_proficient": {"v": "fail"}, "n_students": {"v": "pass"}}
    }
    assert stale == ["a"]


@pytest.mark.parametrize("stale", ["yes", None])
def test_a_verdict_file_whose_stale_flag_is_not_true_or_false_is_unreadable(mod, stale):
    ((name, text),) = _verdicts("a", D, {"pct_proficient": "pass"}).items()
    body = json.loads(text)
    body["stale"] = stale

    by_dash, _, malformed, _, _, _ = mod.read_verdicts([(name, json.dumps(body))])

    assert by_dash == {} and len(malformed) == 1


def test_want_validated_needs_one_dashboard_covering_every_member_and_no_fail(mod):
    by_dash = {
        D: {"a": {"v": "pass"}, "b": {"v": "pass"}},
        D2: {"a": {"v": "pass"}},
    }
    assert mod.want_validated({"a", "b"}, [D, D2], by_dash) == (True, [])
    # partial coverage: no one dashboard has a verdict for both
    assert mod.want_validated({"a", "b"}, [D2], by_dash) == (False, [])
    # a fail on any dashboard the row serves wins
    by_dash[D2]["b"] = {"v": "fail"}
    assert mod.want_validated({"a", "b"}, [D, D2], by_dash) == (False, [(D2, ["b"])])


def test_want_validated_reads_a_view_named_members_own_view(mod):
    by_dash = {D: {"school": {"view_a": "pass", "view_b": "fail"}}}
    # the row names the view whose comparison passed
    assert mod.want_validated({"view_a.school"}, [D], by_dash) == (True, [])
    # never another view's pass
    assert mod.want_validated({"view_b.school"}, [D], by_dash) == (
        False,
        [(D, ["view_b.school"])],
    )
    # a bare name, or one naming a cube, needs every view's verdict to pass
    assert mod.want_validated({"school"}, [D], by_dash) == (False, [(D, ["school"])])
    assert mod.want_validated({"locations.school"}, [D], by_dash)[0] is False
    by_dash[D]["school"]["view_b"] = "pass"
    assert mod.want_validated({"locations.school"}, [D], by_dash) == (True, [])
    # a verdict view with no verdict on the member does not cover it
    by_dash[D]["grade"] = {"view_a": "pass"}
    assert mod.want_validated({"view_b.grade"}, [D], by_dash) == (False, [])


def _validated_writes(writes):
    return [w for w in writes if "'validated'" in w]


def test_main_reads_the_verdicts_committed_on_origin_main(mod, monkeypatch):
    calls = []
    writes = _stub_main(
        mod,
        monkeypatch,
        verdicts=_verdicts("a", D, {"pct_proficient": "pass"}),
        git_calls=calls,
    )

    assert mod.main(["--only", D, "--apply"]) == 0

    assert _validated_writes(writes) == ["[measure] % Proficient: add 'validated'"]
    assert ("ls-tree", "-r", "--name-only", "origin/main", VERDICTS) in calls
    assert ("show", f"origin/main:{VERDICTS}/a.json") in calls


def test_a_json_file_outside_the_verdicts_folder_is_not_read(mod, monkeypatch):
    nested = {
        f"{VERDICTS}/old/a.json": text
        for text in _verdicts("a", D, {"pct_proficient": "pass"}).values()
    }
    writes = _stub_main(mod, monkeypatch, verdicts=nested, extra_tags=["validated"])

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == []


def test_a_validated_row_writes_nothing_while_it_still_matches(mod, monkeypatch):
    writes = _stub_main(
        mod,
        monkeypatch,
        extra_tags=["validated"],
        verdicts=_verdicts("a", D, {"pct_proficient": "pass"}),
    )

    assert mod.main(["--only", D, "--apply"]) == 0

    assert _validated_writes(writes) == []


def test_a_fail_on_another_used_by_dashboard_removes_the_tag(mod, monkeypatch, capsys):
    notes = f"Where it lives: pct_proficient\nUsed by: https://app.asana.com/0/0/{D2}/f"
    writes = _stub_main(
        mod,
        monkeypatch,
        notes=notes,
        extra_tags=["validated"],
        verdicts={
            **_verdicts("a", D, {"pct_proficient": "pass"}),
            **_verdicts("b", D2, {"pct_proficient": "fail"}),
        },
    )

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == ["[measure] % Proficient: remove 'validated'"]
    section = capsys.readouterr().out.split("Not validated: Cube differs")[1]
    assert f"% Proficient ({ROW}): {D2}: pct_proficient" in section.split("\n\n")[0]


def _with_pct_tier(mod, monkeypatch):
    inner_git = mod.git
    monkeypatch.setattr(
        mod,
        "git",
        lambda *a, check=False: (
            CUBE_YML + "      - name: pct_tier\n"
            if a[0] == "show" and a[1].endswith("c.yml")
            else inner_git(*a)
        ),
    )


def test_a_row_no_dashboard_covers_whole_loses_the_tag(mod, monkeypatch):
    writes = _stub_main(
        mod,
        monkeypatch,
        notes="Where it lives: pct_proficient, pct_tier",
        extra_tags=["validated"],
        verdicts=_verdicts("a", D, {"pct_proficient": "pass"}),
    )
    _with_pct_tier(mod, monkeypatch)

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == ["[measure] % Proficient: remove 'validated'"]


def test_with_no_verdict_files_the_step_is_skipped_and_tags_stay(
    mod, monkeypatch, capsys
):
    writes = _stub_main(mod, monkeypatch, extra_tags=["validated"])

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == []
    assert "no verdict file names a dashboard" in capsys.readouterr().out


def test_a_row_naming_no_member_is_left_alone(mod, monkeypatch):
    writes = _stub_main(
        mod,
        monkeypatch,
        notes="",
        extra_tags=["validated"],
        verdicts=_verdicts("a", D, {"pct_proficient": "fail"}),
    )

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == []


def test_a_validated_row_not_live_is_a_warning(mod, monkeypatch, capsys):
    _stub_main(
        mod,
        monkeypatch,
        notes="Where it lives: pct_tier",
        verdicts=_verdicts("a", D, {"pct_tier": "pass"}),
    )
    _with_pct_tier(mod, monkeypatch)

    assert mod.main(["--only", D]) == 0

    out = capsys.readouterr().out
    section = out.split("Validated but not done")[1].split("\n\n")[0]
    assert f"% Proficient ({ROW})" in section


def test_unlinked_unknown_and_malformed_verdict_files_are_reported(
    mod, monkeypatch, capsys
):
    other = "1213823922716777"
    _stub_main(
        mod,
        monkeypatch,
        verdicts={
            **_verdicts("a", D, {"pct_proficient": "pass"}),
            **_verdicts("loose", None, {"pct_proficient": "pass"}),
            **_verdicts("elsewhere", other, {"pct_proficient": "pass"}),
            f"{VERDICTS}/bad.json": "[]",
        },
    )

    assert mod.main(["--only", D]) == 0

    out = capsys.readouterr().out
    assert "loose" in out.split("Verdict files with no asana_dashboard")[1]
    unknown = out.split("Verdict files whose asana_dashboard is not a task tagged")[1]
    assert f"elsewhere: {other}" in unknown.split("\n\n")[0]
    assert "a:" not in unknown.split("\n\n")[0]
    assert f"{VERDICTS}/bad.json" in out.split("Unreadable verdict files")[1]


def test_the_verdicts_flag_is_gone(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch)
    with pytest.raises(SystemExit, match="origin/main"):
        mod.main(["--only", D, "--verdicts", "/tmp/cache"])
    assert writes == []


def test_a_stale_file_removes_the_tag_and_is_reported(mod, monkeypatch, capsys):
    writes = _stub_main(
        mod,
        monkeypatch,
        extra_tags=["validated"],
        verdicts=_verdicts("a", D, {"pct_proficient": "pass"}, stale=True),
    )

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == ["[measure] % Proficient: remove 'validated'"]
    section = capsys.readouterr().out.split("Stale verdict files")[1]
    assert "a" in section.split("\n\n")[0].splitlines()[1]


def test_with_no_verdict_file_naming_a_dashboard_the_step_is_skipped(
    mod, monkeypatch, capsys
):
    writes = _stub_main(
        mod,
        monkeypatch,
        extra_tags=["validated"],
        verdicts=_verdicts("a", None, {"pct_proficient": "fail"}),
    )

    assert mod.main(["--only", D]) == 0

    assert _validated_writes(writes) == []
    assert "no verdict file names a dashboard" in capsys.readouterr().out
