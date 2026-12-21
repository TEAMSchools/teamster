import json

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_builder
from cube_builder import cli
from test_inventory import _CATALOG
from test_members import MetaCube, _cube
from test_workbook_fields import _workbook


def test_members_command_writes_json_and_prints_groups(monkeypatch, tmp_path, capsys):
    cube = MetaCube(
        [_cube("a", ["m", "bad"]), _cube("b", ["n"])],
        {
            "a.m": ("fct_a", "sum(`t`.x)"),
            "a.bad": ("fct_a", None),
            "b.n": ("fct_a", "sum(`t`.x)"),
        },
    )
    cube.host = "cube.test"
    monkeypatch.setattr(cli, "make_cube", lambda args: cube)
    out = tmp_path / "members.json"

    assert cli.main(["members", "--out", str(out)]) == 0

    written = json.loads(out.read_text())
    assert sorted(m["name"] for m in written["members"]) == ["a.m", "b.n"]
    assert written["skipped"] == [{"name": "a.bad", "reason": "cannot compile a.bad"}]
    assert written["cube_host"] == "cube.test"
    captured = capsys.readouterr()
    assert "same SQL: a.m, b.n" in captured.out
    assert "skipped a.bad: cannot compile a.bad" in captured.err


def test_inventory_workbook_command_prints_json(tmp_path, capsys):
    path = tmp_path / "w.twb"
    path.write_text(_workbook(), encoding="utf-8")

    assert cli.main(["inventory-workbook", str(path)]) == 0

    printed = json.loads(capsys.readouterr().out)
    assert {u["caption"] for u in printed} >= {"Tardy Rate", "school", "region"}
    assert all(isinstance(u["sheets"], list) for u in printed)


def test_inventory_workbook_command_refuses_a_missing_or_broken_file(tmp_path, capsys):
    assert cli.main(["inventory-workbook", str(tmp_path / "none.twb")]) == 2
    broken = tmp_path / "b.twb"
    broken.write_text("<workbook", encoding="utf-8")

    assert cli.main(["inventory-workbook", str(broken)]) == 2
    assert "not a workbook" in capsys.readouterr().err


def _inventory_inputs(tmp_path):
    catalog = tmp_path / "plan.md"
    catalog.write_text(_CATALOG, encoding="utf-8")
    review = tmp_path / "review.json"
    review.write_text(
        json.dumps(
            [
                {
                    "caption": "Walkthrough Rate",
                    "name": "SUM(w)",
                    "role": "measure",
                    "formula": "",
                    "sheets": ["S"],
                    "presentation": False,
                }
            ]
        ),
        encoding="utf-8",
    )
    asana = tmp_path / "asana.json"
    asana.write_text("[]", encoding="utf-8")
    return [
        "inventory",
        str(catalog),
        "ddi_suite",
        "--review",
        str(review),
        "--asana",
        str(asana),
    ]


def test_inventory_command_prints_a_table_then_json(tmp_path, capsys):
    members = tmp_path / "members.json"
    members.write_text(json.dumps({"members": [], "skipped": []}), encoding="utf-8")

    assert cli.main([*_inventory_inputs(tmp_path), "--members", str(members)]) == 0

    out = capsys.readouterr().out
    assert "| field | kind | member | sources | disagreement |" in out
    assert "| Walkthrough Rate | measure |  | catalog, review |" in out
    printed = json.loads(out[out.index("[\n") :])
    assert {r["field"] for r in printed} >= {"Walkthrough Rate", "Unused Count"}
    assert printed[0]["sources"] == ["catalog", "review"]


def test_inventory_without_a_members_file_says_to_run_members(tmp_path, capsys):
    argv = [*_inventory_inputs(tmp_path), "--members", str(tmp_path / "missing.json")]

    assert cli.main(argv) == 2
    assert "run `python -m scripts.cube_builder members`" in capsys.readouterr().err


def test_inventory_with_an_unreadable_members_file_says_to_run_members(
    tmp_path, capsys
):
    members = tmp_path / "members.json"
    members.write_text("{not json", encoding="utf-8")

    assert cli.main([*_inventory_inputs(tmp_path), "--members", str(members)]) == 2
    assert "run `python -m scripts.cube_builder members`" in capsys.readouterr().err


def test_members_creates_the_out_folder_and_expands_home(monkeypatch, tmp_path):
    cube = MetaCube([_cube("a", ["m"])], {"a.m": ("fct_a", "sum(`t`.x)")})
    cube.host = "cube.test"
    monkeypatch.setattr(cli, "make_cube", lambda args: cube)
    monkeypatch.setenv("HOME", str(tmp_path))

    assert cli.main(["members", "--out", "~/.cache/cube-builder/members.json"]) == 0

    assert (tmp_path / ".cache" / "cube-builder" / "members.json").is_file()


def test_members_names_a_cube_error_in_one_line(monkeypatch, capsys):
    class Down:
        def meta(self):
            from cube_match.cube import CubeError

            raise CubeError("Cube GET /meta: unauthorized")

    monkeypatch.setattr(cli, "make_cube", lambda args: Down())

    assert cli.main(["members", "--out", "/tmp/never.json"]) == 2
    assert "unauthorized" in capsys.readouterr().err


def test_inventory_refuses_a_catalog_with_no_section_for_the_slug(tmp_path, capsys):
    members = tmp_path / "members.json"
    members.write_text(json.dumps({"members": [], "skipped": []}), encoding="utf-8")
    argv = _inventory_inputs(tmp_path)
    argv[2] = "lit_dashboard"

    assert cli.main([*argv, "--members", str(members)]) == 2
    assert "no section for lit_dashboard" in capsys.readouterr().err


def test_inventory_workbook_refuses_a_file_that_is_not_text(tmp_path, capsys):
    path = tmp_path / "w.twbx"
    path.write_bytes(b"PK\x03\x04\xff\xfe\x00binary")

    assert cli.main(["inventory-workbook", str(path)]) == 2
    assert ".twbx must be unzipped" in capsys.readouterr().err


def test_members_names_a_bad_cube_url_in_one_line(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("CUBE_API_SECRET", "not-a-secret")
    monkeypatch.setenv("CUBE_MATCH_EMAIL", "analyst@example.org")

    code = cli.main(
        [
            "members",
            "--out",
            str(tmp_path / "m.json"),
            "--cube-url",
            "localhost:4000/cubejs-api/v1",
        ]
    )

    assert code == 2
    assert capsys.readouterr().err.strip()
