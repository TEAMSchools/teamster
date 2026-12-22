"""Read and write a Cube measure's validation verdict in its model YAML.

A verdict rests on 2 fingerprints: the SQL Cube compiles for the measure
through the view the dashboard queried, compiled offline with
`src/cube/compile-sql.js` and a fixed security context so CI and cube-match get
the same value, and the git blob hash of the `.sql` file of the mart the
measure's cube reads. A change to either makes the verdict stale.

Writes edit the text in place: a ruamel round trip rewraps the long plain
scalars prettier leaves, so it cannot keep the rest of a file unchanged. The
block is placed by line from the composed YAML nodes, and removing it restores
the file byte for byte.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

# Every group a view policy reads, each with a placeholder allow-list, so any
# view compiles; the row filter it adds is the same constant on every run.
FIXED_CONTEXT = {
    "groups": ["student", "staff-directory", "staff-pii-all_in_scope"],
    "allowed_student_abbreviations": ["FINGERPRINT"],
    "allowed_abbreviations": ["FINGERPRINT"],
    "allowed_department_groups": ["FINGERPRINT"],
}
CHECKED_STATES = ("pass", "fail", "blocked")
_MART = re.compile(r"\bkipptaf_marts\.(\w+)")


@dataclass(frozen=True)
class Located:
    """Where a view member's measure and its mart live.

    Attributes:
        view_member: `<view>.<exposed name>`.
        cube: The cube that defines the measure.
        measure: The measure's name on that cube.
        cube_file: The cube's YAML file.
        view_file: The view's YAML file.
        has_override: Whether the view's include gives the measure its own
            `meta`, which replaces the cube's in that view.
        mart_file: The mart's `.sql` file, or None when none is found.
        overrides: (view file, view member) of every view override of the
            measure, in any view; each gets the same `validation` block.
    """

    view_member: str
    cube: str
    measure: str
    cube_file: Path
    view_file: Path
    has_override: bool
    mart_file: Path | None
    overrides: tuple[tuple[Path, str], ...] = ()


def _docs(model_dir: Path, kind: str) -> list[tuple[Path, dict]]:
    out = []
    for path in sorted((model_dir / kind).rglob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        out += [(path, doc) for doc in data.get(kind) or []]
    return out


def _includes(ref: dict, members: list[str]) -> list[tuple[str, str, bool]]:
    """(member, exposed name, has override) for each member a view join includes.

    `includes: "*"` takes every member of the cube except `excludes`; an
    include's `alias` renames it; `prefix: true` prefixes the cube's name.
    """
    cube = ref["join_path"].split(".")[-1]
    raw = ref.get("includes") or []
    if raw == "*":
        skip = set(ref.get("excludes") or [])
        raw = [m for m in members if m not in skip]
    out = []
    for include in raw:
        if not isinstance(include, (str, dict)):
            continue
        member = include["name"] if isinstance(include, dict) else include
        name = (include.get("alias") if isinstance(include, dict) else None) or member
        exposed = f"{cube}_{name}" if ref.get("prefix") else name
        out.append((member, exposed, isinstance(include, dict) and "meta" in include))
    return out


def _view_index(model_dir: Path) -> dict[str, tuple[str, str, Path, bool]]:
    """Map each `<view>.<exposed>` to (cube, member, view file, has override)."""
    members = {
        doc["name"]: [
            m["name"]
            for m in (doc.get("measures") or []) + (doc.get("dimensions") or [])
        ]
        for _, doc in _docs(model_dir, "cubes")
    }
    index = {}
    for path, view in _docs(model_dir, "views"):
        for ref in view.get("cubes") or []:
            cube = ref["join_path"].split(".")[-1]
            for member, exposed, override in _includes(ref, members.get(cube, [])):
                index[f"{view['name']}.{exposed}"] = (cube, member, path, override)
    return index


def _cube_doc(model_dir: Path, cube: str) -> tuple[Path, dict]:
    for path, doc in _docs(model_dir, "cubes"):
        if doc.get("name") == cube:
            return path, doc
    raise ValueError(f"no cube named {cube} under {model_dir}")


def _mart_file(doc: dict, marts_dir: Path) -> Path | None:
    m = _MART.search(str(doc.get("sql_table") or doc.get("sql") or ""))
    if not m:
        return None
    return next(iter(sorted(marts_dir.rglob(f"{m.group(1)}.sql"))), None)


def locate(view_member: str, model_dir: Path, marts_dir: Path) -> Located:
    """Find the measure behind a view member, its files and its mart."""
    found = _view_index(model_dir).get(view_member)
    if found is None:
        raise ValueError(f"{view_member} is not a member of any view")
    cube, member, view_file, override = found
    cube_file, doc = _cube_doc(model_dir, cube)
    if member not in {m["name"] for m in doc.get("measures") or []}:
        raise ValueError(f"{view_member} is not a measure of cube {cube}")
    overrides = tuple(
        (path, vm)
        for vm, (c, m, path, has) in sorted(_view_index(model_dir).items())
        if has and (c, m) == (cube, member)
    )
    return Located(
        view_member,
        cube,
        member,
        cube_file,
        view_file,
        override,
        _mart_file(doc, marts_dir),
        overrides,
    )


def _measure_node(data, cube: str, measure: str):
    doc = next(c for c in data["cubes"] if c["name"] == cube)
    return next(m for m in doc["measures"] if m["name"] == measure)


def _override_node(data, view_member: str, cube: str, measure: str):
    view_name = view_member.split(".", 1)[0]
    view = next(v for v in data["views"] if v["name"] == view_name)
    for ref in view.get("cubes") or []:
        if ref["join_path"].split(".")[-1] != cube:
            continue
        for include in ref.get("includes") or []:
            if isinstance(include, dict) and include.get("name") == measure:
                return include
    raise ValueError(f"{view_member} has no override in {view_name}")


def _plain(node):
    return json.loads(json.dumps(node)) if node is not None else None


def read_validation(loc: Located) -> dict | None:
    """Return the measure's `meta.validation` on its cube, or None."""
    data = yaml.safe_load(loc.cube_file.read_text(encoding="utf-8"))
    node = _measure_node(data, loc.cube, loc.measure)
    return _plain((node.get("meta") or {}).get("validation"))


