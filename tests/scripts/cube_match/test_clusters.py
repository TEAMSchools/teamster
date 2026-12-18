# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import clusters, dashfile
from cube_match.compare import Cell
from cube_match.rules import StudentDiff

SHEET = dashfile.Sheet(name="Bars", keys=["region", "school"])


def _c(region, school, d, c, status):
    return Cell((region, school), d, c, status)


def test_every_cell_off_points_at_mapping():
    cells = [
        _c("Camden", "A", 1.0, 2.0, "differ"),
        _c("Newark", "B", 3.0, 4.0, "differ"),
    ]
    found = clusters.group(SHEET, cells)
    assert [c.label for c in found] == ["every cell off"]


def test_case_only_key_mismatch_is_its_own_cluster():
    cells = [
        _c("Camden", "A", 1.0, 1.0, "match"),
        _c("camden", "B", None, 5.0, "cube_only"),
        _c("Camden", "B", 5.0, None, "dashboard_only"),
    ]
    found = clusters.group(SHEET, cells)
    assert found[0].label == "keys differ only by case"
    assert len(found[0].cells) == 2


def test_zero_vs_blank_cluster():
    cells = [
        _c("Camden", "A", 1.0, 1.0, "match"),
        _c("Camden", "B", None, 0.0, "zero_vs_blank"),
    ]
    assert clusters.group(SHEET, cells)[0].label == "0 vs blank"


def test_one_school_cluster():
    cells = [
        _c("Camden", "A", 1.0, 1.0, "match"),
        _c("Camden", "KURA", 5.0, 6.0, "differ"),
        _c("Newark", "KURA", 7.0, 9.0, "differ"),
    ]
    found = clusters.group(SHEET, cells)
    assert [c.label for c in found] == ["one school: KURA"]


def test_constant_gap_cluster():
    cells = [
        _c("Camden", "A", 1.0, 1.0, "match"),
        _c("Camden", "B", 5.0, 7.0, "differ"),
        _c("Newark", "C", 3.0, 5.0, "differ"),
    ]
    assert clusters.group(SHEET, cells)[0].label == "constant gap of 2.0"


def test_drill_samples_at_most_20_students():
    cluster = clusters.Cluster(
        "one school: KURA", "Bars", [_c("Camden", "KURA", 5, 6, "differ")]
    )
    diffs = [
        StudentDiff(("Camden", "KURA"), f"s{i}", "dashboard_only") for i in range(30)
    ]
    diffs.append(StudentDiff(("Camden", "KURA"), "x", "cube_only"))
    diffs.append(StudentDiff(("Newark", "A"), "y", "cube_only"))
    out = clusters.drill(cluster, diffs, seed=1)
    assert out["dashboard_only"] == 30
    assert out["cube_only"] == 1
    assert len(out["sample"]) == 20


def test_matching_sample_size():
    cells = [_c("R", str(i), 1.0, 1.0, "match") for i in range(100)]
    assert len(clusters.matching_sample(cells, seed=1)) == 30
