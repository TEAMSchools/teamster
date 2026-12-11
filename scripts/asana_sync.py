# /// script
# dependencies = ["requests"]
# ///
"""Keep "Data Marts + Semantic Layer" in sync with its dependencies and with what ships in Cube.

  uv run --with requests python scripts/asana_sync.py --only <dashboard task gid>          # preview, changes nothing
  uv run --with requests python scripts/asana_sync.py --only <dashboard task gid> --apply  # make the changes
  uv run --with requests python scripts/asana_sync.py --section "1 · Assessments"          # one project section
  uv run --with requests python scripts/asana_sync.py --only <gid> --members members.json  # tick from production Cube

--only limits the run to one dashboard task's measure and dimension rows and skips step 1, so a validation
changes nothing else; the cube builder uses it, one dashboard at a time. --section does the same for every
dashboard in one project section. With neither, the run covers every dashboard. Run it from a teamster
checkout: it runs `git fetch` and reads src/cube/model and the validator's verdicts on origin/main.

Needs ASANA_PAT, your own personal access token, in the environment for both modes. Create one in Asana's
developer console (app.asana.com/0/my-apps), then load it without echoing it or saving it to history:
  read -rs ASANA_PAT && export ASANA_PAT

Dashboards are the project's top-level tasks tagged `dashboard`. Rows are:
  - a dashboard task's measure subtasks (tagged `measure`, or notes carrying a `Status:` line);
  - an untagged subtask of a dashboard task whose notes carry a `Used by:` line (a deferred row): a dimension;
  - rows tagged `measure` or `dimension` at any depth below a dashboard: under its PR task (a synced `#NNNN | <conventional
    title>` task) below the build task (`#NNNN | feat(cube): build <dashboard> in Cube`), or under a legacy
    layout: work issues (`#NNNN | feat(dbt|cube): <what> · <table>`) under the build task (then called the hub),
    a legacy PR task (`PR (dbt|Cube): <what> · <table>`), or a synced `#NNNN |` task directly below the
    dashboard. A row's parent is its nearest PR task or work item; the build task, its decisions task (approval
    subtasks, never rows) and validate tasks are not work items. With no stage
    blockers left, a row with a parent takes its status from it: needs-data while the parent is an open dbt PR
    or an open dbt PR blocks it, needs-cube otherwise. A row with no work item above it takes the `Needs:` line.
    An untagged task below the top level whose notes carry a `Used by:` line is tagged `dimension`; any other
    untagged task under a PR task is a work item, not a row;
  - dimension rows: subtasks of table tasks, other than `mart:` / `cube:` / `view:` stages, whose notes carry
    a `Used by:` line of dashboard task links. One dimension row lives on the table its column comes from.
Each run:
  1. Chains stages inside every table task: `mart:` blocks `cube:`, `cube:` blocks `view:` (adds only missing links).
     It never links table tasks to dashboards: a dashboard is blocked by its own PR tasks.
  2. Ticks a row done when it is live in Cube: every Cube member its notes name is on a public view on main, and
     no blocker on the row is open. With --members <path>, "on a public view" is read from the members.json the
     validator's `members` command writes from production /v1/meta, and no view or cube file is read; a missing or unreadable
     file, one with no view member, or one `members` wrote from any Cube but production or a local one it started
     from main's `src/cube` (`--local-main`) stops the run before any change, as does a local one once
     `src/cube` has changed on origin/main. Validation does not gate done. A row blocks only on the stage or addition that
     builds its own member: a cut belongs on its dimension row, so the report lists rows whose members are on main
     but a blocker is open. Every other done row is unticked, with the reason in the report. Each row under a
     PR task that is not live is listed under "Not live yet under a PR task" with the members it misses.
  3. Gives each open row at most one status tag; done rows carry none:
       an open mart stage or column addition -> needs-data
       otherwise an open cube / view stage   -> needs-cube
       otherwise a `Needs: data` / `Needs: cube` line in the notes, the triage for a row nobody has made a task for
       otherwise                              -> none (nobody has worked out what it needs yet)
  4. Tags every row `measure` or `dimension` (drops the duplicate workspace `measure` tag).
  5. Tags a row `validated` when the validator showed Cube matches every dashboard it serves, and removes the tag
     otherwise. It reads each `<VERDICTS_PATH>/*.json` the validator commits beside the validation files, from
     origin/main in every mode, `--members` included: per Cube member and view, `pass` or `fail`, for the dashboard
     task its file names (`asana_dashboard`). A file with `"stale": true` (`compare` ran since its `sort`) counts
     each of its members as `fail`. A row's dashboards are the dashboard it sits under (none for a table-task row) and
     each one its `Used by:` line links; its members are the Cube members its notes name, as for step 2. A
     member named by its view takes that view's verdict; a bare one, or one named by its cube, takes every view's.
     It is validated when one of its dashboards has a verdict for every member, every published sheet of that
     dashboard is covered (a file's `sheets`: missing or null, or `not_covered` listing any, withholds the tag), and
     none has a `fail` for any. A
     row naming no member is left alone. With no verdict file that names a dashboard, the step is skipped and every
     tag stays; otherwise a row whose dashboards have no verdicts loses the tag. A file with no `asana_dashboard`,
     one naming a task not tagged `dashboard`, one marked stale, and one that cannot be read, is reported.
  6. Strips the tags in OLD_TAGS from every row.
The report also lists each untagged task under a PR task that is not a work item: without a kind tag it drops
off the status page.
"""

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