def override_validation(loc: Located) -> dict | None:
    """Return the `meta.validation` on the measure's view override, or None."""
    data = yaml.safe_load(loc.view_file.read_text(encoding="utf-8"))
    node = _override_node(data, loc.view_member, loc.cube, loc.measure)
    return _plain((node.get("meta") or {}).get("validation"))


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _span(lines: list[str], start: int, column: int) -> int:
    """Return the line after the block that starts at `start`: the first later
    non-blank line indented at or left of `column`, with trailing blanks and
    comments at that depth left outside."""
    end = start + 1
    last = start
    while end < len(lines):
        line = lines[end]
        if line.strip() and _indent(line) <= column:
            break
        if line.strip() and not line.lstrip().startswith("#"):
            last = end
        end += 1
    return last + 1


def _key(node: yaml.MappingNode, name: str):
    return next(((k, v) for k, v in node.value if k.value == name), None)


def _items(node, name: str) -> list:
    """The child nodes of a mapping key's sequence; [] when it is absent."""
    found = _key(node, name) if isinstance(node, yaml.MappingNode) else None
    return list(found[1].value) if found and isinstance(found[1].value, list) else []


def _scalar(node, name: str) -> str:
    """A mapping key's scalar value; "" when it is absent."""
    found = _key(node, name) if isinstance(node, yaml.MappingNode) else None
    return str(found[1].value) if found and isinstance(found[1].value, str) else ""


def _set_text(text: str, find, block: dict | None) -> str:
    """Return `text` with `meta.validation` set (or removed) on the mapping
    `find(root)` returns."""
    lines = text.split("\n")
    item = find(yaml.compose(text))
    column = item.value[0][0].start_mark.column
    meta = _key(item, "meta")
    meta_line = meta[0].start_mark.line if meta is not None else -1
    if meta is not None:
        old = (
            _key(meta[1], "validation")
            if isinstance(meta[1], yaml.MappingNode)
            else None
        )
        if old is not None:
            start = old[0].start_mark.line
            del lines[start : _span(lines, start, old[0].start_mark.column)]
            if block is None and len(meta[1].value) == 1:
                del lines[meta_line]
            if block is None:
                return "\n".join(lines)
            return _set_text("\n".join(lines), find, block)
    if block is None:
        return text
    body = yaml.safe_dump(
        {"validation": block}, sort_keys=False, default_flow_style=False
    )
    # The block nests at the depth the file already uses under `meta`.
    if meta is None:
        at = _span(lines, item.start_mark.line, column - 1)
        new = [" " * column + "meta:"]
        child = column + 2
    else:
        at = _span(lines, meta_line, column)
        new = []
        values = meta[1].value if isinstance(meta[1], yaml.MappingNode) else []
        child = values[0][0].start_mark.column if values else column + 2
    new += [" " * child + line for line in body.rstrip("\n").split("\n")]
    lines[at:at] = new
    return "\n".join(lines)


