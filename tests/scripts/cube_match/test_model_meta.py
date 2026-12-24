import shutil
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import model_meta

REPO = Path(__file__).resolve().parents[3]
FIXTURE = Path(__file__).parent / "fixtures" / "model_meta"
CUBE_DIR = REPO / "src" / "cube"
BLOCK = {
    "state": "pass",
    "checked_on": "2026-12-22",
    "dashboards": {"lit_dashboard": "pass"},
    "sql_fingerprints": {"demo_view": "0123456789abcdef"},
    "mart_fingerprint": "deadbeef",
}


@pytest.fixture
def model(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "m")
    return tmp_path / "m" / "model", tmp_path / "m" / "marts"


def test_locate_resolves_a_prefixed_join_member(model):
    loc = model_meta.locate("demo_view.demo_bounded_count_rows", *model)
    assert (loc.cube, loc.measure) == ("demo_bounded", "count_rows")
    assert loc.has_override is False


def test_locate_finds_the_mart_behind_a_bounded_sql_cube(model):
    loc = model_meta.locate("demo_view.demo_bounded_count_rows", *model)
    assert loc.mart_file is not None and loc.mart_file.name == "dim_demo.sql"


def test_locate_finds_the_mart_behind_sql_table(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    assert loc.mart_file is not None and loc.mart_file.name == "fct_demo_scores.sql"


def test_locate_rejects_an_unknown_member(model):
    with pytest.raises(ValueError, match="demo_view.nope"):
        model_meta.locate("demo_view.nope", *model)


def test_write_then_read_round_trips_the_block(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    model_meta.write_validation(loc, BLOCK)
    assert model_meta.read_validation(loc) == BLOCK


def test_write_touches_nothing_outside_the_block(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    before = loc.cube_file.read_text().splitlines()
    model_meta.write_validation(loc, BLOCK)
    after = loc.cube_file.read_text().splitlines()
    removed = [line for line in before if line not in after]
    added = [line for line in after if line not in before]
    assert removed == []
    assert all(line.startswith("          ") or "validation:" in line for line in added)


def _real_measures():
    import yaml

    out = []
    for path in sorted(
        (REPO / "src/cube/model/cubes/student_assessments").glob("*.yml")
    ):
        for cube in yaml.safe_load(path.read_text())["cubes"]:
            names = [m["name"] for m in cube.get("measures") or []]
            out += [(path, cube["name"], n) for n in names[:1] + names[-1:]]
    return out


@pytest.mark.parametrize(
    "path,cube,measure", _real_measures(), ids=lambda x: getattr(x, "name", x)
)
def test_write_and_remove_leave_real_model_files_unchanged(
    path, cube, measure, tmp_path
):
    # A real file may already hold verdicts; compare against it with this
    # measure's block removed.
    copy = tmp_path / path.name
    copy.write_bytes(path.read_bytes())
    loc = model_meta.Located("v.m", cube, measure, copy, copy, False, None)
    model_meta.write_validation(loc, None)
    baseline = copy.read_bytes()
    model_meta.write_validation(loc, BLOCK)
    assert model_meta.read_validation(loc) == BLOCK
    written = copy.read_text()
    assert [
        line
        for line in baseline.decode().splitlines()
        if line not in written.splitlines()
    ] == []
    model_meta.write_validation(loc, None)
    assert copy.read_bytes() == baseline


def test_write_copies_the_block_into_a_view_override(model):
    loc = model_meta.locate("demo_view.pct_proficient", *model)
    assert loc.has_override is True
    model_meta.write_validation(loc, BLOCK)
    assert "validation:" in loc.view_file.read_text()
    assert model_meta.override_validation(loc) == BLOCK


def test_write_none_removes_the_block(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    original = loc.cube_file.read_text()
    model_meta.write_validation(loc, BLOCK)
    model_meta.write_validation(loc, None)
    assert model_meta.read_validation(loc) is None
    assert loc.cube_file.read_text() == original


def test_stale_names_a_changed_mart(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    model_meta.write_validation(loc, BLOCK)
    found = model_meta.stale(
        *model,
        CUBE_DIR,
        sql_fps=lambda members: dict.fromkeys(members, "0123456789abcdef"),
    )
    assert [(f.view_member, why) for f, why in found] == [
        ("demo_view.count_students", "mart")
    ]


def test_stale_names_changed_sql(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    block = dict(BLOCK, mart_fingerprint=model_meta.mart_fingerprint(loc.mart_file))
    model_meta.write_validation(loc, block)
    found = model_meta.stale(
        *model, CUBE_DIR, sql_fps=lambda members: dict.fromkeys(members, "ffff")
    )
    assert [why for _, why in found] == ["sql"]


def test_an_in_progress_measure_is_never_stale(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    model_meta.write_validation(loc, dict(BLOCK, state="in_progress"))
    assert model_meta.stale(*model, CUBE_DIR, sql_fps=lambda m: {}) == []


@pytest.mark.skipif(
    not (CUBE_DIR / "node_modules" / "@cubejs-backend").is_dir(),
    reason="Cube packages missing: run `npm ci --prefix src/cube`",
)
def test_sql_fingerprints_compile_offline():
    members = [
        "student_assessment_expectations_view.count_aimline_students",
        "student_assessment_expectations_view.pct_aimline_meeting",
    ]
    first = model_meta.sql_fingerprints(members, CUBE_DIR)
    assert sorted(first) == sorted(members)
    assert len(set(first.values())) == 2
    assert all(len(v) == 16 for v in first.values())
    assert model_meta.sql_fingerprints(members, CUBE_DIR) == first


@pytest.fixture
def repo(tmp_path):
    """A git repo holding the fixture model, with origin/main at its first commit."""
    import subprocess

    root = tmp_path / "r"
    shutil.copytree(FIXTURE, root)

    def git(*args):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

    git("init", "-q")
    git("add", ".")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return root


def test_a_written_verdict_does_not_make_the_model_differ(repo):
    model, marts = repo / "model", repo / "marts"
    model_meta.write_validation(
        model_meta.locate("demo_view.pct_proficient", model, marts), BLOCK
    )
    assert model_meta.differs_from_main([model], repo) == []


def test_a_sql_change_still_makes_the_model_differ(repo):
    cube = repo / "model" / "cubes" / "demo" / "demo_scores.yml"
    cube.write_text(cube.read_text().replace("sql: student_key", "sql: other_key"))
    assert model_meta.differs_from_main([repo / "model"], repo) == [repo / "model"]


def test_an_untracked_model_file_makes_the_model_differ(repo):
    (repo / "model" / "cubes" / "demo" / "new.yml").write_text("cubes: []\n")
    assert model_meta.differs_from_main([repo / "model"], repo) == [repo / "model"]


def test_a_missing_origin_main_counts_as_differing(repo):
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "-d", "refs/remotes/origin/main"],
        check=True,
    )
    assert model_meta.differs_from_main([repo / "model"], repo) == [repo / "model"]


def test_fetch_main_reports_a_failed_fetch(repo):
    assert model_meta.fetch_main(repo) is False


FOUR = """cubes:
  - name: wide
    sql_table: kipptaf_marts.fct_demo_scores
    measures:
      - name: total
        type: count
        meta:
            contains_pii: false
            ai_context: >-
                A total.
"""


def test_write_respects_4_space_meta_nesting(tmp_path):
    path = tmp_path / "wide.yml"
    path.write_text(FOUR)
    loc = model_meta.Located("v.total", "wide", "total", path, path, False, None)
    model_meta.write_validation(loc, BLOCK)
    assert model_meta.read_validation(loc) == BLOCK
    model_meta.write_validation(loc, dict(BLOCK, state="fail"))
    assert model_meta.read_validation(loc)["state"] == "fail"
    model_meta.write_validation(loc, None)
    assert path.read_text() == FOUR


def test_locate_expands_includes_star(model):
    loc = model_meta.locate("demo_wide.count_students", *model)
    assert (loc.cube, loc.measure) == ("demo_scores", "count_students")
    with pytest.raises(ValueError):
        model_meta.locate("demo_wide.score_key", *model)


def test_locate_follows_an_alias(model):
    loc = model_meta.locate("demo_alias.n_students", *model)
    assert (loc.cube, loc.measure) == ("demo_scores", "count_students")


def test_write_reaches_every_view_override(model):
    loc = model_meta.locate("demo_view.pct_proficient", *model)
    model_meta.write_validation(loc, BLOCK)
    other = model_meta.locate("demo_alias.pct_proficient", *model)
    assert model_meta.override_validation(other) == BLOCK


def test_stale_names_a_verdict_whose_view_dropped_the_measure(model):
    loc = model_meta.locate("demo_view.count_students", *model)
    mart = model_meta.mart_fingerprint(loc.mart_file)
    model_meta.write_validation(
        loc, dict(BLOCK, sql_fingerprints={"gone_view": "a1"}, mart_fingerprint=mart)
    )
    found = model_meta.stale(*model, CUBE_DIR, sql_fps=lambda m: {})
    assert [(f.measure, why) for f, why in found] == [("count_students", "view")]


def test_stale_reaches_overrides_when_every_checked_view_is_gone(model):
    loc = model_meta.locate("demo_view.pct_proficient", *model)
    model_meta.write_validation(loc, dict(BLOCK, sql_fingerprints={"gone_view": "a1"}))
    ((found, why),) = model_meta.stale(*model, CUBE_DIR, sql_fps=lambda m: {})
    assert why == "view"
    assert len(found.overrides) == 2


def test_a_verdict_in_a_file_with_a_space_is_set_aside(repo):
    import subprocess

    shutil.copy(
        repo / "model" / "cubes" / "demo" / "demo_scores.yml",
        repo / "model" / "cubes" / "demo" / "odd name.yml",
    )
    (repo / "model" / "cubes" / "demo" / "demo_scores.yml").unlink()
    for args in (
        ("add", "-A"),
        ("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "odd"),
        ("update-ref", "refs/remotes/origin/main", "HEAD"),
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    loc = model_meta.locate("demo_view.count_students", repo / "model", repo / "marts")
    model_meta.write_validation(loc, BLOCK)
    assert model_meta.differs_from_main([repo / "model"], repo) == []


@pytest.mark.skipif(
    not (CUBE_DIR / "node_modules" / "@cubejs-backend").is_dir(),
    reason="Cube packages missing: run `npm ci --prefix src/cube`",
)
def test_sql_fingerprints_compile_a_dashboards_worth_in_one_call():
    # A dashboard shows 15 or more measures; 1 batch compiles them all.
    index = model_meta._view_index(REPO / "src/cube/model")
    members = sorted(
        vm
        for vm, (cube, member, _, _) in index.items()
        if vm.startswith("student_assessment_expectations_view.")
        and member.startswith(("count_", "pct_"))
    )[:16]
    assert len(members) == 16
    got = model_meta.sql_fingerprints(members, CUBE_DIR)
    assert sorted(got) == members
