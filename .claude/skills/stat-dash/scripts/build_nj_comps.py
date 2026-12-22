"""Build NJ comps rows for the STAT comps sheet from NJDOE assessment result files.

NJDOE posts one .xlsx per test (NJSLA ELA/Math/Science, NJGPA) with school,
``District Total`` and ``State`` rows by subgroup. This script downloads them
for a year (or reads a folder of already-downloaded files) and emits State and
City rows for Newark, Camden and Paterson. City is the host public district.

Output: paste-ready TSV, no header, in the 14-column order of the
'State Assesssment Comps Demographics' tab. A summary goes to stderr.

Usage:
    uv run python .claude/skills/stat-dash/scripts/build_nj_comps.py \
        --academic-year 2024 --download-dir .claude/scratch/nj_2425 \
        --output .claude/scratch/nj_comps_2024.tsv

Pass ``--input-dir`` instead of ``--download-dir`` to skip the download.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import urllib.request
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# trunk-ignore(bandit/B405): input is an NJDOE result file, not untrusted user XML
from xml.etree import ElementTree

COLUMNS = [
    "academic_year",
    "assessment_name",
    "season",
    "school_level",
    "grade_range_band",
    "discipline",
    "aligned_test_code",
    "region",
    "comparison_entity",
    "comparison_demographic_group",
    "comparison_demographic_subgroup",
    "percent_proficient",
    "total_students",
    "remove_row",
]

# region -> NJDOE district code of the host public district (the City comp)
CITY_DISTRICTS = {
    "Newark": "3570",  # Newark Public School District
    "Camden": "0680",  # Camden City School District
    "Paterson": "4010",  # Paterson Public School District
}
REGION_ORDER = ["Newark", "Camden", "Paterson"]

BASE_URL = "https://nj.gov/education/assessment/results/reports"


@dataclass(frozen=True)
class Test:
    file_code: str  # NJDOE file code
    code: str  # sheet aligned_test_code
    assessment_name: str
    discipline: str
    school_level: str
    grade_range_band: str
    proficient_levels: tuple[str, ...]  # performance-level columns that count
    folder: str = "spring"  # URL folder through 2024-25; see file_url
    title: str = "NJSLA"


def _njsla(code: str, discipline: str, level: str, band: str) -> Test:
    return Test(code, code, "NJSLA", discipline, level, band, ("L4", "L5"))


TESTS = [
    *(_njsla(f"ELA0{g}", "ELA", "ES", "3-8") for g in (3, 4)),
    *(_njsla(f"ELA0{g}", "ELA", "MS", "3-8") for g in (5, 6, 7, 8)),
    _njsla("ELA09", "ELA", "HS", "HS"),
    *(_njsla(f"MAT0{g}", "Math", "ES", "3-8") for g in (3, 4)),
    *(_njsla(f"MAT0{g}", "Math", "MS", "3-8") for g in (5, 6, 7, 8)),
    _njsla("ALG01", "Math", "MS_HS", "MS_HS"),
    _njsla("GEO01", "Math", "HS", "HS"),
    _njsla("ALG02", "Math", "HS", "HS"),
    # NJSLA Science has four levels; proficient is Level 3 and above
    Test("SC05", "SCI05", "NJSLA Science", "Science", "MS", "3-8", ("L3", "L4")),
    Test("SC08", "SCI08", "NJSLA Science", "Science", "MS", "3-8", ("L3", "L4")),
    Test("SC11", "SCI11", "NJSLA Science", "Science", "HS", "HS", ("L3", "L4")),
    # NJGPA has two levels; Level 2 is graduation ready
    Test("ELAGP", "ELAGP", "NJGPA", "ELA", "HS", "HS", ("L2",), "njgpa", "NJGPA"),
    Test("MATGP", "MATGP", "NJGPA", "Math", "HS", "HS", ("L2",), "njgpa", "NJGPA"),
]

# NJDOE (Subgroup, Subgroup Type) -> sheet (group, subgroup). NJDOE's two
# column names are the other way round from what they hold: "Subgroup" carries
# the category and "Subgroup Type" the value. NJDOE renamed several values in
# the 2025-26 files; both spellings are listed, and a file carries one of them.
SUBGROUPS = {
    ("Total", "All Students"): ("Total", "All Students"),
    ("Race/Ethnicity", "White"): ("Aggregate Ethnicity", "White"),
    ("Race/Ethnicity", "Black or African American"): (
        "Aggregate Ethnicity",
        "African American",
    ),
    ("Race/Ethnicity", "African American"): ("Aggregate Ethnicity", "African American"),
    ("Race/Ethnicity", "Asian"): ("Aggregate Ethnicity", "Asian"),
    ("Race/Ethnicity", "American Indian"): ("Aggregate Ethnicity", "American Indian"),
    ("Race/Ethnicity", "Hispanic"): ("Aggregate Ethnicity", "Hispanic"),
    ("Race/Ethnicity", "Native Hawaiian"): ("Aggregate Ethnicity", "Native Hawaiian"),
    ("Race/Ethnicity", "Pacific Islander"): ("Aggregate Ethnicity", "Native Hawaiian"),
    ("Race/Ethnicity", "Other"): ("Aggregate Ethnicity", "Other"),
    ("Race/Ethnicity", "Multi-Racial"): ("Aggregate Ethnicity", "Other"),
    ("Gender", "Male"): ("Gender", "Male"),
    ("Gender", "Female"): ("Gender", "Female"),
    ("Subgroup", "Students With Disabilities"): (
        "Subgroup",
        "Students With Disabilities",
    ),
    # ML is NJDOE's all-learner group, current plus former MLs. KTAF's own ML
    # group follows NJDOE's definition, so both sides of a comparison count the
    # same students. NJDOE's wording for it changed over the years.
    ("Subgroup", "English Language Learners"): ("Subgroup", "ML"),
    ("Subgroup", "English Learners"): ("Subgroup", "ML"),
    ("Subgroup", "Multilingual Learners"): ("Subgroup", "ML"),
    ("Subgroup", "Economically Disadvantaged"): (
        "Subgroup",
        "Economically Disadvantaged",
    ),
    ("Subgroup", "Non-Econ. Disadvantaged"): (
        "Subgroup",
        "Non Economically Disadvantaged",
    ),
    ("Subgroup", "SE Accommodation"): ("Subgroup", "SE Accommodation"),
}

# Values with no sheet subgroup. Any value in neither list is reported as a
# problem, so a future NJDOE rename fails the run instead of dropping rows.
IGNORED_SUBGROUPS = {
    ("Gender", "Non-Binary/Undesignated"),
    ("Race/Ethnicity", "Declined-To-Report"),
    # current and former MLs on their own; ML loads the group of both
    ("Subgroup", "Current - ELL"),
    ("Subgroup", "Current - Ell"),
    ("Subgroup", "Current - Ml"),
    ("Subgroup", "Current - Njml"),
    ("Subgroup", "Former - ELL"),
    ("Subgroup", "Former - Ell"),
    ("Subgroup", "Former - Ml"),
    ("Subgroup", "Former - Njml"),
    ("Subgroup", "Multilingual Learner (Ml)- Yes"),
    ("Subgroup", "Multilingual Learner (Ml)- No"),
    ("Subgroup", "Iep - Yes"),
    ("Subgroup", "Iep - No"),
    ("Subgroup", "504"),
}

# A host district can have no takers for an end-of-course test, so a missing
# District Total there is a note; for a grade-level test it is a problem.
END_OF_COURSE_TESTS = ("ALG01", "GEO01", "ALG02")

# Sheet subgroups that come from one NJDOE demographic field
FAMILIES = {
    "race": (
        "White",
        "African American",
        "Asian",
        "American Indian",
        "Hispanic",
        "Native Hawaiian",
        "Other",
    ),
    "economic status": (
        "Economically Disadvantaged",
        "Non Economically Disadvantaged",
    ),
    "ML": ("ML",),
    "disability": ("Students With Disabilities",),
}

# (academic_year, district code) -> families whose City rows are left blank
# because NJDOE's file plainly fails to record them for that district. A blank
# comp reads as "the state gave no usable figure"; a loaded one is wrong. The
# TELLTALE and SECOND_FIELD checks in rows_for_test find these; add an entry
# only once NJDOE will not correct the file.
WITHHELD: dict[tuple[int, str], tuple[str, ...]] = {
    (2025, "0680"): ("race", "economic status", "ML", "disability"),
}

# family -> the NJDOE value that, holding most of a host district's testers,
# shows the field went unrecorded. Every host district is majority
# economically disadvantaged, so a majority "Non-Econ." is not real.
TELLTALE = {
    "race": ("Race/Ethnicity", "Declined-To-Report"),
    "economic status": ("Subgroup", "Non-Econ. Disadvantaged"),
}

# family -> (the value loaded, a second NJDOE value that counts nearly the same
# testers). Where the loaded count falls well short of the second one, the
# loaded field went unrecorded for that district. ML-Yes counts about the
# current MLs alone, so the ML group, which adds former MLs, should not fall
# below it. Files before 2025-26 carry no second value, so the check runs from
# 2025-26 on.
SECOND_FIELD = {
    "ML": (
        ("Subgroup", "Multilingual Learners"),
        ("Subgroup", "Multilingual Learner (Ml)- Yes"),
    ),
    "disability": (
        ("Subgroup", "Students With Disabilities"),
        ("Subgroup", "Iep - Yes"),
    ),
}
SECOND_FIELD_MIN_SHARE = 0.8

# Grade subgroups, carried for the end-of-course tests only. The sheet stores
# them as group "Grade":
# - ALG01 Grade - 08 -> school_level MS, band 3-8, remove_row FALSE. Staging
#   relabels it Total / All Students: the middle school ALG01 comparison.
# - ALG01 / GEO01 Grade - 09 and - 10 -> school_level HS_09 / HS_10, band HS,
#   remove_row TRUE. Staging rolls the ALG01 ones up into one weighted HS
#   Total / All Students row; the GEO01 ones are stored but unused.
# The ALG01 rows for all grades combined go in as MS_HS with remove_row TRUE:
# stored for reference, read by nothing.
# Grades 06 and 07 are not carried (the sheet never has); listing them in
# ALG01_MS_GRADES folds them into the MS row as a weighted Total / All Students.
ALG01_MS_GRADES = ("08",)
HS_GRADE_TESTS = ("ALG01", "GEO01")
HS_GRADES = ("09", "10")


def read_xlsx(path: Path) -> list[list[str]]:
    """Read the first worksheet of an .xlsx as rows of strings (stdlib only)."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            # trunk-ignore(bandit/B314): input is an NJDOE result file, not untrusted user XML
            root = ElementTree.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheet = sorted(
            n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)
        )[0]
        # trunk-ignore(bandit/B314): input is an NJDOE result file, not untrusted user XML
        root = ElementTree.fromstring(zf.read(sheet))
    rows: list[list[str]] = []
    for row in root.iter(f"{{{ns['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row.findall("m:c", ns):
            col = _column_index(c.get("r", ""))
            kind = c.get("t")
            if kind == "inlineStr":
                value = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            else:
                v = c.find("m:v", ns)
                value = "" if v is None or v.text is None else v.text
                if kind == "s" and value:
                    value = shared[int(value)]
            cells[col if col is not None else len(cells)] = value
        width = max(cells) + 1 if cells else 0
        rows.append([cells.get(i, "") for i in range(width)])
    return rows


def _column_index(ref: str) -> int | None:
    letters = re.match(r"[A-Z]+", ref)
    if not letters:
        return None
    n = 0
    for ch in letters.group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _clean(header: str) -> str:
    return re.sub(r"\s+", " ", header).strip()


def read_results(path: Path, academic_year: int | None = None) -> list[dict[str, str]]:
    """Rows of an NJDOE result file, keyed by the (whitespace-normalized) header.

    The header row moves (row 3 for NJSLA, row 4 for NJGPA), so it is found by
    its first cell. Footnote rows after the table are dropped. With
    academic_year, a title above the header naming another spring raises, so a
    folder reused from another year cannot load silently.

    Raises:
        ValueError: no header row, or the title names another year.
    """
    rows = read_xlsx(path)
    start = next(
        (i for i, r in enumerate(rows) if r and _clean(r[0]) == "County Code"), None
    )
    if start is None:
        raise ValueError(f"{path.name}: no County Code header row; check the file")
    if academic_year is not None:
        title = " ".join(v for r in rows[:start] for v in r)
        spring = re.search(r"Spring (\d{4})", title)
        if spring and int(spring.group(1)) != academic_year + 1:
            raise ValueError(
                f"{path.name}: holds Spring {spring.group(1)} results, not "
                f"Spring {academic_year + 1}; is the folder from another year?"
            )
    header = [_clean(h) for h in rows[start]]
    out = []
    for r in rows[start + 1 :]:
        rec = dict(zip(header, (v.strip() for v in r), strict=False))
        if rec.get("Subgroup Type"):
            out.append(rec)
    return out


def percent(value: str | None) -> float | None:
    value = (value or "").strip()
    if value in ("", "*"):
        return None
    return float(value)


@dataclass
class Result:
    rows: list[dict[str, object]]
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    suppressed: int = 0


def _row(year, test: Test, region, entity, level, band, group, sub, pct, n, remove):
    return {
        "academic_year": year,
        "assessment_name": test.assessment_name,
        "season": "Spring",
        "school_level": level,
        "grade_range_band": band,
        "discipline": test.discipline,
        "aligned_test_code": test.code,
        "region": region,
        "comparison_entity": entity,
        "comparison_demographic_group": group,
        "comparison_demographic_subgroup": sub,
        "percent_proficient": pct,
        "total_students": "" if n is None else n,
        "remove_row": "TRUE" if remove else "FALSE",
    }


def _blank_subgroups(academic_year: int, entity_key: tuple[str, str]) -> set[str]:
    """Sheet subgroups left blank for this entity under WITHHELD."""
    if entity_key[0] != "City":
        return set()
    return {
        sub
        for family in WITHHELD.get((academic_year, entity_key[1]), ())
        for sub in FAMILIES[family]
    }


def rows_for_test(
    test: Test, records: list[dict[str, str]], academic_year: int
) -> tuple[list[dict[str, object]], list[str], list[str], int]:
    """Comps rows for one test file, plus problems, notes and the suppressed count."""
    problems: list[str] = []
    notes: list[str] = []
    unmapped: list[tuple[str, str]] = []
    # (entity key, sheet subgroup) -> the NJDOE pair mapped to it
    mapped: dict[tuple[tuple[str, str], tuple[str, str]], tuple[str, str]] = {}
    # entity key -> {(category, value): (percent proficient, valid scores)}
    cells: dict[tuple[str, str], dict[tuple[str, str], tuple[float, int] | None]] = (
        defaultdict(dict)
    )
    for rec in records:
        if rec.get("County Code") == "State":
            entity_key = ("State", "")
        elif (
            rec.get("School Name") == "District Total"
            and rec.get("District Code") in CITY_DISTRICTS.values()
        ):
            entity_key = ("City", rec["District Code"])
        else:
            continue
        cat, value = rec.get("Subgroup", ""), rec.get("Subgroup Type", "")
        pair = (cat, value)
        if (
            cat != "Grade"
            and pair not in SUBGROUPS
            and pair not in IGNORED_SUBGROUPS
            and pair not in unmapped
        ):
            unmapped.append(pair)
        if pair in SUBGROUPS:
            # Two NJDOE spellings in one file would load two rows for one comp
            other = mapped.setdefault((entity_key, SUBGROUPS[pair]), pair)
            clash = (
                f"{test.file_code}: {other[0]} / {other[1]} and {cat} / {value} "
                f"both map to {' / '.join(SUBGROUPS[pair])}; keep one in SUBGROUPS "
                "and move the other to IGNORED_SUBGROUPS"
            )
            if other != pair and clash not in problems:
                problems.append(clash)
        levels = [percent(rec.get(f"{lv} Percent")) for lv in test.proficient_levels]
        n_raw = (rec.get("Valid Scores") or "").replace(",", "")
        if any(p is None for p in levels):
            cells[entity_key][(cat, value)] = None
            continue
        pct = round(sum(levels) / 100, 3)  # type: ignore[arg-type]
        # NJDOE sometimes suppresses only the count (State Female, to protect
        # a small Non-Binary cell): keep the percentage, leave the count blank.
        n = None if n_raw in ("", "*") else int(float(n_raw))
        cells[entity_key][(cat, value)] = (pct, n)

    for cat, value in unmapped:
        problems.append(f"{test.file_code}: unmapped subgroup {cat} / {value}")
    if ("State", "") not in cells:
        problems.append(f"{test.file_code}: no State rows")
    for region, district in CITY_DISTRICTS.items():
        got = cells.get(("City", district))
        if got is None:
            missing = f"{test.file_code}: no District Total rows for {region}"
            (notes if test.code in END_OF_COURSE_TESTS else problems).append(missing)
            continue
        all_n = (got.get(("Total", "All Students")) or (0, 0))[1]
        withheld = WITHHELD.get((academic_year, district), ())
        for family, telltale in TELLTALE.items():
            cell = got.get(telltale)
            if family in withheld or not (all_n and cell and cell[1]):
                continue
            if cell[1] > all_n / 2:
                problems.append(
                    f"{test.file_code}: {region} City {family} looks wrong: most "
                    f"testers are {telltale[1]}. Check the file; if NJDOE will "
                    "not correct it, add it to WITHHELD"
                )
        for family, (loaded, second) in SECOND_FIELD.items():
            cell, ref = got.get(loaded), got.get(second)
            if family in withheld or not (cell and cell[1] and ref and ref[1]):
                continue
            if cell[1] < ref[1] * SECOND_FIELD_MIN_SHARE:
                problems.append(
                    f"{test.file_code}: {region} City {family} looks wrong: "
                    f"{cell[1]} testers against {ref[1]} in {second[1]}. Check the "
                    "file; if NJDOE will not correct it, add it to WITHHELD"
                )

    # A suppressed cell is counted once per entity, not once per region it
    # is written under.
    carried = set(SUBGROUPS)
    if test.code == "ALG01":
        carried |= {("Grade", f"Grade - {g}") for g in ALG01_MS_GRADES}
    if test.code in HS_GRADE_TESTS:
        carried |= {("Grade", f"Grade - {g}") for g in HS_GRADES}
    suppressed = 0
    for entity_key, got in cells.items():
        blank = _blank_subgroups(academic_year, entity_key)
        suppressed += sum(
            1
            for pair, cell in got.items()
            if cell is None
            and pair in carried
            and SUBGROUPS.get(pair, ("", ""))[1] not in blank
        )

    out: list[dict[str, object]] = []
    for region in REGION_ORDER:
        for entity, entity_key in (
            ("State", ("State", "")),
            ("City", ("City", CITY_DISTRICTS[region])),
        ):
            got = cells.get(entity_key, {})
            remove_all = test.code == "ALG01"
            blank = _blank_subgroups(academic_year, entity_key)
            for pair, (group, sub) in SUBGROUPS.items():
                if got.get(pair) is None or sub in blank:
                    continue
                pct, n = got[pair]  # type: ignore[misc]
                out.append(
                    _row(
                        academic_year,
                        test,
                        region,
                        entity,
                        test.school_level,
                        test.grade_range_band,
                        group,
                        sub,
                        pct,
                        n,
                        remove_all,
                    )
                )
            if test.code == "ALG01":
                ms = [got.get(("Grade", f"Grade - {g}")) for g in ALG01_MS_GRADES]
                ms = [c for c in ms if c]
                if len(ALG01_MS_GRADES) == 1 and ms:
                    pct, n = ms[0]
                    out.append(
                        _row(
                            academic_year,
                            test,
                            region,
                            entity,
                            "MS",
                            "3-8",
                            "Grade",
                            f"Grade - {ALG01_MS_GRADES[0]}",
                            pct,
                            n,
                            False,
                        )
                    )
                # fold only when every grade is present with a count, so a
                # missing grade cannot pass for the whole middle school
                elif len(ms) == len(ALG01_MS_GRADES) and all(c[1] for c in ms):
                    n = sum(c[1] for c in ms)
                    pct = round(sum(c[0] * c[1] for c in ms) / n, 3)
                    out.append(
                        _row(
                            academic_year,
                            test,
                            region,
                            entity,
                            "MS",
                            "3-8",
                            "Total",
                            "All Students",
                            pct,
                            n,
                            False,
                        )
                    )
            if test.code in HS_GRADE_TESTS:
                for g in HS_GRADES:
                    c = got.get(("Grade", f"Grade - {g}"))
                    if not c:
                        continue
                    out.append(
                        _row(
                            academic_year,
                            test,
                            region,
                            entity,
                            f"HS_{g}",
                            "HS",
                            "Grade",
                            f"Grade - {g}",
                            c[0],
                            c[1],
                            True,
                        )
                    )
    return out, problems, notes, suppressed


def file_url(test: Test, academic_year: int) -> str:
    start, end = academic_year, (academic_year + 1) % 100
    year_folder = f"{start % 100:02d}{end:02d}"
    if academic_year >= 2025:
        # NJDOE's naming from the 2025-26 files on
        folder = test.title.lower()
        name = f"{test.file_code}_{test.title}_DATA_{start}_{end:02d}.xlsx"
    else:
        folder = test.folder
        name = f"{test.file_code}%20{test.title}%20DATA%20{start}-{end:02d}.xlsx"
    return f"{BASE_URL}/{year_folder}/{folder}/{name}"


def download(academic_year: int, target: Path) -> list[str]:
    """Download every test file into target; return the codes that failed."""
    target.mkdir(parents=True, exist_ok=True)
    failed = []
    for test in TESTS:
        dest = target / f"{test.file_code}.xlsx"
        if dest.exists():
            continue
        try:
            # trunk-ignore(bandit/B310): the URL is built from a fixed https base
            with urllib.request.urlopen(file_url(test, academic_year), timeout=60) as r:
                dest.write_bytes(r.read())
        except OSError as exc:  # URLError, HTTPError and socket timeouts
            failed.append(f"{test.file_code} ({exc})")
    return failed


def find_file(input_dir: Path, test: Test) -> Path | None:
    matches = sorted(input_dir.glob(f"{test.file_code}*.xlsx"))
    return matches[0] if matches else None


def build(input_dir: Path, academic_year: int) -> Result:
    result = Result(rows=[])
    for test in TESTS:
        path = find_file(input_dir, test)
        if path is None:
            result.missing_files.append(test.file_code)
            continue
        try:
            records = read_results(path, academic_year)
        except ValueError as exc:
            result.problems.append(str(exc))
            continue
        rows, problems, notes, suppressed = rows_for_test(test, records, academic_year)
        result.rows.extend(rows)
        result.problems.extend(problems)
        result.notes.extend(notes)
        result.suppressed += suppressed
    for (year, district), families in WITHHELD.items():
        if year == academic_year:
            region = next(r for r, d in CITY_DISTRICTS.items() if d == district)
            result.notes.append(
                f"{region} City {' and '.join(families)} withheld (WITHHELD)"
            )
    return result


def write_tsv(rows: list[dict[str, object]], output: Path) -> None:
    with output.open("w", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n"
        )
        writer.writerows(rows)


def summarize(result: Result) -> str:
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for r in result.rows:
        counts[(str(r["region"]), str(r["comparison_entity"]))] += 1
    lines = [f"{len(result.rows)} rows"]
    for (region, entity), n in sorted(counts.items()):
        lines.append(f"  {region} {entity}: {n}")
    lines.append(f"suppressed cells skipped: {result.suppressed}")
    if result.missing_files:
        lines.append("missing files: " + ", ".join(result.missing_files))
    for n in result.notes:
        lines.append(f"note: {n}")
    for p in result.problems:
        lines.append(f"PROBLEM {p}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--academic-year",
        type=int,
        required=True,
        help="starting year: 2024 for the 2024-25 files",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input-dir", type=Path, help="folder of downloaded files")
    source.add_argument(
        "--download-dir", type=Path, help="download the files here first"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    input_dir = args.input_dir
    if args.download_dir:
        failed = download(args.academic_year, args.download_dir)
        for f in failed:
            print(f"download failed: {f}", file=sys.stderr)
        input_dir = args.download_dir

    result = build(input_dir, args.academic_year)
    write_tsv(result.rows, args.output)
    print(summarize(result), file=sys.stderr)
    print(f"wrote {args.output}", file=sys.stderr)
    return 1 if result.problems or result.missing_files else 0


if __name__ == "__main__":
    sys.exit(main())