API = "https://app.asana.com/api/1.0"
PROJECT = "1213735218595734"
WORKSPACE = "913513768672"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEASURE_TAG, DUP_MEASURE_TAG = "1214073246940451", "1215598455588323"
DASHBOARD_TAG = "dashboard"
KINDS = ("measure", "dimension")
# At most one on an open row, from its open blockers; done rows carry none.
STATUS = ["needs-data", "needs-cube"]
DIMENSION = "dimension"  # on each dimension row, as `measure` is on measure rows
# No rule sets these; the sync strips them from every row. It leaves any tag that is not a STATUS, kind or old tag.
OLD_TAGS = [
    "cube-covered",
    "cube-partial",
    "mart-ready",
    "mart-missing",
    "untriaged",
    "matched",
    "mismatch",
    "unvalidated",
]
# The host of production Cube Cloud's REST URL. `--members` reads only a members.json the validator's `members`
# command wrote against it, or from a local Cube serving main's `src/cube` while that tree is still origin/main's;
# any other local Cube would tick rows that are not live. A test holds this equal to the validator's copy.
PRODUCTION_CUBE_HOST = "safe-hollsopple.gcp-us-central1.cubecloudapp.dev"
# What the Cube server never reads under src/cube, so `--members`' check ignores it: a copy of the validator's
# `local_main.UNSERVED_DIRS`/`UNSERVED_NAMES`, and `main_cube_tree` of its `served_tree`; a test holds them equal.
CUBE_DIR = "src/cube"
UNSERVED_DIRS = ("validation/", "mcp/")
UNSERVED_NAMES = ("*.test.js", "*.live.js", "*.md")
# UNSERVED_NAMES leave out nothing under it: Cube compiles its .js, .yml, .yaml, .jinja and .py files at any depth,
# and every other file there counts too, failing closed.
MODEL_DIR = "model/"
# Where the validator commits each validation file's verdicts, `<key>.json` (scripts/cube_validation/verdicts.py),
# read on origin/main.
VERDICTS_PATH = "src/cube/validation/verdicts"
VALIDATED = "validated"
TABLE = re.compile(r"^(dim|fct|bridge)_[a-z0-9_]+$")
FIELDS = "name,completed,notes,tags.name,tags.gid,dependencies.gid,parent.name"
ROWF = "name,completed,notes,tags.name,tags.gid,dependencies"
USED_BY = re.compile(r"^\s*Used by:\s*(.*)$", re.M)
TASK_GID = re.compile(r"\b(\d{16})\b")
NEEDS = re.compile(r"^\s*Needs:\s*(cube|data)\b", re.M | re.I)

# Run state. main() sets these; the helpers below read them.
APPLY = False
ONLY = None
WHERE = "on main"  # where the run reads shipped members: "in production" with --members
s = None
changes = []
shipped, cube_members = set(), set()
status_gid, kind_gid, old_gid = {}, {}, {}
stage_map = {}
report_ticked, report_untick, report_unverified = [], [], []
report_blocked_on_main, report_not_live, report_untagged = [], [], []
# Step 5: per dashboard gid, {member: verdict} (None skips the step) and its files with sheets not covered.
verdicts, validated_gid, verdicts_uncovered = None, None, {}
report_not_validated, report_validated_open = [], []


# ---------------------------------------------------------------- pure helpers
def _tag_names(task):
    return {t["name"].lower() for t in task.get("tags") or []}


def dashboard_gids(tasks):
    """Gids of the tasks tagged `dashboard`, in the order given."""
    return [t["gid"] for t in tasks if DASHBOARD_TAG in _tag_names(t)]


def dashboards_in_section(tasks, section):
    """Gids of the dashboards in the named project section; every dashboard when section is None."""
    return [
        t["gid"]
        for t in tasks
        if DASHBOARD_TAG in _tag_names(t)
        and (
            section is None
            or any(
                (m.get("section") or {}).get("name") == section
                for m in t.get("memberships") or []
            )
        )
    ]


def row_kind(task):
    """'measure' or 'dimension' from the task's tags, else None."""
    names = _tag_names(task)
    return next((k for k in KINDS if k in names), None)


def want_status(*, live, stage_blockers, needs_line):
    """The status tag for a row whose blockers are table stages.

    A blocker outranks the notes' `Needs:` line; done blockers count for nothing.
    """
    if live:
        return None
    open_blockers = [b for b in stage_blockers if not b.get("completed")]
    if any(b["kind"] in ("mart", "addition") for b in open_blockers):
        return "needs-data"
    if open_blockers:
        return "needs-cube"
    if needs_line:
        return f"needs-{needs_line.lower()}"
    return None


PR_BRACKET = re.compile(r"\((dbt|cube)\)", re.I)
SYNCED_SCOPE = re.compile(r"^#\d+\s*\|\s*\w+\(([^)]*)\)")


def pr_type(name):
    """'dbt' or 'cube' for a PR task, from `(dbt)` / `(Cube)` or a synced task's commit scope.

    A synced `#NNNN | feat(dbt,cube): ...` PR changes the data first, so dbt wins when both appear.
    """
    if m := PR_BRACKET.search(name or ""):
        return m.group(1).lower()
    if m := SYNCED_SCOPE.match(name or ""):
        scopes = {x.strip().lower() for x in m.group(1).split(",")}
        if "dbt" in scopes:
            return "dbt"
        if "cube" in scopes:
            return "cube"
    return None


SYNCED = re.compile(r"^#\d+\s*\|\s*(?:\w+\([^)]*\):\s*)?")
HUB_OR_VALIDATE = re.compile(r"(?i)\b(build|validate) .+ in cube$")
LEGACY_PR = re.compile(r"(?i)^PR\b[^:]*\((dbt|cube)\):")


