"""The dashboard file: one YAML file per dashboard in `src/cube/match/`.

It holds the dashboard's sheets (how each one maps to Cube), the formulas the
analyst confirmed, and the rules: every judgment call about a difference.
Nothing in it may hold a student or staff value; owners are named by role.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

RuleKind = Literal[
    "deliberate", "dashboard_fix", "cube_fix", "source_fix", "owner_question"
]
RULE_KINDS = ("deliberate", "dashboard_fix", "cube_fix", "source_fix", "owner_question")

_ID_LIKE = re.compile(r"\d{6,}")


@dataclass
class FilterMap:
    """One sheet filter and where it lives on each side.

    Attributes:
        caption: The filter's caption on the sheet.
        column: The dashboard source column it filters, if any.
        member: The Cube member for it; None means Cube has no member, so the
            report lists it as "Missing in Cube: <caption>".
        values: The analyst's starting slice for every check of the sheet,
            not a copy of Tableau's default; None means every value (the
            year filter then starts at the current academic year). A None
            inside the list stands for the null member.
        exclude: Whether the slice is every value except `values`.
        missing_in_cube: "not_needed" when Cube deliberately has no member,
            which drops the filter from the Missing in Cube list.
        reason: Why Cube does not need it; required with "not_needed".
    """

    caption: str
    column: str | None
    member: str | None
    values: list | None = None
    exclude: bool = False
    missing_in_cube: str | None = None
    reason: str = ""


@dataclass
class Formula:
    """One number on the dashboard and Cube's member for it, as confirmed.

    Attributes:
        number: The field the sheet shows.
        dashboard: The dashboard's definition in plain words (the workbook
            calculation and the dbt SQL under it).
        cube: Cube's member and its definition in plain words.
        confirmed_on: The date the analyst confirmed the pair.
        workbook_published: The workbook's last-published time at confirmation.
        member_fingerprints: Each Cube member's compiled-SQL fingerprint at
            confirmation (`Cube.member_fingerprint`).
        workbook_fingerprint: The sheet's calculation fingerprint at
            confirmation (`SheetInfo.fingerprint`). With it, a republish only
            asks for reconfirmation when the sheet's own logic changed.
    """

    number: str
    dashboard: str
    cube: str
    confirmed_on: str
    workbook_published: str
    member_fingerprints: dict[str, str] = field(default_factory=dict)
    workbook_fingerprint: str = ""


@dataclass
class Sheet:
    """How one published sheet maps to Cube.

    Attributes:
        name: The worksheet's name.
        measure: The Cube measure the sheet's number is compared with.
        cube_query: The Cube query at the sheet's grain.
        sql: The dashboard side at the sheet's grain: columns `keys` + `value`.
        keys: The dimension columns of `sql`, in the order of the Cube query's
            dimensions.
        decimals: Decimals the sheet displays.
        percent: Whether the sheet shows the value as a percent.
        filters: Every filter on the sheet.
        formulas: The confirmed formula pairs for the sheet's numbers.
        rows_sql: The students behind each cell: `keys`, the student column,
            and any per-student value columns.
        student_column: The student column of `rows_sql`.
        cube_rows_query: The Cube query for the same rows.
        student_member: The Cube member holding the student.
        export_names: The Tableau export's column header for each key and for
            `value`, for setup's check of `sql` against the export.
        export_aliases: Per key, the names the workbook displays mapped back to
            the stored values (`{"region": {"CAM": "Camden"}}`).
        export_count: For a roster, which shows no number: each key's value is
            the count of export rows with that key, and `sql` counts students.
        zero_is_blank: A count sheet where Tableau shows no mark for 0: Cube's 0
            against a blank cell is a match. Never on a rate, where blank means
            no denominator.
        export_rows: Export column values a row must have to be read, for a
            sheet whose export holds several measures in one column
            (`{"Measure Names": "Avg Scores by Standard - School-Level"}`).
        worksheet: The Tableau worksheet, when it differs from `name` (several
            parameter entries share one worksheet).
        parameters: Workbook parameter values this entry is checked at. A
            parameter that changes the number gets one sheet entry per value
            ("Growth by School (BOY to MOY)"), each with its own SQL and Cube
            query; runs never vary parameters.
        skip: Why the sheet is left out; set only on a skipped sheet.
    """

    name: str
    measure: str = ""
    cube_query: dict = field(default_factory=dict)
    sql: str = ""
    keys: list[str] = field(default_factory=list)
    decimals: int = 0
    percent: bool = False
    filters: list[FilterMap] = field(default_factory=list)
    formulas: list[Formula] = field(default_factory=list)
    rows_sql: str = ""
    student_column: str = ""
    cube_rows_query: dict = field(default_factory=dict)
    student_member: str = ""
    export_names: dict[str, str] = field(default_factory=dict)
    export_aliases: dict[str, dict[str, str]] = field(default_factory=dict)
    export_rows: dict[str, str] = field(default_factory=dict)
    export_count: bool = False
    zero_is_blank: bool = False
    worksheet: str = ""
    parameters: dict[str, str] = field(default_factory=dict)
    skip: str | None = None

    @classmethod
    def skipped(cls, name: str, why: str) -> Sheet:
        """Return a sheet left out, with the one-line reason."""
        return cls(name=name, skip=why)


@dataclass
class Rule:
    """One judgment call about a difference between the dashboard and Cube.

    Attributes:
        id: A short name, unique in the file.
        text: The rule in a plain sentence.
        higher: Which side counts more where the rule applies.
        students: SQL returning one column, `student`: the students the rule
            covers.
        expected: The expected number of covered students, low to high.
        kind: What the rule is: a deliberate difference, a fix owed, or a
            question for the domain owner.
        task: The fix's or question's task link; empty only when deliberate.
        sheets: The sheets the rule applies to.
    """

    id: str
    text: str
    higher: Literal["dashboard", "cube"]
    students: str
    expected: tuple[int, int]
    kind: RuleKind
    task: str | None
    sheets: list[str]


@dataclass
class Dashboard:
    """One dashboard's file.

    Attributes:
        key: The file's name without `.yml`.
        workbook: The Tableau workbook's id.
        views: The Cube views the dashboard reads.
        owner_role: The domain owner's role, never a person.
        asana_task: The Asana dashboard task's id.
        raw_members: Per view, the member `Cube.compile` filters on to keep a
            check off rollups.
        sheets: The published sheets.
        rules: The judgment calls.
        prune: Facts a run may limit to one academic year, each
            `{table: dataset.table, column: <its date column>}`, once a sheet's
            default cells show the limit changes nothing.
        year_filter: The filter caption holding the academic year.
    """

    key: str
    workbook: str
    views: list[str]
    owner_role: str
    asana_task: str
    raw_members: dict[str, str] = field(default_factory=dict)
    sheets: list[Sheet] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    prune: list[dict] = field(default_factory=list)
    year_filter: str = "Academic Year"


def _drop_empty(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def to_dict(d: Dashboard) -> dict:
    """Return the dashboard as plain data, skipping empty fields."""
    out = dataclasses.asdict(d)
    out["sheets"] = [_drop_empty(s) for s in out["sheets"]]
    for r in out["rules"]:
        r["expected"] = list(r["expected"])
    return out


def from_dict(data: dict) -> Dashboard:
    """Build a dashboard from plain data."""
    sheets = []
    for s in data.get("sheets") or []:
        s = dict(s)
        s["filters"] = [FilterMap(**f) for f in s.get("filters") or []]
        s["formulas"] = [Formula(**f) for f in s.get("formulas") or []]
        sheets.append(Sheet(**s))
    rules = []
    for r in data.get("rules") or []:
        r = dict(r)
        r["expected"] = tuple(r["expected"])
        rules.append(Rule(**r))
    return Dashboard(
        key=data["key"],
        workbook=data["workbook"],
        views=list(data.get("views") or []),
        owner_role=data["owner_role"],
        asana_task=str(data["asana_task"]),
        raw_members=dict(data.get("raw_members") or {}),
        sheets=sheets,
        rules=rules,
        prune=list(data.get("prune") or []),
        year_filter=data.get("year_filter") or "Academic Year",
    )


def load(path: Path) -> Dashboard:
    """Read a dashboard file."""
    return from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def save(d: Dashboard, path: Path) -> None:
    """Write a dashboard file, keeping field order."""
    Path(path).write_text(
        yaml.safe_dump(to_dict(d), sort_keys=False, allow_unicode=True, width=88),
        encoding="utf-8",
    )


def validate(d: Dashboard) -> list[str]:
    """Return the file's problems as plain sentences; empty when it is fine."""
    problems: list[str] = []
    if "@" in d.owner_role:
        problems.append(
            "owner_role must be a role, such as Teaching & Learning, not an email"
        )
    names = [s.name for s in d.sheets]
    for s in d.sheets:
        if s.skip:
            continue
        dims = s.cube_query.get("dimensions") or []
        if len(dims) != len(s.keys):
            problems.append(
                f"{s.name}: {len(s.keys)} keys but {len(dims)} Cube dimensions; "
                "give one key per dimension, in the same order"
            )
        row_dims = s.cube_rows_query.get("dimensions") or []
        if s.student_member and s.student_member in row_dims[: len(s.keys)]:
            problems.append(
                f"{s.name}: cube_rows_query must list one dimension per key, in "
                "key order, before the student; its rows_sql returns the keys "
                "the same way"
            )
        if not s.sql or not s.cube_query.get("measures"):
            problems.append(f"{s.name}: needs both its SQL and a Cube measure")
        if s.zero_is_blank and s.percent:
            problems.append(
                f"{s.name}: zero_is_blank is for counts; a blank rate has no "
                "denominator, which is not 0%"
            )
        for f in s.filters:
            if f.missing_in_cube is None:
                continue
            if f.missing_in_cube != "not_needed":
                problems.append(
                    f"{s.name}: filter {f.caption}: missing_in_cube can only be "
                    "not_needed"
                )
            elif f.member:
                problems.append(
                    f"{s.name}: filter {f.caption} has a Cube member, so it is "
                    "not missing in Cube"
                )
            elif not f.reason:
                problems.append(
                    f"{s.name}: filter {f.caption}: not_needed needs a reason"
                )
        for slot in ("{where}", "{dims}"):
            if s.sql and slot not in s.sql:
                problems.append(
                    f"{s.name}: its SQL needs the {slot} slot, or filter checks "
                    "cannot reach the dashboard side"
                )
    ids = [r.id for r in d.rules]
    for r in d.rules:
        if ids.count(r.id) > 1:
            problems.append(f"rule {r.id}: the id is used more than once")
        if r.kind not in RULE_KINDS:
            problems.append(f"rule {r.id}: kind {r.kind!r} is not one of {RULE_KINDS}")
        if r.kind != "deliberate" and not r.task:
            problems.append(f"rule {r.id}: a {r.kind} rule needs its task link")
        if _ID_LIKE.search(r.students) or _ID_LIKE.search(r.text):
            problems.append(
                f"rule {r.id}: holds a run of 6 or more digits, which may be a "
                "student id; describe the students by their columns instead"
            )
        if r.expected[0] > r.expected[1]:
            problems.append(f"rule {r.id}: expected range runs high to low")
        for sheet in r.sheets:
            if sheet not in names:
                problems.append(f"rule {r.id}: names no sheet {sheet!r}")
    return problems
