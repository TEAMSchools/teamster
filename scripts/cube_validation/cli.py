"""Command line: `uv run python -m scripts.cube_validation <command> ...`.

Commands: `find-field`, `read-sheet`, `rebuild-sheet`, `compare`, `sort`,
`validate` (on one Cube: re-key formula decisions whose reading changed,
`compare`, `reapply` when the decisions changed, list the published sheets
no comparison covers, `sort` unless the saved sort still fits, then report
whether Cube Cloud serves the model a `--local-main` run validated),
`explain`, `decide`, `reapply`, `ask-owner`, `record-answers`,
`describe`, `members`, `inventory-workbook`, `inventory`. Exit codes: 0 done,
1 refused (the message says why), 2 usage error. This module parses
arguments and builds the clients; the command modules (`compare`, `results`,
`rebuild`, `review`) and their shared core, `pipeline`, do the work. Tests
replace `make_warehouse`, `make_cube`, `tableau_session`, `utcnow` and
`cache_root`.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import dataclasses
import json
import os
import sys
import tempfile
import urllib.parse

# trunk-ignore(bandit/B405): only ParseError is used; the workbook is parsed in builder
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path

import tableauserverclient as TSC
import yaml

from . import (
    answers,
    builder,
    compare,
    decisions,
    describe,
    explain,
    find_field,
    local_main,
    pipeline,
    read_sheet,
    rebuild,
    report,
    results,
    review,
    sheet_coverage,
    sort,
    tableau,
    trace,
    validate,
    verdicts,
)
from .bq import CostCapError, ViewHistoryError, Warehouse
from .config import (
    ConfigError,
    ViewConfig,
    load_view_config,
    replace_text,
    with_fact_dataset,
    write_decision,
)
from .cube_client import Cube, CubeError, CubeRefusal
from .moment import MomentError, utcnow

EXPOSURES = (
    Path(__file__).resolve().parents[2] / "src/dbt/kipptaf/models/exposures/tableau.yml"
)
URL_VAR = "CUBE_REST_URL"
# trunk-ignore(bandit/B105): environment variable name, not a value
SECRET_VAR = "CUBE_API_SECRET"
EMAIL_VAR = "CUBE_VALIDATION_EMAIL"
# Points every command at another cache, such as a copy of a run to rework.
CACHE_VAR = "CUBE_VALIDATION_CACHE"
# Every run on this machine shares 1 daily BigQuery cap (UTC day).
DAILY_MAX_USD = 3.0
# Commands renamed to plain words; `main` refuses an old name with its new one.
OLD_COMMANDS: dict[str, str] = {
    "discover": "find-field",
    "preflight": "read-sheet",
    "prove": "rebuild-sheet",
    "run": "compare",
    "triage": "sort",
    "add-decisions": "decide",
    "review": "ask-owner",
}
OLD_FLAGS: dict[str, str] = {"--no-proofs": "--no-explanations"}

# Errors that mean "stopped on purpose or by a check". Anything else is a bug
# and keeps its traceback; no message here carries a secret.
REFUSALS = (
    pipeline.Refusal,
    ConfigError,
    CostCapError,
    ViewHistoryError,
    MomentError,
    CubeRefusal,
    CubeError,
    tableau.RefreshMovedError,
    answers.AnswerError,
)


def make_warehouse() -> Warehouse:
    """BigQuery through application default credentials."""
    return Warehouse()


def _warehouse(args: argparse.Namespace) -> Warehouse:
    """A warehouse that shares its view cache and daily spend with other runs."""
    wh = make_warehouse()
    # One day's ledger per machine, wherever the cache is.
    wh.configure_local(cache_root(), args.max_usd_per_day, ledger_dir=report.CACHE_ROOT)
    return wh


def make_cube(base_url: str, secret: str, email: str) -> Cube:
    return Cube(base_url, secret, email)


@contextlib.contextmanager
def tableau_session() -> Iterator[tableau.Tableau]:
    """Sign in with the PAT in the environment and sign out afterwards.

    Raises:
        pipeline.Refusal: A sign-in variable is unset, or Tableau refused the
            token. The message names variables, never their values.
    """
    missing = [name for name in tableau.ENV_VARS if not os.environ.get(name)]
    if missing:
        raise pipeline.Refusal(f"set {', '.join(missing)} to sign in to Tableau")
    try:
        server = tableau.sign_in_from_env()
    except TSC.ServerResponseError as exc:
        raise pipeline.Refusal(
            f"Tableau refused the sign-in: {exc.code} {exc.summary}"
        ) from exc
    tbl = tableau.Tableau(server, sign_in=tableau.sign_in_from_env)
    try:
        yield tbl
    finally:
        if problem := tbl.sign_out():
            print(f"warning: Tableau sign-out failed: {problem}", file=sys.stderr)


def cache_root() -> Path:
    """The local cache: `CUBE_VALIDATION_CACHE` when set, else `report.CACHE_ROOT`."""
    return Path(os.environ.get(CACHE_VAR) or report.CACHE_ROOT)


def _email(args: argparse.Namespace) -> str:
    """The email Cube tokens are signed for, or a refusal naming where to set it."""
    email = getattr(args, "email", None) or os.environ.get(EMAIL_VAR)
    if not email:
        raise pipeline.Refusal(
            f"pass --email or set {EMAIL_VAR} to a network-grant email"
        )
    return email


def _cube(args: argparse.Namespace) -> Cube:
    """Build the Cube client, refusing with the variable a value is missing from."""
    url = os.environ.get(URL_VAR)
    if not url:
        raise pipeline.Refusal(f"set {URL_VAR} (it ends in /cubejs-api/v1)")
    secret = os.environ.get(SECRET_VAR)
    if not secret:
        raise pipeline.Refusal(f"set {SECRET_VAR} to sign Cube tokens")
    return make_cube(url, secret, _email(args))


def _host(url: str) -> str:
    """The host and port of `url`, without any userinfo."""
    parts = urllib.parse.urlparse(url)
    host = parts.hostname or ""

    return f"{host}:{parts.port}" if parts.port else host


def _cube_host() -> str:
    """The host and port of `CUBE_REST_URL`, without any userinfo."""
    return _host(os.environ.get(URL_VAR, ""))


@contextlib.contextmanager
def _local_main_session(
    args: argparse.Namespace,
    known: dict[Path, str],
    check: Callable[[str | None], None],
) -> Iterator[tuple[Cube, str, dict | None]]:
    email = _email(args)
    # The validator's own repository; its worktrees share the main checkout's
    # refs, and `check_lockfile` and `export` find that checkout from here.
    repo = local_main.repo_root(Path(__file__).parent)
    # Fetch first, so the lockfile is checked against the commit exported.
    source = local_main.main_source(repo)
    # Main's fingerprint for this command's verdict checks: just fetched.
    known[repo] = source.tree
    # Before anything starts, so a refusal starts no server.
    check(source.tree)
    local_main.check_lockfile(repo)
    with (
        local_main.export(repo, source, cache_root()) as export_dir,
        local_main.serve(export_dir, source) as server,
    ):
        yield (
            make_cube(server.url, server.secret, email),
            _host(server.url),
            source.to_json(),
        )


def _cube_session(
    args: argparse.Namespace,
    known: dict[Path, str] | None = None,
    check: Callable[[str | None], None] | None = None,
) -> AbstractContextManager[tuple[Cube, str, dict | None]]:
    """The Cube client for the length of a block, its host for `cube_host`,
    and the source it serves for `cube_source`.

    Without `--local-main` it is the Cube that `CUBE_REST_URL` names, with no
    source. With it, a local server of `origin/main`'s `src/cube` runs for
    the block and stops after it, and `known`, the command's memo of main's
    fingerprint (`verdicts.main_tree_of`), takes the one its fetch read.
    `check` gets the tree the session will serve (None for a deployed Cube)
    before any server starts.

    Raises:
        pipeline.Refusal: A setting is missing, `check` refused, or the local
            server could not be started from `origin/main`.
    """
    known = {} if known is None else known
    check = check or (lambda tree: None)
    if getattr(args, "local_main", False):
        return _local_main_session(args, known, check)
    check(None)
    return contextlib.nullcontext((_cube(args), _cube_host(), None))


def _moment(value: str) -> datetime:
    try:
        return pipeline.utc(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.cube_validation",
        description="Validate Cube measures against dashboards.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def validation_file(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "view",
            type=Path,
            help="the validation file, src/cube/validation/<key>.yml",
        )

    def email(p: argparse.ArgumentParser) -> None:
        p.add_argument("--email", help=f"network-grant email; or set {EMAIL_VAR}")

    def local_main_flag(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--local-main",
            action="store_true",
            help="query a local Cube server of origin/main's src/cube instead of "
            f"{URL_VAR}",
        )

    def max_usd(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--max-usd",
            type=float,
            default=5.0,
            help="BigQuery cap (per step on `validate`)",
        )
        p.add_argument(
            "--max-usd-per-day",
            type=float,
            default=DAILY_MAX_USD,
            help="BigQuery cap across every run today (UTC)",
        )

    p = sub.add_parser("find-field", help="rank workbook fields against a measure")
    validation_file(p)
    email(p)
    local_main_flag(p)
    p.add_argument("--measure", required=True, help="Cube measure short name")
    source = p.add_mutually_exclusive_group()
    source.add_argument(
        "--exposure", action="append", default=[], help="limit to an exposure name"
    )
    source.add_argument(
        "--twb",
        type=Path,
        help="read this local .twb instead of downloading; no Tableau sign-in",
    )
    p.add_argument(
        "--caption", help="the dashboard's name for the measure; ranks first"
    )
    shown = p.add_mutually_exclusive_group()
    shown.add_argument("--limit", type=int, default=5, help="candidates to print")
    shown.add_argument("--all", action="store_true", help="print every candidate")

    def fact_dataset(p: argparse.ArgumentParser) -> None:
        # `decide`, `reapply`, `ask-owner` and `record-answers` take neither
        # flag, so they read production's run; they refuse when the view's
        # only run read another fact (`results.latest_run`).
        p.add_argument(
            "--fact-dataset",
            help="read the fact from this dataset instead of the validation "
            "file's: kipptaf_marts, or zz_<user>_kipptaf_marts for your dbt dev "
            "build",
        )
        p.add_argument(
            "--keep-also-fact",
            action="append",
            default=[],
            metavar="TABLE",
            help="with --fact-dataset, leave this also_facts table where the "
            "validation file reads it, for a dev build of 1 fact; repeatable",
        )

    p = sub.add_parser(
        "read-sheet", help="list what each sheet needs before rebuild-sheet, offline"
    )
    validation_file(p)
    p.add_argument(
        "--twb", type=Path, help="the local .twb to read (required); no Tableau sign-in"
    )
    p.add_argument(
        "--sheet",
        action="append",
        default=[],
        help="check this sheet instead of the comparisons' sheets; repeat it",
    )

    p = sub.add_parser(
        "rebuild-sheet",
        help="rebuild a sheet in SQL and match it to the sheet's export once",
    )
    validation_file(p)
    fact_dataset(p)
    p.add_argument(
        "--comparison",
        action="append",
        required=True,
        help="comparison id to rebuild; repeat it to rebuild several from one export",
    )
    p.add_argument(
        "--headers",
        action="store_true",
        help="print each cut's export headers and stop; nothing is queried or written",
    )
    max_usd(p)

    def compare_flags(p: argparse.ArgumentParser) -> None:
        validation_file(p)
        fact_dataset(p)
        p.add_argument(
            "--moment", type=_moment, help="ISO time; the build ending by it"
        )
        again = p.add_mutually_exclusive_group()
        again.add_argument(
            "--resume",
            action="store_true",
            help="finish an unfinished run stopped 24 hours to 7 days ago, at its "
            "moment",
        )
        again.add_argument(
            "--restart",
            action="store_true",
            help="drop an unfinished run's saved comparisons and start a new run",
        )
        which = p.add_mutually_exclusive_group()
        which.add_argument(
            "--comparison",
            dest="only",
            action="append",
            help="comparison id to compare; repeat it for several (default: the "
            "stale and the never-compared ones)",
        )
        which.add_argument(
            "--all",
            dest="every",
            action="store_true",
            help="compare every confirmed comparison, current or not",
        )
        email(p)
        local_main_flag(p)
        max_usd(p)

    p = sub.add_parser("compare", help="compare a view with Cube at one fact build")
    compare_flags(p)

    # Its flags pick what is compared; the sort is always full. For a trace,
    # no explanations or a narrowed sort, run `sort`.
    p = sub.add_parser(
        "validate",
        help="re-key, compare, apply the decisions and sort, on one Cube",
    )
    compare_flags(p)

    p = sub.add_parser("sort", help="sort each open item of a run into a pile")
    validation_file(p)
    fact_dataset(p)
    email(p)
    local_main_flag(p)
    max_usd(p)
    # Opt-in: on a real dashboard the trace takes most of an hour, and
    # explanations close the items without it (#6437).
    tracing = p.add_mutually_exclusive_group()
    tracing.add_argument(
        "--trace",
        action="store_true",
        help="trace the rows no explanation explains to the step that drops "
        "them (slow on a large view)",
    )
    # The default; still taken, so a command written before the trace was
    # opt-in runs unchanged.
    tracing.add_argument("--no-trace", action="store_true", help=argparse.SUPPRESS)
    p.add_argument(
        "--manifest",
        type=Path,
        default=trace.MANIFEST,
        help="with --trace: dbt manifest with compiled SQL for the tables the "
        "trace descends into",
    )
    p.add_argument(
        "--trace-max-minutes",
        type=float,
        default=trace.TRACE_MAX_MINUTES,
        help="with --trace: stop the trace after this long, keeping what it found",
    )
    p.add_argument(
        "--no-explanations",
        action="store_true",
        help="skip re-running the view's stored explanations (`explain`)",
    )
    p.add_argument(
        "--comparison",
        action="append",
        help="run and print only this comparison's explanations and items (repeatable)",
    )

    p = sub.add_parser(
        "explain",
        help="explain a comparison bucket's row groups with one classification query",
    )
    validation_file(p)
    fact_dataset(p)
    email(p)
    local_main_flag(p)
    max_usd(p)
    p.add_argument("--comparison", required=True, help="the comparison it explains")
    p.add_argument(
        "--bucket",
        required=True,
        choices=explain.EXPLAINABLE,
        help="the unmatched rows it classifies",
    )
    p.add_argument(
        "--sql",
        type=Path,
        help="the explanation's SQL; defaults to the stored one, to re-run an edit",
    )
    p.add_argument(
        "--cause",
        action="append",
        default=[],
        help="<bucket>=<side>:<plain words>, for every bucket the query returns",
    )
    p.add_argument(
        "--items",
        action="append",
        default=[],
        help="sorted item ids to report (comma-separated); all are explained",
    )

    p = sub.add_parser(
        "decide", help="write an approved batch of sorted items as decisions"
    )
    validation_file(p)
    p.add_argument(
        "approved",
        type=Path,
        help='JSON list of {"id", "call", "reason", "task", "item", "cause"}, or '
        '{"id", "comparison", "call": "deliberate", "reason"} to close every '
        "open row group of a comparison",
    )

    p = sub.add_parser(
        "reapply", help="apply the file's decisions to the saved run, offline"
    )
    validation_file(p)

    p = sub.add_parser(
        "record-answers", help="write a domain owner's approved answers as decisions"
    )
    p.add_argument("views", type=Path, nargs="+", help="validation files")
    p.add_argument(
        "--answers",
        type=Path,
        required=True,
        help="the approved answers, 1 fenced json block",
    )
    p.add_argument(
        "--yes", action="store_true", help="write; without it, only print the changes"
    )

    p = sub.add_parser(
        "ask-owner", help="print the owner-review comment for the validate issue"
    )
    p.add_argument("views", type=Path, nargs="+", help="validation files")
    p.add_argument("--domain", required=True, help="domain whose owner reviews")

    p = sub.add_parser(
        "describe", help="draft ai_context text for deliberate differences"
    )
    p.add_argument("views", type=Path, nargs="+", help="validation files")

    p = sub.add_parser("members", help="list Cube measures and the ones sharing SQL")
    email(p)
    local_main_flag(p)

    p = sub.add_parser(
        "inventory-workbook", help="list the fields each worksheet of a .twb uses"
    )
    p.add_argument("twb", type=Path, help="a downloaded .twb file")

    p = sub.add_parser(
        "inventory", help="join the gap catalog, workbook review and Asana per field"
    )
    p.add_argument("catalog", type=Path, help="the gap catalog markdown")
    p.add_argument("slug", help="the dashboard's slug in the catalog")
    p.add_argument("--review", type=Path, required=True, help="inventory-workbook JSON")
    p.add_argument("--asana", type=Path, required=True, help="JSON of field, status")
    return parser


def _load(path: Path) -> ViewConfig:
    if not path.is_file():
        raise pipeline.Refusal(f"{path}: no such validation file")
    return load_view_config(path)


def _configs(args: argparse.Namespace) -> tuple[ViewConfig, ViewConfig]:
    """The validation file as the command reads it, and as written."""
    own = cfg = _load(args.view)
    # Without the flag the file's `fact:` is used exactly as written.
    if getattr(args, "fact_dataset", None) is not None:
        cfg = with_fact_dataset(cfg, args.fact_dataset, args.keep_also_fact)
    return cfg, own


NOTHING_TO_SORT = (
    "Nothing to sort: the saved sort read the same run, explanations and Cube; "
    "run `sort` to force one."
)


def _validate(
    args: argparse.Namespace,
    cfg: ViewConfig,
    own: ViewConfig,
    known: dict[Path, str],
) -> int:
    """Re-key, compare, apply the decisions and sort `args.view` in one Cube
    session, so the sort reads the Cube the compare used.

    The second re-key runs only after a compare that made a run: only then
    can a result saved under the old reading be new. A re-key waits while
    the file's decisions differ from the run's (`validate.rekey_step`), so
    once the decisions are applied it runs again, and a re-key then is
    applied too. The sheet check (`sheet_coverage.coverage_step`) then saves
    the dashboard's published worksheets and prints those no comparison or
    `not_compared` entry covers; it never refuses. The sort runs after a
    compare that made a run, else when `validate.should_sort` says the saved
    one no longer fits; a skipped sort still rewrites the verdicts, which a
    sort that stopped or declined to write may have left stale. A step's
    refusal is printed as `refused at <step>: <why>` and ends the command; what
    earlier steps wrote is kept. Last, `validate.deployed_step` reports whether
    Cube Cloud compiles what the session's Cube did; it never refuses.

    Returns:
        0 when every step finished, 1 when one refused.
    """
    root = cache_root()
    with _cube_session(args, known) as session:
        cube, _, served = session
        tree = (served or {}).get("tree")

        dev_build_said = False

        def rekey(cfg: ViewConfig, own: ViewConfig) -> list[validate.Rekey]:
            nonlocal dev_build_said
            if not verdicts.from_production(cfg, own):
                # A dev build re-keys nothing; `rekey_step` says why, once.
                if dev_build_said:
                    return []
                dev_build_said = True
            wh = _warehouse(args)
            with wh.budget(args.max_usd):
                return validate.rekey_step(
                    args.view, cfg, own, cube=cube, wh=wh, cache_root=root, now=utcnow()
                )

        def apply_decisions() -> bool:
            """`_reapply` when the file's decisions differ from the run's."""
            cfg, _ = _configs(args)
            saved = results.saved_decisions_fingerprint(cfg, root)
            # With no saved run, the sort says why.
            if not saved or saved == decisions.decisions_fingerprint(cfg.decisions):
                return False
            print("== Decisions ==")
            _reapply(cfg, args.view, known=known)
            return True

        step = "re-key"
        try:
            print("== Re-key ==")
            rekey(cfg, own)
            step = "compare"
            print("== Compare ==")
            # The re-key may have rewritten the file's decisions.
            cfg, own = _configs(args)
            run = _compare_in(args, cfg, own, session, known)
            if run is not None:
                step = "re-key"
                rekey(cfg, own)
            step = "decisions"
            if apply_decisions():
                step = "re-key"
                cfg, own = _configs(args)
                if rekey(cfg, own):
                    step = "decisions"
                    apply_decisions()
            cfg, own = _configs(args)
            # coverage_step catches every error, so none reaches `refused at`.
            print("== Sheets ==")
            sheet_coverage.coverage_step(
                args.view,
                cfg,
                session=tableau_session,
                cache_root=root,
                now=utcnow,
            )
            step = "sort"
            print("== Sort ==")
            _sort_check(cfg, own)(tree)
            if run is not None or _sort_needed(cfg, args.view, session):
                _sort_in(
                    args,
                    cfg,
                    own,
                    session,
                    trace=False,
                    comparisons=None,
                    manifest=trace.MANIFEST,
                    trace_max_minutes=trace.TRACE_MAX_MINUTES,
                    explanations=True,
                )
            else:
                print(NOTHING_TO_SORT)
                # Offline: reads the saved run and sort, queries no Cube.
                verdicts.write(
                    cfg,
                    root,
                    args.view.parent,
                    own,
                    main_tree=verdicts.main_tree_of(args.view.parent, known),
                )
        except REFUSALS as exc:
            print(f"refused at {step}: {exc}", file=sys.stderr)
            return 1
        print("== Cube Cloud ==")
        validate.deployed_step(
            cfg,
            own,
            local_main=bool(getattr(args, "local_main", False)),
            local=cube,
            tree=tree or "",
            cloud=lambda: _cube(args),
            cloud_host=_cube_host,
            unset=[name for name in (URL_VAR, SECRET_VAR) if not os.environ.get(name)],
            warehouse=lambda: _warehouse(args),
            max_usd=args.max_usd,
            cache_root=root,
        )
    return 0


def _sort_reads(
    path: Path,
    cfg: ViewConfig,
    session: tuple[Cube, str, dict | None],
    *,
    explanations: bool = True,
) -> tuple[Path | None, dict]:
    """The explanations folder a sort of `path` re-runs (None without
    `explanations`) and the `sorted_on` it records, for `_sort_in` and
    `_sort_needed` alike: the inputs digest compares only when both build
    them the same."""
    _, host, served = session
    return (
        explain.explanations_dir(path, cfg.key) if explanations else None,
        {"cube_host": host, "tree": (served or {}).get("tree")},
    )


def _sort_needed(
    cfg: ViewConfig, path: Path, session: tuple[Cube, str, dict | None]
) -> bool:
    """`validate.should_sort` on the latest run; a run `results.latest_run`
    refuses is sorted, so the sort says why."""
    try:
        run, run_json = results.latest_run(cfg, cache_root())
    except pipeline.Refusal:
        return True
    explanations, sorted_on = _sort_reads(path, cfg, session)
    return validate.should_sort(
        cfg,
        run,
        run_json,
        base=path.parent,
        explanations=explanations,
        sorted_on=sorted_on,
    )


def _compare_in(
    args: argparse.Namespace,
    cfg: ViewConfig,
    own: ViewConfig,
    session: tuple[Cube, str, dict | None],
    known: dict[Path, str],
) -> report.RunResult | None:
    """Compare `cfg` against the Cube of an open `_cube_session`, then record
    the run's verdict as `verdicts.mark_compared` or a refusal note.

    Returns:
        The run, or None when `compare.compare` made none.
    """
    cube, host, source = session
    wh = _warehouse(args)
    # Tableau, for the workbook check before any query.
    with tableau_session() as tbl:
        run = compare.compare(
            cfg,
            wh=wh,
            cube=cube,
            now=utcnow(),
            requested=args.moment,
            max_usd=args.max_usd,
            cache_root=cache_root(),
            tbl=tbl,
            cube_host=host,
            cube_source=source,
            resume=args.resume,
            restart=args.restart,
            clock=utcnow,
            ticker=report.Ticker(utcnow, utcnow()),
            only=args.only,
            every=args.every,
        )
    if run is None:
        return None
    if not verdicts.from_production(cfg, own):
        verdicts.say_dev_build(cfg)
    elif why := verdicts.not_production(
        run, own, main_tree=verdicts.main_tree_of(args.view.parent, known)
    ):
        verdicts.say_not_production(cfg, why)
    else:
        # Its verdicts speak for the run before: failing until `sort`.
        verdicts.mark_compared(cfg, args.view.parent, run.moment)
    return run


def _sort_check(cfg: ViewConfig, own: ViewConfig) -> Callable[[str | None], None]:
    """The `check` for a sort's `_cube_session`: refuses a Cube tree other
    than the one the latest run was queried on."""
    # A sort of a run against main's Cube source on any other Cube
    # would leave a sort.json from that Cube, so it refuses before a
    # local server starts. A dev build's sort is not refused: it writes
    # no verdicts itself, but its sort.json lands beside the latest run
    # of `cfg.fact`, which may be a production run's
    # (`--keep-also-fact`). On a Cube that may not vouch for that run,
    # its `sorted_on` fails closed: later production writes refuse
    # (`verdicts.sorted_elsewhere`) until that run is sorted again, and
    # run.json and the kept formula checks stay as they are
    # (`verdicts.sort_may_keep`).
    sorting = None
    if verdicts.from_production(cfg, own):
        try:
            sorting, _ = results.latest_run(cfg, cache_root())
        except pipeline.Refusal:
            # `sort_run` refuses with the same reason.
            sorting = None

    def same_tree(tree: str | None) -> None:
        if sorting and sorting.cube_source and tree != sorting.cube_source["tree"]:
            raise pipeline.Refusal(
                f"{cfg.key}: {verdicts.SORT_ELSEWHERE}; nothing sorted"
            )

    return same_tree


def _sort_in(
    args: argparse.Namespace,
    cfg: ViewConfig,
    own: ViewConfig,
    session: tuple[Cube, str, dict | None],
    *,
    trace: bool,
    comparisons: list[str] | None,
    manifest: Path,
    trace_max_minutes: float,
    explanations: bool,
) -> None:
    """Sort `cfg`'s latest run against the Cube of an open `_cube_session`,
    then write its verdicts.

    `explanations` re-runs the stored explanations of `args.view`.
    """
    cube, _, served = session
    folder, sorted_on = _sort_reads(args.view, cfg, session, explanations=explanations)
    sort.sort_run(
        cfg,
        wh=_warehouse(args),
        cube=cube,
        max_usd=args.max_usd,
        cache_root=cache_root(),
        trace_rows=trace,
        manifest=manifest,
        trace_max_minutes=trace_max_minutes,
        explanations=folder,
        comparisons=comparisons,
        now=utcnow(),
        sorted_on=sorted_on,
    )
    verdicts.write(
        cfg,
        cache_root(),
        args.view.parent,
        own,
        queried_cube=True,
        served=served,
    )


def _dispatch(args: argparse.Namespace) -> int:
    # Main's served fingerprint, by repository, read at most once in this
    # command (`verdicts.main_tree_of`); never kept past it.
    known: dict[Path, str] = {}
    if args.command == "ask-owner":
        configs = [_load(v) for v in args.views]
        comments: list[str] = []
        drafts: list[str] = []
        print(
            review.ask_owner(
                configs,
                args.domain,
                cache_root(),
                now=utcnow(),
                view_files=args.views,
                comments=comments,
                json_file=review.review_file(args.views, configs, args.domain),
                drafts=drafts,
            )
        )
        if drafts:
            folder = cache_root() / configs[0].key
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "owner-subtasks.md"
            path.write_text("\n".join(drafts))
            # stderr, so the note never lands in the comment.
            print(f"Approval subtask drafts, 1 per question: {path}", file=sys.stderr)
        else:
            # An earlier run's drafts would pass for this run's.
            (cache_root() / configs[0].key / "owner-subtasks.md").unlink(
                missing_ok=True
            )
        if comments:
            folder = cache_root() / configs[0].key
            folder.mkdir(parents=True, exist_ok=True)
            paths = []
            for n, text in enumerate(comments, start=1):
                path = folder / f"review-comment-{n}.md"
                path.write_text(text + "\n")
                paths.append(str(path))
            # stderr, so the note never lands in the comment.
            print(
                "After posting the comment, post these as follow-up comments on "
                "the validate issue, in order: " + ", ".join(paths),
                file=sys.stderr,
            )
        return 0

    if args.command == "describe":
        print(describe.render([_load(v) for v in args.views]))
        return 0

    if args.command == "record-answers":
        return _record_answers(args.views, args.answers, args.yes, known=known)

    if args.command == "members":
        with _cube_session(args) as (cube, host, source):
            return _members(cube, source, cube_host=host)

    if args.command == "inventory-workbook":
        return _inventory_workbook(args.twb)

    if args.command == "inventory":
        return _inventory(args.catalog, args.slug, args.review, args.asana)

    cfg, own = _configs(args)

    if args.command == "validate":
        return _validate(args, cfg, own, known)

    if args.command == "compare":
        with _cube_session(args, known) as session:
            _compare_in(args, cfg, own, session, known)
        return 0

    if args.command == "sort":
        with _cube_session(args, known, _sort_check(cfg, own)) as session:
            _sort_in(
                args,
                cfg,
                own,
                session,
                trace=args.trace,
                comparisons=args.comparison,
                manifest=args.manifest,
                trace_max_minutes=args.trace_max_minutes,
                explanations=not args.no_explanations,
            )
        return 0

    if args.command == "explain":
        with _cube_session(args) as (cube, _, _):
            return explain.explain(
                cfg,
                args.view,
                wh=_warehouse(args),
                cube=cube,
                max_usd=args.max_usd,
                cache_root=cache_root(),
                comparison=args.comparison,
                bucket=args.bucket,
                sql=args.sql,
                causes=args.cause,
                items=[i for flag in args.items for i in flag.split(",") if i],
            )

    if args.command == "decide":
        return _decide(cfg, args.view, args.approved, known=known)

    if args.command == "reapply":
        _reapply(cfg, args.view, known=known)
        return 0

    if args.command == "read-sheet":
        return _read_sheet(cfg, args.twb, args.sheet)

    if args.command == "find-field":
        if args.twb is not None and not args.twb.is_file():
            raise pipeline.Refusal(f"{args.twb}: no such workbook file")
        # A local workbook needs no Tableau sign-in; Cube still compiles the
        # measure.
        session = contextlib.nullcontext() if args.twb else tableau_session()
        with _cube_session(args) as (cube, _, _), session as tbl:
            find_field.find_field(
                cfg,
                args.measure,
                cube=cube,
                tbl=tbl,
                exposures_path=EXPOSURES,
                only=args.exposure,
                caption=args.caption,
                limit=None if args.all else args.limit,
                twb_path=args.twb,
            )
        return 0

    # rebuild-sheet
    captures: dict = {}
    with tableau_session() as tbl:
        if args.headers:
            refused = _each(
                args.comparison,
                tbl,
                lambda cid: rebuild.rebuild_sheet_headers(
                    cfg, args.view, cid, tbl=tbl, captures=captures
                ),
            )
        else:
            wh = _warehouse(args)
            refused = _each(
                args.comparison,
                tbl,
                resume=f"rebuild-sheet {args.view}",
                step=lambda cid: rebuild.rebuild_sheet(
                    cfg,
                    args.view,
                    cid,
                    wh=wh,
                    tbl=tbl,
                    now=utcnow(),
                    max_usd=args.max_usd,
                    captures=captures,
                    failures_dir=cache_root() / cfg.key,
                ),
            )
    return 1 if refused else 0


RUN_AGAIN = (
    "Run `compare` again only when the Cube model or the dashboard changed, or "
    "for new comparisons; `compare --all` when only the data changed."
)


def _reapply(
    cfg: ViewConfig, path: Path, *, known: dict[Path, str] | None = None
) -> None:
    """Re-apply a file's decisions to its saved run, say what is open, and
    rewrite its verdicts, which a decision can change without a new sort.
    `known` is the command's memo of main's fingerprint
    (`verdicts.main_tree_of`)."""
    run = results.reapply(cfg, cache_root())
    counts = (
        f"{len(run.applied.open)} open groups, {len(run.applied.open_gaps)} open "
        f"gaps, {len(run.applied.open_cells)} open cell diffs"
    )
    if run.applied.reconfirm:
        counts += f", {len(run.applied.reconfirm)} decisions to re-confirm"
    print(
        f"Re-applied decisions to the saved run of "
        f"{run.moment.end:%Y-%m-%d %H:%M} UTC: {counts}"
    )
    verdicts.write(
        cfg,
        cache_root(),
        path.parent,
        main_tree=verdicts.main_tree_of(path.parent, {} if known is None else known),
    )


def _reapply_written(
    paths: list[Path], *, known: dict[Path, str] | None = None
) -> None:
    """Re-apply after a write; a view with no usable run says so and goes on.

    The decisions are already written, so a missing or older saved run is not
    a refusal here: the file prints as "not re-applied" and the analyst runs
    `validate` for that view instead.
    """
    refused = False
    for path in paths:
        try:
            _reapply(_load(path), path, known=known)
        except pipeline.Refusal as exc:
            print(f"{path}: not re-applied: {exc}", file=sys.stderr)
            refused = True
    if not refused:
        print(RUN_AGAIN)


def _write_all(
    writes: list[tuple[Path, dict]], swaps: dict[str, str] | None = None
) -> None:
    """Write each decision, restoring every file if any write fails.

    `swaps` maps a decision's id to the id it replaces (`answers.replaced`).
    """
    originals = {path: path.read_text() for path, _ in writes}
    try:
        for path, decision in writes:
            write_decision(
                path, decision, replaces=(swaps or {}).get(decision["id"], "")
            )
    except BaseException:
        for path, text in originals.items():
            replace_text(path, text)
        raise


def _write_or_say_nothing(write) -> None:
    """Run `write`; on a refusal, end stdout with a line saying nothing was written.

    The refusal itself goes to stderr, which a caller reading only stdout
    misses after the planned changes; `_write_all` has restored every file.
    """
    try:
        write()
    except REFUSALS:
        print("Nothing written.")
        raise


def _check_claims(
    writes: list[tuple[Path, dict]], also=None, swaps: dict[str, str] | None = None
) -> None:
    """Refuse, before writing, a batch whose decisions would claim one item twice.

    The writes are rehearsed on copies, so the check reads the decisions the
    way the loader will read the real file. `also(cfg)`, when given, checks
    each rehearsed file's config too. `swaps` is as in `_write_all`.
    """
    with tempfile.TemporaryDirectory() as tmp:
        copies: dict[Path, Path] = {}
        for i, path in enumerate(dict.fromkeys(p for p, _ in writes)):
            copy = Path(tmp) / str(i) / path.name
            copy.parent.mkdir()
            copy.write_text(path.read_text())
            copies[path] = copy
        for path, decision in writes:
            write_decision(
                copies[path], decision, replaces=(swaps or {}).get(decision["id"], "")
            )
        for path, copy in copies.items():
            try:
                rehearsed = load_view_config(copy)
                results.check_claims(rehearsed, cache_root())
                if also is not None:
                    also(rehearsed)
            except pipeline.Refusal as exc:
                raise pipeline.Refusal(f"{path}: {exc}; nothing written") from exc


def _decide(
    cfg: ViewConfig,
    path: Path,
    approved_path: Path,
    *,
    known: dict[Path, str] | None = None,
) -> int:
    """Write an approved batch of sorted items into the view's `decisions:`.

    Stubs and explained causes come from the sort beside the latest run and
    fingerprints from that run; a cause already decided keeps its decision
    (see `answers.approved_decisions`). Items still in `investigate` wait;
    the batch may not decide one, save through a comparison decision, which
    closes every open row group of its comparison. Refuses while that sort is
    stale
    (`sort.checked_sort`), on an approved item still in `investigate`, or
    when a cause decision would disagree with a `group` decision on one
    group. The whole batch is written or none of it. Then every decision is
    re-applied to the saved run offline, so `ask-owner` reads it with no new
    `compare`.
    """
    approved = _read_json(approved_path, "approved")
    run, run_json = results.latest_run(cfg, cache_root())
    saved = sort.checked_sort(run, run_json, cfg.decisions, path.parent)

    current = decisions.formula_current(cfg.comparisons, run.measure_fingerprints)
    # A decided formula difference is quiet, not open: an owner's relayed
    # answer re-approves it on the same current fingerprints.
    quiet = [diff for _, diff in run.applied.quiet_cells]
    written = answers.approved_decisions(
        approved,
        saved,
        run.fingerprints,
        existing=cfg.decisions,
        formulas={
            d.comparison_id: decisions.formula_fingerprints(
                d, current.get(d.comparison_id, {})
            )
            for d in [*run.applied.open_cells, *quiet]
            if d.kind == "formula"
        },
        held={d.comparison for d, _ in run.applied.quiet_cells},
    )
    writes = [(path, d) for d in written]
    swaps = answers.replaced(written, cfg.decisions)

    def agree(rehearsed: ViewConfig) -> None:
        items = copy.deepcopy(saved.get("items", []))
        sort.mark_decided(run, items, rehearsed.decisions, refuse=True)

    def write() -> None:
        _check_claims(writes, agree, swaps)
        _write_all(writes, swaps)

    _write_or_say_nothing(write)
    for d in written:
        print(f"{path}: {answers.written_line(d, cfg.decisions, swaps)}")
    _reapply_written([path], known=known)
    return 0


def _record_answers(
    views: list[Path],
    answers_file: Path,
    yes: bool,
    *,
    known: dict[Path, str] | None = None,
) -> int:
    """Print what the approved answers change; write them only with `yes`.

    Any answer that does not fit refuses the whole file, and a failed
    write restores every file, so the answers are written whole or not at all.
    """
    if not answers_file.is_file():
        raise pipeline.Refusal(f"{answers_file}: no such answers file")
    configs = [(str(v), _load(v)) for v in views]
    changes = answers.answer_changes(
        answers.parse_answers(answers_file.read_text(encoding="utf-8")), configs
    )

    print(f"Answers from {answers_file.name}")
    pending = []
    for c in changes:
        if (
            c.call[0] == c.call[1]
            and c.task[0] == c.task[1]
            and c.reason[0] == c.reason[1]
        ):
            print(f"{c.path}: {c.decision}: already recorded")
        else:
            pending.append(c)
    changes = pending
    for c in changes:
        where = f"{c.path}: {c.decision}"
        if c.call[0] != c.call[1]:
            print(f"{where}: call {c.call[0]} -> {c.call[1]}")
        if c.task[0] != c.task[1]:
            print(f"{where}: task {c.task[0] or '(none)'} -> {c.task[1]}")
        if c.reason[0] != c.reason[1]:
            print(f"{where}: reason -> {c.reason[1]}")
    if not yes:
        print("Nothing written; confirm with the analyst, then re-run with --yes.")
        return 0

    writes = []
    for c in changes:
        path = Path(c.path)
        raw = yaml.safe_load(path.read_text())["decisions"]
        decision = next(d for d in raw if d.get("id") == c.decision)
        writes.append(
            (path, answers.answered(decision, c.call[1], c.reason[1], c.task[1]))
        )
    if not writes:
        print("Nothing to write; every answer is already recorded.")
        return 0
    _write_or_say_nothing(lambda: _write_all(writes))
    print(f"Wrote {len(writes)} decisions.")
    _reapply_written(
        [Path(p) for p in dict.fromkeys(c.path for c in changes)], known=known
    )
    return 0


def _members(
    cube: Cube, cube_source: dict | None = None, *, cube_host: str | None = None
) -> int:
    """Write `members.json` under the cache root; print measures sharing SQL.

    The file records the Cube host it was read from (`cube_host`, else
    `CUBE_REST_URL`'s): `asana_sync.py --members` reads only one written
    against production.
    """
    skipped: list[dict] = []
    found = builder.members(cube, skipped)

    for item in skipped:
        print(f"skipped {item['name']}: {item['reason']}", file=sys.stderr)

    path = cache_root() / "members.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "members": [dataclasses.asdict(m) for m in found],
                "skipped": skipped,
                "cube_host": _cube_host() if cube_host is None else cube_host,
                **({"cube_source": cube_source} if cube_source else {}),
            },
            indent=2,
        )
    )
    print(f"{len(found)} members written to {path}")

    for group in builder.same_sql(found):
        print(f"same SQL: {', '.join(m.name for m in group)}")

    return 0


def _saved_members() -> list[builder.Member]:
    """The members `members` saved, or a refusal to run it first."""
    saved = cache_root() / "members.json"
    if not saved.is_file():
        raise pipeline.Refusal(f"{saved}: missing; run `members` first")
    try:
        return [
            builder.Member(**m)
            for m in json.loads(saved.read_text(encoding="utf-8"))["members"]
        ]
    except (TypeError, KeyError, json.JSONDecodeError) as exc:
        raise pipeline.Refusal(f"{saved}: unreadable ({exc!r}); run `members`") from exc


def _read_sheet(cfg: ViewConfig, twb: Path | None, sheets: list[str]) -> int:
    """Print each sheet's checklist from a local `twb`.

    It never signs in to Tableau: a second sign-in with the shared token can
    end another session's.
    """
    if twb is None:
        raise pipeline.Refusal(
            "pass --twb <path>: read-sheet reads only a local workbook; download the "
            ".twb once (the cube-validation runbook) and reuse it"
        )
    if not twb.is_file():
        raise pipeline.Refusal(f"{twb}: no such workbook file")
    members = _saved_members()
    text = twb.read_text(encoding="utf-8")
    print(read_sheet.report(cfg, lambda _: (twb.name, text), members, sheets))
    return 0


def _inventory_workbook(path: Path) -> int:
    """Print the fields a local `.twb` uses, as JSON."""
    if not path.is_file():
        raise pipeline.Refusal(f"{path}: no such workbook file")
    try:
        uses = builder.workbook_inventory(path.read_text(encoding="utf-8"))
    except ET.ParseError as exc:
        raise pipeline.Refusal(f"{path}: not a workbook ({exc})") from exc
    print(json.dumps([dataclasses.asdict(u) for u in uses], indent=2))
    return 0


def _read_json(path: Path, what: str) -> list:
    """The list in a JSON file, or a refusal naming `what`."""
    if not path.is_file():
        raise pipeline.Refusal(f"{path}: no such {what} file")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise pipeline.Refusal(f"{path}: not JSON ({exc})") from exc
    if not isinstance(data, list):
        raise pipeline.Refusal(f"{path}: expected a JSON list")
    return data


def _inventory(catalog: Path, slug: str, review: Path, asana: Path) -> int:
    """Print a dashboard's fields from 3 sources as a markdown table, then JSON."""
    if not catalog.is_file():
        raise pipeline.Refusal(f"{catalog}: no such catalog file")
    found = _saved_members()

    try:
        uses = [
            builder.FieldUse(**{**u, "sheets": tuple(u["sheets"])})
            for u in _read_json(review, "review")
        ]
        items = [
            {"field": a["field"], "status": a["status"]}
            for a in _read_json(asana, "asana")
        ]
    except (TypeError, KeyError, json.JSONDecodeError) as exc:
        raise pipeline.Refusal(f"unreadable input ({exc!r})") from exc

    rows = builder.inventory(
        builder.catalog_rows(catalog.read_text(encoding="utf-8"), slug),
        uses,
        items,
        found,
    )

    print("| field | kind | member | sources | disagreement |")
    print("| --- | --- | --- | --- | --- |")
    for r in rows:
        cells = [r.field, r.kind, r.member, ", ".join(r.sources), r.disagreement]
        print("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    print()
    print(json.dumps([dataclasses.asdict(r) for r in rows], indent=2))
    return 0


def _each(ids: list[str], tbl: tableau.Tableau, step, resume: str = "") -> int:
    """Run `step` per comparison id and count the refusals.

    One comparison's refusal or Tableau error does not stop the others. Each
    finished comparison is already written, so when Tableau ends the session
    for good (`tableau.SessionEnded`) the run stops and names the ids left,
    with the command that rebuilds only those.

    Args:
        ids: The comparison ids, in order.
        tbl: The Tableau session; each call signs in again once after a 401.
        step: Rebuilds one id.
        resume: The command before its `--comparison` flags, for the ids left.

    Raises:
        pipeline.Refusal: Tableau ended the session for good.
    """
    refused = 0
    for n, cid in enumerate(ids):
        try:
            step(cid)
        except tableau.SessionEnded as exc:
            done = ids[:n]
            left = " ".join(f"--comparison {i}" for i in ids[n:])
            raise pipeline.Refusal(
                f"{exc} during {cid}. "
                + (f"Matched and kept: {', '.join(done)}. " if done else "")
                + (f"Rebuild the rest with: {resume} {left}" if resume else "")
            ) from exc
        except TSC.ServerResponseError as exc:
            print(
                f"refused: {cid}: Tableau answered {exc.code} {exc.summary}",
                file=sys.stderr,
            )
            refused += 1
        except REFUSALS as exc:
            print(f"refused: {exc}", file=sys.stderr)
            refused += 1
    return refused


def main(argv: list[str]) -> int:
    """Run the validator.

    Args:
        argv: Command line arguments after the program name.

    Returns:
        0 when the command finished, 1 when it refused (the reason goes to
        stderr), 2 for a usage error.
    """
    if argv[:2] == ["triage", "confirm"]:
        print("`triage confirm` is now `explain`", file=sys.stderr)
        return 2
    if argv and argv[0] in OLD_COMMANDS:
        print(f"`{argv[0]}` is now `{OLD_COMMANDS[argv[0]]}`", file=sys.stderr)
        return 2
    for old, new in OLD_FLAGS.items():
        if old in argv:
            print(f"`{old}` is now `{new}`", file=sys.stderr)
            return 2
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if getattr(args, "keep_also_fact", None) and args.fact_dataset is None:
        print("--keep-also-fact needs --fact-dataset", file=sys.stderr)
        return 2

    try:
        return _dispatch(args)
    except REFUSALS as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