def is_work_item(task):
    """A task that does the work a row waits on: a synced `#NNNN |` task, or a legacy `PR (dbt|Cube):` placeholder.

    The build task (`build <dashboard> in Cube`, the hub in legacy layouts), its decisions task and validate tasks
    only group their subtasks, so they are not work items. A legacy owner review task is one.
    """
    name = task.get("name") or ""
    if m := SYNCED.match(name):
        return not HUB_OR_VALIDATE.search(name[m.end() :].strip())
    return bool(LEGACY_PR.match(name))


def rows_under(dashboard, tree):
    """Rows below one dashboard task at any depth, and the untagged tasks that look like rows, each with its parent.

    `tree` maps a task gid to its subtasks. A row is a task tagged `measure` or `dimension`; its parent is the
    nearest ancestor that is a work item (a build or validate task is not), or None. Below the dashboard's own
    subtasks, an untagged task whose notes carry a `Used by:` line is a row too, a dimension, as on a table task.
    Table tasks keep their own path. Any other untagged task whose nearest work item is a PR task comes back with
    that PR task, for the report: without its kind tag it drops off the status page.
    """
    rows, untagged = [], []

    def walk(gid, parent, top):
        for c in tree.get(gid, []):
            if TABLE.match(c["name"]):
                continue
            if row_kind(c) or (not top and USED_BY.search(c.get("notes") or "")):
                rows.append((c, parent))
                continue
            work = is_work_item(c)
            if not top and not work and parent and pr_type(parent["name"]):
                untagged.append((c, parent))
            walk(c["gid"], c if work else parent, False)

    walk(dashboard["gid"], None, True)
    return rows, untagged


def direct_rows(children):
    """A dashboard's own rows, each with its kind: tagged, a legacy measure with a `Status:` line, or an
    untagged subtask with a `Used by:` line (a deferred row), which is a dimension. Table and PR tasks are not rows.
    """
    out = []
    for r in children:
        notes = r.get("notes") or ""
        if TABLE.match(r["name"]) or pr_type(r["name"]):
            continue
        if kind := row_kind(r):
            out.append((r, kind))
        elif "Status:" in notes:
            out.append((r, "measure"))
        elif USED_BY.search(notes):
            out.append((r, "dimension"))
    return out


def want_status_pr(*, live, parent, parent_blockers):
    """The status tag for a row under a PR task.

    needs-data while the parent is an open dbt PR or an open dbt PR blocks it; otherwise needs-cube, including
    a merged parent whose members are not on a public view yet.
    """
    if live:
        return None
    if pr_type(parent["name"]) == "dbt" and not parent.get("completed"):
        return "needs-data"
    if any(
        pr_type(b["name"]) == "dbt" and not b.get("completed") for b in parent_blockers
    ):
        return "needs-data"
    return "needs-cube"


def view_includes(yml):
    """(include name, exposed name) for each member of one view file.

    A `prefix: true` join exposes `<cube>_<member>` (the last join_path cube); an include is a bare name or the
    dict form `- name: <member>`. Notes may name either form, so both count.
    """
    out, cube, prefix = [], None, False
    for line in yml.splitlines():
        if m := re.match(r"^\s{6}- join_path:\s*(\S+)", line):
            cube, prefix = m.group(1).split(".")[-1], False
        elif re.match(r"^\s{8}prefix:\s*true\s*$", line):
            prefix = True
        elif m := re.match(r"^\s{10}-\s+(?:name:\s*)?([a-z0-9_]+)\s*$", line):
            out.append(
                (m.group(1), f"{cube}_{m.group(1)}" if prefix and cube else m.group(1))
            )
    return out


def members_named(notes):
    m = re.search(
        r"Where it lives:\s*(.*?)(?:\n\s*(?:Regions|Was|Needs|Use):|\n\s*https?://|$)",
        notes or "",
        re.S,
    )
    # Some shipped rows name their member only in the Status line ("Status: cube-covered
    # (shipped: pct_tier_1_2 on ..._view)"), with no "Where it lives:" line or one that says
    # "same as above". Read it only when it says cube-covered: a mart-ready Status line
    # names the inputs the row still needs built, not a shipped member.
    status = re.search(r"Status:\s*cube-covered([^\n]*)", notes or "")
    text = " ".join(x.group(1) for x in (m, status) if x)
    toks = set(
        re.findall(
            r"\b([a-z][a-z0-9_]*\.[a-z][a-z0-9_]+|[a-z][a-z0-9]+(?:_[a-z0-9]+)+)\b",
            text,
        )
    )
    return {
        x
        for x in toks
        if not TABLE.match(x.split(".")[-1])
        and not x.startswith(("int_", "stg_", "rpt_", "base_"))
    }


def served_fingerprint(listing):
    """The sha1 of the mode, object id and path of each file the Cube server reads in `listing`, the output of
    `git ls-tree -r -z --full-tree <commit> -- src/cube/`, one line each, sorted; empty when it holds none."""
    lines = []
    for record in listing.split("\0"):
        if not record:
            continue
        meta, path = record.split("\t", 1)
        mode, _, oid = meta.split(" ")
        inner = path.removeprefix(f"{CUBE_DIR}/")
        name = inner.rsplit("/", 1)[-1]
        if (
            path.startswith(f"{CUBE_DIR}/")
            and not inner.startswith(UNSERVED_DIRS)
            and (
                inner.startswith(MODEL_DIR)
                or not any(fnmatch.fnmatchcase(name, p) for p in UNSERVED_NAMES)
            )
        ):
            lines.append(f"{mode} {oid} {path}")
    if not lines:
        return ""
    return hashlib.sha1(
        "\n".join(sorted(lines)).encode(), usedforsecurity=False
    ).hexdigest()