def _measure_item(cube: str, measure: str):
    def find(root):
        for doc in _items(root, "cubes"):
            if _scalar(doc, "name") == cube:
                for m in _items(doc, "measures"):
                    if _scalar(m, "name") == measure:
                        return m
        raise ValueError(f"no measure {cube}.{measure}")

    return find


def _override_item(view_member: str, cube: str, measure: str):
    view_name = view_member.split(".", 1)[0]

    def find(root):
        for view in _items(root, "views"):
            if _scalar(view, "name") != view_name:
                continue
            for ref in _items(view, "cubes"):
                if _scalar(ref, "join_path").split(".")[-1] != cube:
                    continue
                for inc in _items(ref, "includes"):
                    if (
                        isinstance(inc, yaml.MappingNode)
                        and _scalar(inc, "name") == measure
                    ):
                        return inc
        raise ValueError(f"{view_member} has no override in {view_name}")

    return find


def _write(path: Path, find, block: dict | None) -> None:
    text = path.read_text(encoding="utf-8")
    new = _set_text(text, find, block)
    if new != text:
        path.write_text(new, encoding="utf-8")


def write_validation(loc: Located, block: dict | None) -> None:
    """Write the measure's `meta.validation`; None removes it.

    A view override replaces the cube's `meta` in that view, so the block is
    written into every override of the measure, in every view.
    """
    _write(loc.cube_file, _measure_item(loc.cube, loc.measure), block)
    targets = loc.overrides or (
        ((loc.view_file, loc.view_member),) if loc.has_override else ()
    )
    for view_file, view_member in targets:
        _write(view_file, _override_item(view_member, loc.cube, loc.measure), block)


