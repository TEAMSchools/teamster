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


def _cube_with(state):
    """CUBE_YML with a validation block on pct_proficient."""
    return CUBE_YML + (
        "        meta:\n          validation:\n"
        f"            state: {state}\n"
        "            dashboards:\n"
        f"              lit_dashboard: {state}\n"
    )


def _stub_main(
    mod,
    monkeypatch,
    *,
    views=True,
    row_done=False,
    notes="Where it lives: pct_proficient",
    extra_tags=(),
    verdict=None,
    kind="measure",
    git_calls=None,
):
    """Stub git and Asana for main(); `verdict` is the `meta.validation` state
    of `pct_proficient` in the cube YAML on origin/main (None: no block), and
    `git_calls` collects each git call's args."""
    writes = []
    cube_yml = CUBE_YML if verdict is None else _cube_with(verdict)

    def git(*args, check=False):
        if git_calls is not None:
            git_calls.append(args)
        if args[0] == "ls-tree":
            if args[-1].endswith("views"):
                return "src/cube/model/views/v.yml\n" if views else ""
            return "src/cube/model/cubes/c.yml\n"
        if args[0] == "show":
            return VIEW_YML if args[1].endswith("v.yml") else cube_yml
        return ""

    row = {
        "gid": ROW,
        "name": "% Proficient",
        "completed": row_done,
        "notes": notes,
        "tags": [
            {
                "name": kind,
                "gid": mod.MEASURE_TAG if kind == "measure" else "tag-dimension",
            }
        ]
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
        verdict="pass",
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
    # Verdicts still come from the Cube YAML on origin/main.
    assert ("fetch", "origin", "main", "-q") in calls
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


def _members(tmp_path, members, host=PROD):
    """A members file as cube-match's `members` command writes it."""
    p = tmp_path / "members.json"
    body = {"members": members}
    if host is not None:
        body["cube_host"] = host
    p.write_text(json.dumps(body))
    return p


LIVE_MEMBER = [
    {"name": "v.pct_proficient", "view": True, "kind": "measure", "type": "number"}
]


def test_a_members_file_from_production_is_read(mod, tmp_path):
    shipped, known = mod.shipped_from_members(_members(tmp_path, LIVE_MEMBER))
    assert "pct_proficient" in shipped and known == {"pct_proficient"}


def test_a_members_file_from_a_local_cube_exits(mod, tmp_path):
    p = _members(tmp_path, LIVE_MEMBER, host="localhost")
    with pytest.raises(SystemExit, match="localhost, not production"):
        mod.shipped_from_members(p)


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
    assert "rerun cube-match's `members` against production Cube." in message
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
VIEWS_YML = (
    "views:\n  - name: v\n    cubes:\n"
    "      - join_path: student_assessment_scores\n        includes:\n"
    "          - pct_proficient\n"
    "          - count_students\n"
    "  - name: w\n    cubes:\n"
    "      - join_path: student_assessment_scores\n        prefix: true\n"
    "        includes:\n          - count_students\n"
)
CUBES_YML = (
    "cubes:\n  - name: student_assessment_scores\n    measures:\n"
    "      - name: pct_proficient\n        meta:\n          validation:\n"
    "            state: pass\n"
    "      - name: count_students\n        meta:\n          validation:\n"
    "            state: fail\n"
)


def _validated_writes(writes):
    return [w for w in writes if "'validated'" in w]


def test_read_model_verdicts_maps_view_members_to_states(mod):
    got = mod.read_model_verdicts(
        [
            ("src/cube/model/views/v.yml", VIEWS_YML),
            ("src/cube/model/cubes/c.yml", CUBES_YML),
        ]
    )
    assert got["v.pct_proficient"] == "pass"
    assert got["pct_proficient"] == "pass"
    assert got["student_assessment_scores.pct_proficient"] == "pass"
    assert got["w.student_assessment_scores_count_students"] == "fail"
    assert got["count_students"] == "fail"


def test_want_validated_needs_every_measure_to_pass(mod):
    verdicts = {"v.a": "pass", "a": "pass", "v.b": "blocked", "b": "blocked"}
    assert mod.want_validated({"v.a"}, verdicts) == (True, [])
    assert mod.want_validated({"a", "v.b"}, verdicts) == (False, ["v.b"])
    assert mod.want_validated({"c"}, verdicts) == (False, ["c"])


def test_a_row_is_validated_only_when_every_measure_passes(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch, verdict="pass")
    assert mod.main(["--only", D, "--apply"]) == 0
    assert _validated_writes(writes) == ["[measure] % Proficient: add 'validated'"]


def test_a_failing_measure_removes_the_tag(mod, monkeypatch, capsys):
    writes = _stub_main(mod, monkeypatch, verdict="fail", extra_tags=["validated"])
    assert mod.main(["--only", D, "--apply"]) == 0
    assert _validated_writes(writes) == ["[measure] % Proficient: remove 'validated'"]
    assert "pct_proficient" in capsys.readouterr().out


def test_a_dimension_row_loses_the_validated_tag(mod, monkeypatch):
    writes = _stub_main(
        mod, monkeypatch, verdict="pass", kind="dimension", extra_tags=["validated"]
    )
    assert mod.main(["--only", D, "--apply"]) == 0
    assert any("remove 'validated'" in w for w in _validated_writes(writes))


def test_with_no_verdicts_the_step_is_skipped_and_tags_stay(mod, monkeypatch):
    writes = _stub_main(mod, monkeypatch, extra_tags=["validated"])
    assert mod.main(["--only", D, "--apply"]) == 0
    assert _validated_writes(writes) == []


def test_a_view_named_member_never_takes_a_bare_names_verdict(mod):
    assert mod.want_validated({"v.count"}, {"count": "pass"}) == (False, ["v.count"])


def test_a_bare_name_on_a_cube_with_no_verdict_is_not_validated(mod):
    cubes = CUBES_YML + (
        "  - name: other_cube\n    measures:\n      - name: pct_proficient\n"
    )
    got = mod.read_model_verdicts([("src/cube/model/cubes/c.yml", cubes)])
    assert got["student_assessment_scores.pct_proficient"] == "pass"
    assert got.get("pct_proficient") != "pass"


def test_read_model_verdicts_expands_star_and_aliases(mod):
    views = (
        "views:\n  - name: wide\n    cubes:\n"
        '      - join_path: student_assessment_scores\n        includes: "*"\n'
        "  - name: aliased\n    cubes:\n"
        "      - join_path: student_assessment_scores\n        includes:\n"
        "          - name: pct_proficient\n            alias: pct\n"
    )
    got = mod.read_model_verdicts([("v.yml", views), ("c.yml", CUBES_YML)])
    assert got["wide.pct_proficient"] == "pass"
    assert got["aliased.pct"] == "pass"