def main_cube_tree():
    """The fingerprint of what the Cube server reads in origin/main's `src/cube`, as the validator records it in
    `cube_source.tree`; exits with the git error when it cannot be read."""
    return served_fingerprint(
        git(
            "ls-tree",
            "-r",
            "-z",
            "--full-tree",
            "origin/main",
            "--",
            f"{CUBE_DIR}/",
            check=True,
        )
    )


def shipped_from_members(path, *, main_tree=None):
    """(member names on views in production, every Cube member part), from the validator's members.json.

    Counts what the origin/main read counts. A `prefix: true` join lists only `<view>.<cube>_<member>`, and notes
    may name the cube's own `<cube>.<member>`, so that counts too when the cube's entries list it. A measure Cube
    could not compile sits under `skipped`, not `members`; on a view it is still shipped.
    Exits naming the file when it is missing, unreadable or lists no view member: an empty set would untick every
    done row. Exits too unless its `cube_host` is PRODUCTION_CUBE_HOST, or it is from a local Cube the validator started
    from main's Cube source (`cube_source`) and that source's tree is still `main_tree()`, origin/main's
    `src/cube`; any other local Cube's members are not live. `main_tree` is called only for a non-production file.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = data["members"]
        views = [m["name"] for m in entries if m.get("view") is True]
        on_view = {n.split(".", 1)[0] for n in views}
        skipped = [x["name"] for x in data.get("skipped") or []]
        cubes = {}  # cube -> its own member parts
        for m in entries:
            if m.get("view") is not True:
                owner, _, part = m["name"].partition(".")
                cubes.setdefault(owner, set()).add(part)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        sys.exit(f"Cannot read members file {path} ({e}): stopping before any change.")
    host = data.get("cube_host")
    if not host:
        sys.exit(
            f"Members file {path} records no Cube host, so it may not be production's: "
            "rerun `members` against production Cube, or with --local-main. "
            "Stopping before any change."
        )
    if host != PRODUCTION_CUBE_HOST:
        source = data.get("cube_source")
        if not (isinstance(source, dict) and main_tree):
            sys.exit(
                f"Members file {path} was written from Cube at {host}, not production "
                f"({PRODUCTION_CUBE_HOST}): rerun `members` against production Cube, "
                "or with --local-main. Stopping before any change."
            )
        if source.get("tree") != main_tree():
            sys.exit(
                f"Members file {path} was written from a local Cube serving main, but "
                "src/cube changed on origin/main since: rerun `members` with --local-main. "
                "Stopping before any change."
            )
    if not views:
        sys.exit(
            f"Members file {path} lists no view members: stopping before any change."
        )
    shipped = set()
    for name in views + [n for n in skipped if n.split(".", 1)[0] in on_view]:
        part = name.split(".", 1)[-1]
        shipped |= {name, part}
        for c, parts in cubes.items():
            if part.startswith(f"{c}_") and (rest := part[len(c) + 1 :]) in parts:
                shipped |= {rest, f"{c}.{rest}"}
    known = {member(m["name"]) for m in entries} | {member(n) for n in skipped}
    return shipped, known


def member(x):
    """Notes name members by cube or by view; compare the member part."""
    return x.split(".")[-1]


def used_by_gids(notes):
    """The dashboard gids a `Used by:` line links: each Asana task link carries its gid."""
    m = USED_BY.search(notes or "")
    return set(TASK_GID.findall(m.group(1))) if m else set()


def read_verdicts(files):
    """(per dashboard gid {member part: {view: verdict}}, keys of files naming no dashboard, unreadable files,
    keys of stale files, [(key, dashboard gid)] of files naming one, per dashboard gid the files whose published
    sheets are not all covered).

    `files` is `(path, text)` of each verdicts file. A member is filed under its part (`member`) and the view its
    verdict names; across files on one dashboard a `fail` wins. A file marked `"stale": true` (`compare` ran since
    its sort, so its verdicts may not hold) counts each of its members as `fail` until `sort` writes it again. A
    file whose `sheets` is missing or null, or lists `not_covered` sheets, is listed as `<key>: not checked` or
    `<key>: N sheets not covered`.
    """
    by_dash, unlinked, malformed, stale, named, uncovered = {}, [], [], [], [], {}
    for path, text in files:
        try:
            data = json.loads(text)
            found = [
                (n.rpartition(".")[0] or data.get("view"), member(n), v["verdict"])
                for n, v in data["members"].items()
            ]
            if bad := sorted({v for *_, v in found} - {"pass", "fail"}):
                raise ValueError(f"verdicts must be pass or fail, not {bad}")
            is_stale = data.get("stale", False)
            if not isinstance(is_stale, bool):
                raise ValueError(f"stale must be true or false, not {is_stale!r}")
            sheets = data.get("sheets")
            if sheets is not None and not (
                isinstance(sheets, dict) and isinstance(sheets.get("not_covered"), list)
            ):
                raise ValueError(
                    f"sheets must be null or hold a not_covered list, not {sheets!r}"
                )
            dash = data.get("asana_dashboard")
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            malformed.append(f"{path} ({e})")
            continue
        key = data.get("key") or os.path.basename(path).removesuffix(".json")
        if not dash:
            unlinked.append(key)
            continue
        named.append((key, str(dash)))
        if is_stale:
            stale.append(key)
        if sheets is None:
            uncovered.setdefault(str(dash), []).append(f"{key}: not checked")
        elif sheets["not_covered"]:
            uncovered.setdefault(str(dash), []).append(
                f"{key}: {len(sheets['not_covered'])} sheets not covered"
            )
        got = by_dash.setdefault(str(dash), {})
        for view, m, verdict in found:
            views = got.setdefault(m, {})
            if views.get(view) != "fail":
                views[view] = "fail" if is_stale else verdict
    return by_dash, unlinked, malformed, stale, named, uncovered


def verdict_files_on_main():
    """(path, text) of each verdicts file committed directly under VERDICTS_PATH on origin/main."""
    paths = git("ls-tree", "-r", "--name-only", "origin/main", VERDICTS_PATH).split()
    return [
        (p, git("show", f"origin/main:{p}"))
        for p in paths
        if os.path.dirname(p) == VERDICTS_PATH and p.endswith(".json")
    ]


def want_validated(names, dashboards, by_dash, uncovered=None):
    """(whether the row is validated, [(dashboard gid, its failing members)]).

    A member named `<view>.<member>`, where the view is one the verdicts name, takes that view's verdict only; a
    bare name, or one naming a cube, takes every view's verdict on its member part, and fails if any fails.
    Validated when one dashboard has a verdict for every member, none of its files has a sheet left uncovered
    (`uncovered`, from read_verdicts), and no dashboard has a `fail` for any.
    """
    views = {v for parts in by_dash.values() for got in parts.values() for v in got}

    def verdict(dashboard, name):
        prefix, _, part = name.rpartition(".")
        got = by_dash.get(dashboard, {}).get(part, {})
        if prefix in views:
            return got.get(prefix)
        if not got:
            return None
        return "fail" if "fail" in got.values() else "pass"

    fails = []
    for d in sorted(dashboards):
        if bad := sorted(n for n in names if verdict(d, n) == "fail"):
            fails.append((d, bad))
    covered = any(
        d not in (uncovered or {}) and all(verdict(d, n) for n in names)
        for d in dashboards
    )
    return covered and not fails, fails


# ---------------------------------------------------------------- Asana and git
def connect(token):
    """Open the Asana session that call() and get_all() use."""
    global s
    import requests

    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}"})


def call(method, path, data=None, params=None):
    if s is None:
        raise RuntimeError("main() opens the session before any call")
    for attempt in range(6):
        r = s.request(
            method,
            API + path,
            json={"data": data} if data is not None else None,
            params=params,
        )
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(int(r.headers.get("Retry-After", 2**attempt)))
            continue
        if r.status_code >= 400:
            sys.exit(f"{method} {path} -> {r.status_code}: {r.text[:400]}")
        return r.json()
    sys.exit(f"{method} {path}: gave up after retries")


def get_all(path, params):
    out, offset = [], None
    while True:
        p = dict(params, limit=100, **({"offset": offset} if offset else {}))
        r = call("GET", path, params=p)
        out += r.get("data", [])
        offset = (r.get("next_page") or {}).get("offset")
        if not offset:
            return out


def write(desc, method, path, data):
    changes.append(desc)
    print(("  " if APPLY else "  would: ") + desc)
    if APPLY:
        call(method, path, data)
        time.sleep(0.1)


def git(*args, check=False):
    """A git command's stdout; with `check`, exit on failure instead of reading stale refs."""
    # trunk-ignore(bandit/B603,bandit/B607): hardcoded git command, no user input
    done = subprocess.run(
        ["git", "-C", REPO, *args], capture_output=True, text=True, check=False
    )
    if check and done.returncode:
        sys.exit(
            f"git {' '.join(args)} failed ({done.stderr.strip() or done.returncode}): "
            "stopping before any change, so nothing is set from an old origin/main."
        )
    return done.stdout


