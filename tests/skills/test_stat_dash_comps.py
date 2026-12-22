from __future__ import annotations

import importlib.util
import sys
import zipfile
from pathlib import Path
from types import ModuleType
from xml.sax.saxutils import escape

import pytest

SKILL_SCRIPTS = Path(__file__).resolve().parents[2] / ".claude/skills/stat-dash/scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SKILL_SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# --- Florida ---------------------------------------------------------------

FL_STATE_HEADER = [
    "Index",
    "School Year",
    "State",
    "Subject Area",
    "Individual Assessment",
    "Indicator - 1",
    "# of Students",
    "# of Students (Level 3 and Above)",
]
FL_CITY_HEADER = (
    FL_STATE_HEADER[:3] + ["District Name", "District Number"] + (FL_STATE_HEADER[3:])
)
FL_SCHOOL_HEADER = (
    FL_CITY_HEADER[:5] + ["School Name", "School Number"] + (FL_CITY_HEADER[5:])
)
ELA3 = "03-Third - English Language Arts - FAST"


def _fl_file(folder: Path, level: str, indicator: str, rows: list[list[str]]):
    header = {
        "state": FL_STATE_HEADER,
        "city": FL_CITY_HEADER,
        "schools": FL_SCHOOL_HEADER,
    }[level]
    lines = ["\t".join(header)] + ["\t".join(r) for r in rows]
    path = folder / f"2026-09-30 {level} {indicator}.csv"
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))


def _state(test, indicator_value, n, prof):
    return ["1", "2025-26", "Florida", "x", test, indicator_value, n, prof]


def _city(test, indicator_value, n, prof, district="13"):
    return ["1", "2025-26", "Florida", "13-Miami-Dade", district, "x", test,
            indicator_value, n, prof]  # fmt: skip


def _school(number, test, indicator_value, n, prof):
    return ["1", "2025-26", "Florida", "13-Miami-Dade", "13", f"S-{number}",
            number, "x", test, indicator_value, n, prof]  # fmt: skip


def _by_key(rows):
    return {
        (
            r["comparison_entity"],
            r["aligned_test_code"],
            r["comparison_demographic_subgroup"],
        ): r
        for r in rows
    }