def sql_fingerprints(view_members: list[str], cube_dir: Path) -> dict[str, str]:
    """Fingerprint each view member's compiled SQL, in 1 offline compile.

    The fingerprint is the first 16 hex characters of the SHA-256 of the SQL
    with its whitespace collapsed.
    """
    if not view_members:
        return {}
    queries = [{"measures": [m]} for m in view_members]
    # trunk-ignore(bandit/B603,bandit/B607): hardcoded node command, no shell
    proc = subprocess.run(
        ["node", "compile-sql.js", "model"],
        cwd=cube_dir,
        input=json.dumps({"queries": queries, "securityContext": FIXED_CONTEXT}),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"compile-sql.js failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )
    # Cube can print a warning on stdout first; the JSON is the last line.
    sqls = json.loads(proc.stdout.strip().splitlines()[-1])["sqls"]
    return {
        m: hashlib.sha256(" ".join(sql.split()).encode()).hexdigest()[:16]
        for m, sql in zip(view_members, sqls, strict=True)
    }


def mart_fingerprint(path: Path) -> str:
    """Return the git blob hash of a mart's `.sql` file as it is on disk."""
    # trunk-ignore(bandit/B603,bandit/B607): hardcoded git command, no shell
    return subprocess.run(
        ["git", "hash-object", path.name],
        cwd=path.parent,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _reverse_index(model_dir: Path) -> dict[tuple[str, str, str], str]:
    """Map (view, cube, measure) to its `<view>.<exposed>` name."""
    return {
        (vm.split(".", 1)[0], cube, member): vm
        for vm, (cube, member, _, _) in _view_index(model_dir).items()
    }


def stale(
    model_dir: Path,
    marts_dir: Path,
    cube_dir: Path,
    sql_fps: Callable[[list[str]], dict[str, str]] | None = None,
) -> list[tuple[Located, str]]:
    """Return each checked measure whose stored fingerprint no longer holds.

    A measure counts when its `state` is pass, fail or blocked; the second
    value says what changed: "sql", "mart", or "view" (a view the verdict was
    checked through no longer shows the measure).

    Args:
        model_dir: `src/cube/model`.
        marts_dir: `src/dbt/kipptaf/models/marts`.
        cube_dir: `src/cube`, where `compile-sql.js` runs.
        sql_fps: The SQL fingerprinter; `sql_fingerprints` by default.
    """
    reverse = _reverse_index(model_dir)
    checks: list[tuple[Located, dict, dict[str, str]]] = []
    out = []
    for path, doc in _docs(model_dir, "cubes"):
        for m in doc.get("measures") or []:
            block = (m.get("meta") or {}).get("validation")
            if not block or block.get("state") not in CHECKED_STATES:
                continue
            views = list(block.get("sql_fingerprints") or {})
            members = {
                view: reverse[(view, doc["name"], m["name"])]
                for view in views
                if (view, doc["name"], m["name"]) in reverse
            }
            if members:
                loc = locate(next(iter(members.values())), model_dir, marts_dir)
            else:
                loc = Located(
                    f"{views[0] if views else doc['name']}.{m['name']}",
                    doc["name"],
                    m["name"],
                    path,
                    path,
                    False,
                    _mart_file(doc, marts_dir),
                    tuple(
                        (vf, vm)
                        for vm, (c, mm, vf, has) in sorted(
                            _view_index(model_dir).items()
                        )
                        if has and (c, mm) == (doc["name"], m["name"])
                    ),
                )
            # A view the verdict was checked through no longer shows the
            # measure, so what the dashboard read has changed.
            if not views or len(members) < len(views):
                out.append((loc, "view"))
                continue
            checks.append((loc, block, members))
    wanted = sorted({vm for _, _, members in checks for vm in members.values()})
    current = (sql_fps or (lambda ms: sql_fingerprints(ms, cube_dir)))(wanted)
    for loc, block, members in checks:
        stored = block.get("sql_fingerprints") or {}
        if any(current.get(vm) != stored.get(view) for view, vm in members.items()):
            out.append((loc, "sql"))
        elif loc.mart_file and mart_fingerprint(loc.mart_file) != block.get(
            "mart_fingerprint"
        ):
            out.append((loc, "mart"))
    return out


def _without_verdicts(text: str):
    """Parse model YAML with every measure's `meta.validation` removed."""
    data = yaml.safe_load(text) or {}
    for cube in data.get("cubes") or []:
        for m in cube.get("measures") or []:
            (m.get("meta") or {}).pop("validation", None)
    for view in data.get("views") or []:
        for ref in view.get("cubes") or []:
            for inc in ref.get("includes") or []:
                if isinstance(inc, dict):
                    (inc.get("meta") or {}).pop("validation", None)
    return data


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    # trunk-ignore(bandit/B603,bandit/B607): hardcoded git command, no shell
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )


def _same_but_verdicts(repo: Path, rel: str) -> bool:
    """Whether a changed file matches origin/main once verdicts are set aside."""
    work = repo / rel
    main = _git(repo, "show", f"origin/main:{rel}")
    if not rel.endswith(".yml") or main.returncode != 0 or not work.exists():
        return False
    return _without_verdicts(main.stdout) == _without_verdicts(
        work.read_text(encoding="utf-8")
    )


def differs_from_main(paths: list[Path], repo: Path) -> list[Path]:
    """Return the paths whose content differs from origin/main.

    Verdicts cube-match wrote (`meta.validation`) do not count, so a later run
    in the same checkout still writes. An untracked file counts as a change.
    """
    out = []
    for p in paths:
        changed = _git(repo, "diff", "--name-only", "origin/main", "--", str(p))
        untracked = _git(
            repo, "ls-files", "--others", "--exclude-standard", "--", str(p)
        )
        # A git error (no origin/main, not a repo) fails closed: no verdicts.
        if (
            changed.returncode != 0
            or untracked.returncode != 0
            or untracked.stdout.strip()
            or any(
                not _same_but_verdicts(repo, rel) for rel in changed.stdout.splitlines()
            )
        ):
            out.append(p)
    return out


def fetch_main(repo: Path) -> bool:
    """Fetch origin/main so the comparison is current; False when it fails."""
    return _git(repo, "fetch", "-q", "origin", "main").returncode == 0