def ensure_tag(name):
    """Create a missing tag on --apply; in preview, return a placeholder and say so."""
    if not APPLY:
        print(f"  would: create tag '{name}'")
        return f"new:{name}"
    # call() wraps the payload in {"data": ...} itself.
    return call("POST", "/tags", {"name": name, "workspace": WORKSPACE})["data"]["gid"]


# ---------------------------------------------------------------- one row
def sync_row(r, kind, parent=None, parent_blockers=(), dashboard=None):
    """Steps 2-6 for one measure row or one dimension row.

    A row under a PR task (parent given) takes its status from that parent while it has no
    stage blockers left; a row still linked to table stages keeps the stage rule. `dashboard` is the
    dashboard task the row sits under, None for a table-task row.
    """
    notes = r.get("notes") or ""
    rid, name = r["gid"], f"[{kind}] {r['name'][:64]}"
    have = {t["gid"] for t in r.get("tags", [])}
    # 4. the row's own kind tag
    if kind == "measure" and DUP_MEASURE_TAG in have:
        write(
            f"{name}: duplicate 'measure' tag -> project 'measure' tag",
            "POST",
            f"/tasks/{rid}/removeTag",
            {"tag": DUP_MEASURE_TAG},
        )
    if kind_gid[kind] not in have:
        write(
            f"{name}: add '{kind}' tag",
            "POST",
            f"/tasks/{rid}/addTag",
            {"tag": kind_gid[kind]},
        )
    deps = r.get("dependencies")
    if deps is None:
        deps = get_all(f"/tasks/{rid}/dependencies", {"opt_fields": "name"})
    blockers = [stage_map[d["gid"]] for d in deps if d["gid"] in stage_map]
    open_blockers = [b for b in blockers if not b.get("completed")]
    done = r["completed"]
    cube_named = {
        x for x in members_named(notes) if member(x) in cube_members
    }  # only real Cube measure/dimension names
    on_main = bool(cube_named) and all(member(x) in shipped for x in cube_named)
    live = on_main and not open_blockers
    gone = sorted(x for x in cube_named if member(x) not in shipped)
    missing = (
        f"not {WHERE}: {', '.join(gone)}"
        if gone
        else f"its notes name no member Cube defines {WHERE}"
    )
    # 2. done means it is live in Cube
    if live and not done:
        write(
            f"{name}: live in Cube -> tick done",
            "PUT",
            f"/tasks/{rid}",
            {"completed": True},
        )
        report_ticked.append(f"{name} ({rid})")
    elif done and not live:
        why = []
        if open_blockers:
            why.append(
                f"open blocker: {'; '.join(b['name'][:60] for b in open_blockers)}"
            )
        if not on_main:
            why.append(missing)
        write(
            f"{name}: {'; '.join(why)} -> untick",
            "PUT",
            f"/tasks/{rid}",
            {"completed": False},
        )
        report_untick.append(f"{name} ({rid}): {'; '.join(why)}")
    if on_main and open_blockers:
        report_blocked_on_main.append(
            f"{name} ({rid}): {'; '.join(b['name'][:60] for b in open_blockers)}"
        )
    if blockers and not open_blockers and not on_main:
        report_unverified.append(
            f"{name} ({rid}): blockers done, but Cube member(s) not found {WHERE}: {', '.join(sorted(cube_named)) or 'none named'}"
        )
    if parent is not None and not live:
        # what the analyst closes out next: the members still missing, else the open blocker
        why = (
            f"open blocker: {'; '.join(b['name'][:60] for b in open_blockers)}"
            if on_main
            else f"missing {', '.join(gone)}"
            if gone
            else missing
        )
        report_not_live.append(f"{name} ({rid}) under {parent['name'][:60]}: {why}")
    # 3. status tag: what an open row still needs; a blocker outranks the notes' `Needs:` line
    needs = NEEDS.search(notes)
    if parent is not None and not blockers:
        want = want_status_pr(
            live=live, parent=parent, parent_blockers=list(parent_blockers)
        )
    else:
        want = want_status(
            live=live,
            stage_blockers=blockers,
            needs_line=needs.group(1) if needs else None,
        )
    for n in STATUS:
        if n != want and status_gid[n] in have:
            write(
                f"{name}: remove '{n}'",
                "POST",
                f"/tasks/{rid}/removeTag",
                {"tag": status_gid[n]},
            )
    if want and status_gid[want] not in have:
        write(
            f"{name}: add '{want}'",
            "POST",
            f"/tasks/{rid}/addTag",
            {"tag": status_gid[want]},
        )
    # 5. validated: Cube matches every dashboard the row serves
    if verdicts is not None and cube_named:
        dashboards = used_by_gids(notes) | ({dashboard} if dashboard else set())
        ok, fails = want_validated(cube_named, dashboards, verdicts, verdicts_uncovered)
        if ok and validated_gid not in have:
            write(
                f"{name}: add '{VALIDATED}'",
                "POST",
                f"/tasks/{rid}/addTag",
                {"tag": validated_gid},
            )
        elif not ok and validated_gid in have:
            write(
                f"{name}: remove '{VALIDATED}'",
                "POST",
                f"/tasks/{rid}/removeTag",
                {"tag": validated_gid},
            )
        if fails:
            report_not_validated.append(
                f"{name} ({rid}): "
                + "; ".join(f"{d}: {', '.join(ms)}" for d, ms in fails)
            )
        if ok and not live:
            report_validated_open.append(f"{name} ({rid})")
    # 6. tags no rule sets
    for gid in sorted(have & old_gid.keys()):
        write(
            f"{name}: remove old tag '{old_gid[gid]}'",
            "POST",
            f"/tasks/{rid}/removeTag",
            {"tag": gid},
        )