def test_fl_maps_subgroups_and_tests(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(
        tmp_path,
        "state",
        "race",
        [
            _state(ELA3, "Black", "1,000", "400"),
            _state(ELA3, "Two or More Races", "100", "50"),
            _state(ELA3, "Pacific Islander", "10", "5"),
            _state(ELA3, "Not Reported", "10", "5"),
            _state("Civics - EOC", "Black", "200", "100"),
            _state("09-Ninth - English Language Arts - FAST", "Black", "9", "9"),
            _state("Algebra 1 - EOC", "Black", "9", "9"),
            _state("06-Sixth - Science", "Black", "9", "9"),
        ],
    )
    _fl_file(tmp_path, "state", "ml", [_state(ELA3, "Current ELL", "50", "10")])
    result = fl.build(tmp_path, 2025, "2025-26")
    rows = _by_key(result.rows)
    assert set(rows) == {
        ("State", "ELA03", "African American"),
        ("State", "ELA03", "Other"),
        ("State", "SOC08", "African American"),
        ("State", "ELA03", "ML"),
    }
    aa = rows[("State", "ELA03", "African American")]
    assert aa["percent_proficient"] == 0.4 and aa["total_students"] == 1000
    assert aa["comparison_demographic_group"] == "Aggregate Ethnicity"
    assert aa["school_level"] == "ES" and aa["assessment_name"] == "FAST"
    soc = rows[("State", "SOC08", "African American")]
    assert (soc["assessment_name"], soc["discipline"], soc["school_level"]) == (
        "EOC",
        "Social Studies",
        "MS",
    )
    # what was dropped is listed for the summary, so a renamed label shows up
    assert result.dropped_values == {
        ("race", "Pacific Islander"),
        ("race", "Not Reported"),
    }
    assert result.skipped_assessments == {
        "09-Ninth - English Language Arts - FAST",
        "Algebra 1 - EOC",
        "06-Sixth - Science",
    }


def test_fl_neighborhood_schools_sum_and_drop_suppressed(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(
        tmp_path,
        "schools",
        "all",
        [
            _school("0101", ELA3, "", "60", "30"),
            _school("0521", ELA3, "", "40", "10"),
            _school("0521", "03-Third - Mathematics - FAST", "", "*", "*"),
            _school("9999", ELA3, "", "500", "500"),  # not a neighborhood school
        ],
    )
    result = fl.build(tmp_path, 2025, "2025-26")
    rows = _by_key(result.rows)
    ns = rows[("Neighborhood Schools", "ELA03", "All Students")]
    assert ns["total_students"] == 100 and ns["percent_proficient"] == 0.4
    assert ("Neighborhood Schools", "MAT03", "All Students") not in rows
    assert result.schools_found == {"0101", "0521"}


def test_fl_level_check_flags_state_not_above_city(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(tmp_path, "state", "all", [_state(ELA3, "", "100", "50")])
    _fl_file(tmp_path, "city", "all", [_city(ELA3, "", "100", "50")])
    problems = fl.build(tmp_path, 2025, "2025-26").problems
    assert any("level check failed for 'all'" in p for p in problems)


def test_fl_level_check_passes_and_flags_wrong_district(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(tmp_path, "state", "all", [_state(ELA3, "", "1000", "500")])
    _fl_file(
        tmp_path,
        "city",
        "all",
        [_city(ELA3, "", "100", "50"), _city(ELA3, "", "100", "50", "06")],
    )
    problems = fl.build(tmp_path, 2025, "2025-26").problems
    assert [p for p in problems if not p.startswith("missing file")] == [
        "2026-09-30 city all.csv: unexpected district 06"
    ]


def test_fl_missing_and_empty_files_are_problems(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(tmp_path, "state", "all", [_state(ELA3, "", "10", "5")])
    (tmp_path / "2026-09-30 city all.csv").write_bytes(b"")
    problems = fl.build(tmp_path, 2025, "2025-26").problems
    assert "2026-09-30 city all.csv: empty file; download it again" in problems
    missing = [p for p in problems if p.startswith("missing file")]
    assert len(missing) == 16  # 18 files expected, 2 present
    assert "missing file for schools swd" in missing


def test_fl_state_file_at_district_level_is_not_loaded(tmp_path):
    fl = _load("build_fl_comps")
    lines = ["\t".join(FL_CITY_HEADER), "\t".join(_city(ELA3, "", "100", "50"))]
    path = tmp_path / "2026-09-30 state all.csv"
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))
    result = fl.build(tmp_path, 2025, "2025-26")
    assert result.rows == []
    assert any("has a District Number column" in p for p in result.problems)


def test_fl_zero_testers_is_skipped(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(tmp_path, "state", "all", [_state(ELA3, "", "0", "0")])
    assert fl.build(tmp_path, 2025, "2025-26").rows == []


def test_fl_writes_headerless_tsv_and_ignores_unnamed_files(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(tmp_path, "state", "all", [_state(ELA3, "", "10", "5")])
    (tmp_path / "Build A Table.csv").write_text("whatever")
    result = fl.build(tmp_path, 2025, "2025-26")
    assert result.ignored_files == ["Build A Table.csv"]
    out = tmp_path / "out.tsv"
    fl.write_tsv(result.rows, out)
    lines = out.read_text().splitlines()
    assert lines == [
        "2025\tFAST\tSpring\tES\t3-8\tELA\tELA03\tMiami\tState\tTotal"
        "\tAll Students\t0.5\t10\tFALSE"
    ]


# --- New Jersey ------------------------------------------------------------

NJ_HEADER = [
    "County Code",
    "County Name",
    "District Code",
    "District Name",
    "School Code",
    "School Name",
    "Subgroup",
    "Subgroup Type",
    "Registered To \nTest",
    "Valid Scores",
    "L1 Percent",
    "L2 Percent",
    "L3 Percent",
    "L4 Percent",
    "L5 Percent",
]


def _write_xlsx(path: Path, rows: list[list[str]]) -> None:
    """Minimal one-sheet workbook with inline strings."""

    def col(i: int) -> str:
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    body = []
    for ri, row in enumerate(rows, start=1):
        cells = "".join(
            f'<c r="{col(ci)}{ri}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
            for ci, v in enumerate(row)
            if v != ""
        )
        body.append(f'<row r="{ri}">{cells}</row>')
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(body)}</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def _nj(level, cat, value, n, l4, l5="0", l3="0", district=""):
    if level == "State":
        ids = ["State", "", "", "", "", ""]
    else:
        ids = ["07", "x", district, "x", "", "District Total"]
    return ids + [cat, value, "0", n, "0", "0", l3, l4, l5]


def _nj_file(folder: Path, code: str, rows: list[list[str]], preamble: int = 2):
    _write_xlsx(
        folder / f"{code}.xlsx",
        [["note"]] * preamble + [NJ_HEADER] + rows + [["* Data is suppressed"]],
    )


def _nj_rows(nj, folder, code, academic_year=2024):
    """(rows, problems, notes, suppressed) for one test file."""
    test = next(t for t in nj.TESTS if t.file_code == code)
    return nj.rows_for_test(
        test, nj.read_results(nj.find_file(folder, test)), academic_year
    )


def _all_cities(rows_per_district):
    """The same City rows for each host district."""
    return [
        _nj("City", *row, district=d)
        for d in ("3570", "0680", "4010")
        for row in rows_per_district
    ]


def test_nj_reads_xlsx_and_maps_subgroups(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ELA03",
        [
            _nj("State", "Total", "All Students", "1000", "40.5", "10.2"),
            _nj(
                "State", "Race/Ethnicity", "Black or African American", "300", "20", "5"
            ),
            _nj("State", "Subgroup", "Current - Ml", "80", "10", "0"),
            _nj("State", "Subgroup", "Multilingual Learners", "120", "15", "0"),
            _nj("State", "Subgroup", "Non-Econ. Disadvantaged", "500", "50", "10"),
            _nj("State", "Gender", "Non-Binary/Undesignated", "5", "20", "0"),
            _nj("City", "Total", "All Students", "90", "20", "5", district="3570"),
            _nj("City", "Total", "All Students", "90", "99", "0", district="9999"),
        ],
        preamble=3,  # header on row 4, as in NJGPA files
    )
    rows, *_ = _nj_rows(nj, tmp_path, "ELA03")
    newark = {
        (r["comparison_entity"], r["comparison_demographic_subgroup"]): r
        for r in rows
        if r["region"] == "Newark"
    }
    assert set(newark) == {
        ("State", "All Students"),
        ("State", "African American"),
        ("State", "ML"),
        ("State", "Non Economically Disadvantaged"),
        ("City", "All Students"),
    }
    assert newark[("State", "All Students")]["percent_proficient"] == 0.507
    assert newark[("State", "All Students")]["total_students"] == 1000
    # ML is NJDOE's all-learner group, not the current-only row
    assert newark[("State", "ML")]["total_students"] == 120
    assert newark[("City", "All Students")]["percent_proficient"] == 0.25
    # State rows repeat once per NJ region
    assert sum(r["comparison_entity"] == "State" for r in rows) == 12


def test_nj_science_uses_levels_three_and_four(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "SC05",
        [_nj("State", "Total", "All Students", "100", l3="20", l4="7.9", l5="")],
    )
    rows, *_ = _nj_rows(nj, tmp_path, "SC05")
    assert rows[0]["aligned_test_code"] == "SCI05"
    assert rows[0]["assessment_name"] == "NJSLA Science"
    assert rows[0]["percent_proficient"] == 0.279


def test_nj_suppression(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ELA03",
        [
            _nj("State", "Gender", "Male", "*", "30", "10"),  # count only
            _nj("City", "Gender", "Male", "8", "*", "*", district="0680"),
        ],
    )
    rows, problems, _, suppressed = _nj_rows(nj, tmp_path, "ELA03")
    male = [r for r in rows if r["region"] == "Camden"]
    assert len(male) == 1 and male[0]["comparison_entity"] == "State"
    assert male[0]["percent_proficient"] == 0.4
    assert male[0]["total_students"] == ""
    assert suppressed == 1
    assert "ELA03: no District Total rows for Newark" in problems


def test_nj_suppressed_state_cell_counts_once(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ELA03",
        [
            _nj("State", "Total", "All Students", "1000", "30", "10"),
            _nj("State", "Gender", "Female", "8", "*", "*"),
        ]
        + _all_cities([("Total", "All Students", "90", "20", "5")]),
    )
    # written under three regions, suppressed once
    assert _nj_rows(nj, tmp_path, "ELA03")[3] == 1


def test_nj_file_from_another_year_is_a_problem(tmp_path):
    nj = _load("build_nj_comps")
    path = tmp_path / "ELA03.xlsx"
    _write_xlsx(
        path,
        [
            ["NJSLA Spring 2025 Data For ELA03"],
            ["note"],
            NJ_HEADER,
            _nj("State", "Total", "All Students", "1000", "30", "10"),
        ],
    )
    assert nj.read_results(path, 2024)  # Spring 2025 is academic year 2024
    with pytest.raises(ValueError, match="Spring 2025 results, not Spring 2026"):
        nj.read_results(path, 2025)
    result = nj.build(tmp_path, 2025)
    assert result.rows == []
    assert any(p.startswith("ELA03.xlsx: holds Spring 2025") for p in result.problems)


def test_nj_file_without_header_is_a_problem(tmp_path):
    nj = _load("build_nj_comps")
    _write_xlsx(tmp_path / "ELA03.xlsx", [["Page not found"]])
    result = nj.build(tmp_path, 2024)
    no_header = "ELA03.xlsx: no County Code header row; check the file"
    assert no_header in result.problems


def test_nj_alg01_splits_middle_and_high_school(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ALG01",
        [
            _nj("State", "Total", "All Students", "1000", "30", "10"),
            _nj("State", "Gender", "Female", "500", "30", "10"),
            _nj("State", "Grade", "Grade - 06", "10", "90", "5"),
            _nj("State", "Grade", "Grade - 07", "20", "80", "5"),
            _nj("State", "Grade", "Grade - 08", "300", "60", "10"),
            _nj("State", "Grade", "Grade - 09", "600", "20", "0"),
            _nj("State", "Grade", "Grade - 10", "70", "15", "0"),
        ],
    )
    rows, *_ = _nj_rows(nj, tmp_path, "ALG01")
    newark = {
        (
            r["school_level"],
            r["grade_range_band"],
            r["comparison_demographic_group"],
            r["comparison_demographic_subgroup"],
        ): (r["percent_proficient"], r["total_students"], r["remove_row"])
        for r in rows
        if r["region"] == "Newark"
    }
    assert newark == {
        ("MS_HS", "MS_HS", "Total", "All Students"): (0.4, 1000, "TRUE"),
        ("MS_HS", "MS_HS", "Gender", "Female"): (0.4, 500, "TRUE"),
        ("MS", "3-8", "Grade", "Grade - 08"): (0.7, 300, "FALSE"),
        ("HS_09", "HS", "Grade", "Grade - 09"): (0.2, 600, "TRUE"),
        ("HS_10", "HS", "Grade", "Grade - 10"): (0.15, 70, "TRUE"),
    }


def test_nj_alg01_fold_needs_every_grade(tmp_path, monkeypatch):
    nj = _load("build_nj_comps")
    monkeypatch.setattr(nj, "ALG01_MS_GRADES", ("07", "08"))
    _nj_file(
        tmp_path, "ALG01", [_nj("State", "Grade", "Grade - 08", "300", "50", "10")]
    )
    rows, *_ = _nj_rows(nj, tmp_path, "ALG01")
    assert [r for r in rows if r["school_level"] == "MS"] == []


def test_nj_alg01_middle_school_can_fold_grades(tmp_path, monkeypatch):
    nj = _load("build_nj_comps")
    monkeypatch.setattr(nj, "ALG01_MS_GRADES", ("07", "08"))
    _nj_file(
        tmp_path,
        "ALG01",
        [
            _nj("State", "Grade", "Grade - 07", "100", "90", "10"),
            _nj("State", "Grade", "Grade - 08", "300", "50", "10"),
        ],
    )
    rows, *_ = _nj_rows(nj, tmp_path, "ALG01")
    ms = [r for r in rows if r["region"] == "Newark" and r["school_level"] == "MS"]
    assert len(ms) == 1
    assert ms[0]["comparison_demographic_subgroup"] == "All Students"
    assert ms[0]["percent_proficient"] == 0.7 and ms[0]["total_students"] == 400


def test_nj_file_url():
    nj = _load("build_nj_comps")
    by_code = {t.file_code: t for t in nj.TESTS}
    base = "https://nj.gov/education/assessment/results/reports"
    assert nj.file_url(by_code["ELA03"], 2024) == (
        f"{base}/2425/spring/ELA03%20NJSLA%20DATA%202024-25.xlsx"
    )
    assert nj.file_url(by_code["MATGP"], 2024) == (
        f"{base}/2425/njgpa/MATGP%20NJGPA%20DATA%202024-25.xlsx"
    )
    # From 2025-26 NJDOE uses underscores and an njsla folder
    assert nj.file_url(by_code["ELA03"], 2025) == (
        f"{base}/2526/njsla/ELA03_NJSLA_DATA_2025_26.xlsx"
    )
    assert nj.file_url(by_code["SC05"], 2025) == (
        f"{base}/2526/njsla/SC05_NJSLA_DATA_2025_26.xlsx"
    )
    assert nj.file_url(by_code["MATGP"], 2025) == (
        f"{base}/2526/njgpa/MATGP_NJGPA_DATA_2025_26.xlsx"
    )


def test_nj_maps_labels_renamed_in_2025(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ELA03",
        [
            _nj("State", "Total", "All Students", "1000", "30", "10"),
            _nj("State", "Race/Ethnicity", "African American", "300", "20", "5"),
            _nj("State", "Race/Ethnicity", "Pacific Islander", "10", "30", "0"),
            _nj("State", "Race/Ethnicity", "Multi-Racial", "50", "40", "0"),
            _nj("State", "Race/Ethnicity", "Declined-To-Report", "20", "40", "0"),
            _nj("State", "Subgroup", "Current - Njml", "80", "10", "0"),
            _nj("State", "Subgroup", "Former - Njml", "20", "50", "0"),
            _nj("State", "Subgroup", "Multilingual Learners", "100", "18", "0"),
            _nj("State", "Subgroup", "Multilingual Learner (Ml)- Yes", "85", "11", "0"),
            _nj("State", "Subgroup", "Iep - Yes", "150", "10", "0"),
            _nj("State", "Subgroup", "504", "30", "35", "0"),
        ]
        + _all_cities([("Total", "All Students", "90", "20", "5")]),
    )
    rows, problems, _, _ = _nj_rows(nj, tmp_path, "ELA03", 2025)
    newark_state = {
        r["comparison_demographic_subgroup"]: (
            r["comparison_demographic_group"],
            r["percent_proficient"],
            r["total_students"],
        )
        for r in rows
        if r["region"] == "Newark" and r["comparison_entity"] == "State"
    }
    assert newark_state == {
        "All Students": ("Total", 0.4, 1000),
        "African American": ("Aggregate Ethnicity", 0.25, 300),
        "Native Hawaiian": ("Aggregate Ethnicity", 0.3, 10),
        "Other": ("Aggregate Ethnicity", 0.4, 50),
        # ML is current plus former MLs, not Current - Njml or ML-Yes
        "ML": ("Subgroup", 0.18, 100),
    }
    assert problems == []


@pytest.mark.parametrize(
    ("all_learners", "current", "former"),
    [
        ("English Language Learners", "Current - ELL", "Former - ELL"),
        ("English Learners", "Current - ELL", "Former - ELL"),
        ("English Language Learners", "Current - Ell", "Former - Ell"),
        ("Multilingual Learners", "Current - Ml", "Former - Ml"),
    ],
)
def test_nj_ml_is_the_all_learner_group_in_every_wording(
    tmp_path, all_learners, current, former
):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ELA03",
        [
            _nj("State", "Total", "All Students", "1000", "30", "10"),
            _nj("State", "Subgroup", current, "80", "10", "0"),
            _nj("State", "Subgroup", former, "20", "50", "0"),
            _nj("State", "Subgroup", all_learners, "100", "18", "0"),
        ]
        + _all_cities([("Total", "All Students", "90", "20", "5")]),
    )
    rows, problems, _, _ = _nj_rows(nj, tmp_path, "ELA03")
    ml = {
        (r["percent_proficient"], r["total_students"])
        for r in rows
        if r["comparison_demographic_subgroup"] == "ML"
    }
    assert ml == {(0.18, 100)}
    assert problems == []


def test_nj_unknown_label_is_a_problem(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ELA03",
        [
            _nj("State", "Total", "All Students", "1000", "30", "10"),
            _nj("State", "Race/Ethnicity", "Two Or More Races", "50", "40", "0"),
        ]
        + _all_cities([("Total", "All Students", "90", "20", "5")]),
    )
    _, problems, _, _ = _nj_rows(nj, tmp_path, "ELA03")
    assert len(problems) == 1
    assert "ELA03" in problems[0] and "Two Or More Races" in problems[0]


def test_nj_two_spellings_for_one_subgroup_is_a_problem(tmp_path):
    nj = _load("build_nj_comps")
    both = [
        ("Subgroup", "English Language Learners", "80", "10", "0"),
        ("Subgroup", "Multilingual Learners", "80", "10", "0"),
    ]
    _nj_file(
        tmp_path,
        "ELA03",
        [_nj("State", *row) for row in both] + _all_cities(both),
    )
    _, problems, _, _ = _nj_rows(nj, tmp_path, "ELA03")
    # one problem, not one per entity
    assert len(problems) == 1
    assert (
        "English Language Learners and Subgroup / Multilingual Learners both map to"
        in problems[0]
    )


def test_nj_end_of_course_test_without_district_rows_is_a_note(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(
        tmp_path,
        "ALG02",
        [
            _nj("State", "Total", "All Students", "1000", "30", "10"),
            _nj("City", "Total", "All Students", "*", "*", "*", district="3570"),
        ],
    )
    _, problems, notes, _ = _nj_rows(nj, tmp_path, "ALG02")
    assert problems == []
    assert sorted(notes) == [
        "ALG02: no District Total rows for Camden",
        "ALG02: no District Total rows for Paterson",
    ]


def _camden_with_bad_demographics():
    """Camden's race and economic status mostly unrecorded; Newark's normal."""

    def city(district, cat, value, n):
        return _nj("City", cat, value, n, "20", "5", district=district)

    return [
        _nj("State", "Total", "All Students", "1000", "30", "10"),
        _nj("State", "Race/Ethnicity", "African American", "300", "20", "5"),
        city("0680", "Total", "All Students", "100"),
        city("0680", "Gender", "Female", "50"),
        city("0680", "Race/Ethnicity", "Hispanic", "*"),
        city("0680", "Race/Ethnicity", "White", "12"),
        city("0680", "Race/Ethnicity", "Declined-To-Report", "85"),
        city("0680", "Subgroup", "Non-Econ. Disadvantaged", "99"),
        city("3570", "Total", "All Students", "200"),
        city("3570", "Race/Ethnicity", "African American", "60"),
        city("3570", "Race/Ethnicity", "Declined-To-Report", "10"),
        city("3570", "Subgroup", "Non-Econ. Disadvantaged", "30"),
        city("4010", "Total", "All Students", "150"),
    ]


def test_nj_flags_implausible_city_demographics(tmp_path):
    nj = _load("build_nj_comps")
    _nj_file(tmp_path, "ELA03", _camden_with_bad_demographics())
    _, problems, _, _ = _nj_rows(nj, tmp_path, "ELA03")
    assert len(problems) == 2
    assert all("ELA03" in p and "Camden" in p for p in problems)
    assert any("race" in p for p in problems)
    assert any("economic status" in p for p in problems)


def test_nj_flags_a_loaded_count_short_of_its_second_field(tmp_path, monkeypatch):
    nj = _load("build_nj_comps")
    monkeypatch.setattr(nj, "WITHHELD", {})

    def city(district, value, n):
        return _nj("City", "Subgroup", value, n, "20", "5", district=district)

    _nj_file(
        tmp_path,
        "ELA03",
        [_nj("State", "Total", "All Students", "1000", "30", "10")]
        + _all_cities([("Total", "All Students", "200", "20", "5")])
        + [
            city("0680", "Multilingual Learners", "18"),
            city("0680", "Multilingual Learner (Ml)- Yes", "70"),
            city("3570", "Multilingual Learners", "58"),
            city("3570", "Multilingual Learner (Ml)- Yes", "60"),
            city("4010", "Students With Disabilities", "21"),
            city("4010", "Iep - Yes", "28"),
        ],
    )
    _, problems, _, _ = _nj_rows(nj, tmp_path, "ELA03", 2025)
    assert len(problems) == 2
    assert any("Camden City ML" in p and "18 testers against 70" in p for p in problems)
    assert any("Paterson City disability" in p for p in problems)

    # a withheld family is not checked
    monkeypatch.setattr(
        nj, "WITHHELD", {(2025, "0680"): ("ML",), (2025, "4010"): ("disability",)}
    )
    assert _nj_rows(nj, tmp_path, "ELA03", 2025)[1] == []


def test_nj_withheld_city_subgroups_are_left_out(tmp_path, monkeypatch):
    nj = _load("build_nj_comps")
    monkeypatch.setattr(nj, "WITHHELD", {(2024, "0680"): ("race", "economic status")})
    _nj_file(tmp_path, "ELA03", _camden_with_bad_demographics())
    result = nj.build(tmp_path, 2024)

    def subgroups(rows, region, entity):
        return {
            r["comparison_demographic_subgroup"]
            for r in rows
            if r["region"] == region and r["comparison_entity"] == entity
        }

    assert subgroups(result.rows, "Camden", "City") == {"All Students", "Female"}
    # Withholding touches only that district's City rows
    assert "African American" in subgroups(result.rows, "Camden", "State")
    assert "African American" in subgroups(result.rows, "Newark", "City")
    assert result.problems == []
    assert any("Camden" in n and "withheld" in n for n in result.notes)

    # ...and only that year
    other_year = nj.build(tmp_path, 2023)
    assert "White" in subgroups(other_year.rows, "Camden", "City")


def test_fl_wrong_school_year_is_a_problem(tmp_path):
    fl = _load("build_fl_comps")
    _fl_file(tmp_path, "state", "all", [_state(ELA3, "", "10", "5")])
    result = fl.build(tmp_path, 2026, "2026-27")
    assert result.rows == []
    assert result.problems[0].startswith("no rows for school year 2026-27")