# ---------------------------------------------------------------- the run
def main(argv):
    global APPLY, ONLY, WHERE, verdicts, validated_gid, verdicts_uncovered

    APPLY = "--apply" in argv
    # a flag left last would read as absent and widen the run to every dashboard
    if argv[-1:] == ["--only"]:
        sys.exit("--only needs the dashboard task's gid.")
    if argv[-1:] == ["--section"]:
        sys.exit("--section needs the project section's name.")
    ONLY = argv[argv.index("--only") + 1] if "--only" in argv[:-1] else None
    section_name = (
        argv[argv.index("--section") + 1] if "--section" in argv[:-1] else None
    )
    if ONLY and section_name:
        sys.exit("Pass --only or --section, not both.")
    if argv[-1:] == ["--members"]:
        sys.exit("--members needs the path of the members.json to read.")
    members_path = (
        Path(argv[argv.index("--members") + 1]) if "--members" in argv else None
    )
    if "--verdicts" in argv:
        sys.exit(
            f"--verdicts is gone: the verdicts are read from {VERDICTS_PATH} on origin/main, where the validator's "
            "verdict files count once merged."
        )

    token = (os.environ.get("ASANA_PAT") or "").strip()
    if not token:
        sys.exit("Set ASANA_PAT first: read -rs ASANA_PAT && export ASANA_PAT")
    connect(token)

    # every mode reads the verdicts on origin/main (step 5)
    git("fetch", "origin", "main", "-q", check=True)

    # ------------------------------------------------------------ shipped Cube members on main, or in production with --members
    if members_path:
        WHERE = "in production"
        on_views, known = shipped_from_members(members_path, main_tree=main_cube_tree)
        shipped.update(on_views)
        cube_members.update(known)
        print(
            f"Cube members on views (production, {members_path}): {len([x for x in shipped if '.' in x])}"
        )
    else:
        views = git(
            "ls-tree", "-r", "--name-only", "origin/main", "src/cube/model/views"
        ).split()
        exposed = set()
        for v in views:
            if v.endswith(".yml"):
                y = git("show", f"origin/main:{v}")
                vname = os.path.basename(v)[:-4]
                for raw, name in view_includes(y):
                    shipped.update({raw, f"{vname}.{raw}", name, f"{vname}.{name}"})
                    exposed.add(name)
        if not shipped:
            # an empty read would untick every done row as "not on main"
            sys.exit(
                "Read no Cube view files on origin/main (src/cube/model/views): stopping before any change."
            )
        print(
            f"Cube members on public views (origin/main): {len([x for x in shipped if '.' in x])}"
        )
        # every measure / dimension name defined in any cube (public or not): a word only counts as a Cube member if it's here
        for c in git(
            "ls-tree", "-r", "--name-only", "origin/main", "src/cube/model/cubes"
        ).split():
            if c.endswith(".yml"):
                section = None
                for line in git("show", f"origin/main:{c}").splitlines():
                    if re.match(r"^\s{4}[a-z_]+:\s*$", line):
                        section = line.strip()[:-1]
                    m = re.match(r"^\s{6}-\s+name:\s*([a-z][a-z0-9_]*)\s*$", line)
                    if m and section in ("measures", "dimensions"):
                        cube_members.add(m.group(1))
        cube_members.update(
            exposed  # a prefixed view name (`locations_location_name`) is a member too
        )

    # ------------------------------------------------------------ tags by name
    tags = {}
    for t in get_all(f"/workspaces/{WORKSPACE}/tags", {"opt_fields": "name"}):
        tags.setdefault(t["name"], []).append(t["gid"])
    for name in STATUS + [DIMENSION]:
        gids = tags.get(name, [])
        if len(gids) > 1:
            print(f"note: {len(gids)} tags named {name!r}; using {gids[0]}")
        status_gid[name] = gids[0] if gids else ensure_tag(name)
    kind_gid.update({"measure": MEASURE_TAG, "dimension": status_gid.pop(DIMENSION)})
    # every workspace tag with an old name, duplicates included; never created
    old_gid.update({gid: name for name in OLD_TAGS for gid in tags.get(name, [])})

    # ------------------------------------------------------------ 5. the validator's verdicts
    (
        by_dash,
        verdicts_unlinked,
        verdicts_malformed,
        verdicts_stale,
        verdicts_named,
        verdicts_uncovered,
    ) = read_verdicts(verdict_files_on_main())
    if by_dash:
        verdicts = by_dash
        validated_gid = (tags.get(VALIDATED) or [None])[0] or ensure_tag(VALIDATED)
        print(f"Verdicts ({VERDICTS_PATH} on origin/main): {len(by_dash)} dashboard(s)")
    else:
        print(
            f"Verdicts: no verdict file names a dashboard in {VERDICTS_PATH} on origin/main; "
            f"'{VALIDATED}' tags are left as they are."
        )

    # ------------------------------------------------------------ dashboards
    top = get_all(
        f"/projects/{PROJECT}/tasks",
        {"opt_fields": "name,tags.name,memberships.section.name"},
    )
    dashboards = dashboard_gids(top)
    if ONLY and ONLY not in dashboards:
        sys.exit(f"--only {ONLY} is not a task tagged '{DASHBOARD_TAG}'.")
    # the dashboards this run covers: None means every dashboard
    scope = (
        {ONLY}
        if ONLY
        else set(dashboards_in_section(top, section_name))
        if section_name
        else None
    )
    if scope == set():
        sys.exit(f"--section {section_name!r} holds no task tagged '{DASHBOARD_TAG}'.")

    # ------------------------------------------------------------ 1. chain stages inside table tasks
    print("\n1. Stage chains")
    table_tasks = [t for t in top if TABLE.match(t["name"])]
    dim_rows = []  # table-task subtasks whose notes carry a `Used by:` line
    for t in table_tasks:
        subs = get_all(f"/tasks/{t['gid']}/subtasks", {"opt_fields": FIELDS})
        for x in subs:
            kind = next(
                (k for k in ("mart", "cube", "view") if x["name"].startswith(k + ":")),
                "addition",
            )
            stage_map[x["gid"]] = {
                "kind": kind,
                "completed": x["completed"],
                "name": x["name"],
            }
            used_by = USED_BY.search(x.get("notes") or "")
            if kind == "addition" and used_by:
                # the line holds Asana links to dashboards; a task link carries its gid
                x["used_by"] = set(TASK_GID.findall(used_by.group(1)))
                dim_rows.append(x)
        stage = {
            k: [x for x in subs if x["name"].startswith(k + ":")]
            for k in ("mart", "cube", "view")
        }
        for upstream, downstream in (("mart", "cube"), ("cube", "view")):
            for d in stage[downstream]:
                have = {x["gid"] for x in d.get("dependencies", [])}
                need = [u["gid"] for u in stage[upstream] if u["gid"] not in have]
                if need and scope is None:
                    write(
                        f"{t['name']}: '{upstream}' blocks '{d['name']}'",
                        "POST",
                        f"/tasks/{d['gid']}/addDependencies",
                        {"dependencies": need},
                    )

    # ------------------------------------------------------------ 2-5. measure and dimension rows
    print("\n2-6. Measure and dimension rows")
    plans = []  # (dashboard gid, [(row, kind, parent or None)])
    for dash in dashboards:
        if scope is not None and dash not in scope:
            continue
        tree = {}

        def fetch(gid, tree=tree):
            tree[gid] = get_all(
                f"/tasks/{gid}/subtasks", {"opt_fields": ROWF + ",num_subtasks"}
            )
            for c in tree[gid]:
                if c.get("num_subtasks") and not (
                    TABLE.match(c["name"]) or row_kind(c)
                ):
                    fetch(c["gid"], tree)

        fetch(dash)
        children = tree[dash]
        nested, untagged = rows_under({"gid": dash}, tree)
        report_untagged.extend(
            f"{c['name'][:60]} ({c['gid']}) under {pr['name'][:60]}"
            for c, pr in untagged
        )
        # an untagged row below the top level is there by its `Used by:` line: a dimension
        direct = direct_rows(children)
        seen = {r["gid"] for r, _ in direct}
        plan = [
            (r, row_kind(r) or "dimension", parent)
            for r, parent in nested
            if parent is not None
        ]
        plan += [(r, kind, None) for r, kind in direct]
        # no work item above the row (under the build task, a validate task or a holder): it takes its `Needs:` line
        plan += [
            (r, row_kind(r) or "dimension", None)
            for r, parent in nested
            if parent is None and r["gid"] not in seen
        ]
        plans.append((dash, plan))
    only_dim_rows = [r for r in dim_rows if scope is None or scope & r["used_by"]]

    for dash, plan in plans:
        blockers_of = {}
        for r, kind, parent in plan:
            if parent is None:
                sync_row(r, kind, dashboard=dash)
                continue
            if parent["gid"] not in blockers_of:
                blockers_of[parent["gid"]] = get_all(
                    f"/tasks/{parent['gid']}/dependencies",
                    {"opt_fields": "name,completed"},
                )
            sync_row(r, kind, parent, blockers_of[parent["gid"]], dash)

    for r in only_dim_rows:
        # a table-task row keeps its own kind tag; an untagged one is a dimension
        sync_row(r, row_kind(r) or "dimension")
    report_unknown_verdicts = sorted(
        f"{key}: {gid}" for key, gid in verdicts_named if gid not in dashboards
    )
    report_unknown_used_by = sorted(
        f"{r['name'][:60]} ({r['gid']}): {g}"
        for r in dim_rows
        for g in r["used_by"]
        if g not in dashboards
    )

    print(f"\n{'Applied' if APPLY else 'Would apply'} {len(changes)} change(s).")
    if report_ticked:
        print(f"\nTicked: live in Cube ({len(report_ticked)}):")
        print("\n".join("  " + x for x in report_ticked))
    if report_untick:
        print(
            f"\nUnticked: done rows that are not live in Cube ({len(report_untick)}):"
        )
        print("\n".join("  " + x for x in report_untick))
    if report_blocked_on_main:
        print(
            "\nMembers on main but a blocker is open (a cut's blocker belongs on its dimension row; close a shipped stage):"
        )
        print("\n".join("  " + x for x in report_blocked_on_main))
    if report_unknown_used_by:
        print(f"\n`Used by:` names a task that is not tagged '{DASHBOARD_TAG}':")
        print("\n".join("  " + x for x in report_unknown_used_by))
    if report_unverified:
        print(f"\nBlockers done but not verified {WHERE} (left open):")
        print("\n".join("  " + x for x in report_unverified))
    if report_not_live:
        print(
            f"\nNot live yet under a PR task (the members each row misses {WHERE}) ({len(report_not_live)}):"
        )
        print("\n".join("  " + x for x in report_not_live))
    if report_untagged:
        print(
            f"\nTasks under a PR with no measure or dimension tag (tag each row, or it drops off the status page) ({len(report_untagged)}):"
        )
        print("\n".join("  " + x for x in report_untagged))
    if report_not_validated:
        print(
            f"\nNot validated: Cube differs from a dashboard the row serves (dashboard: failing members) ({len(report_not_validated)}):"
        )
        print("\n".join("  " + x for x in report_not_validated))
    if gaps := {
        d: u for d, u in verdicts_uncovered.items() if d in (scope or dashboards)
    }:
        print(
            f"\nNot validated: a dashboard's published sheets are not all covered (dashboard: files) ({len(gaps)}):"
        )
        print("\n".join(f"  {d}: {', '.join(u)}" for d, u in sorted(gaps.items())))
    if report_validated_open:
        print(
            f"\nValidated but not done: check the members are live {WHERE} ({len(report_validated_open)}):"
        )
        print("\n".join("  " + x for x in report_validated_open))
    if verdicts_unlinked:
        print(
            "\nVerdict files with no asana_dashboard (add it to the validation file to count them):"
        )
        print("\n".join("  " + x for x in verdicts_unlinked))
    if report_unknown_verdicts:
        print(
            f"\nVerdict files whose asana_dashboard is not a task tagged '{DASHBOARD_TAG}' (fix it in the validation file):"
        )
        print("\n".join("  " + x for x in report_unknown_verdicts))
    if verdicts_stale:
        print(
            "\nStale verdict files: compared since the sort, so every member counts as a fail (run `sort` and merge):"
        )
        print("\n".join("  " + x for x in verdicts_stale))
    if verdicts_malformed:
        print("\nUnreadable verdict files (skipped):")
        print("\n".join("  " + x for x in verdicts_malformed))
    if not APPLY:
        print("\nPreview only. Re-run with --apply to make these changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
