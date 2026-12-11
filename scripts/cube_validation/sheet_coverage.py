"""Which published sheets of a dashboard's workbooks no validation file covers.

Files written measure-first compare the sheets their author thought of, so a
published sheet can go unchecked without anyone noticing. This module lists those
gaps: published worksheets that no comparison names and no `not_compared` entry
excuses.

The published worksheets are read from Tableau once and saved; the gaps are
computed from today's files against that save. A comparison added afterwards
clears its sheet without another trip to Tableau.

Two limits, by design: only the workbooks some comparison names are read, so a
workbook of the dashboard that no comparison names is not checked; and sheets
are matched by name across those workbooks, so 2 published sheets with one
name count as 1.
"""

from __future__ import annotations

import json
import sys

# trunk-ignore(bandit/B405): only parses workbook XML from the org's own Tableau server
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import tableauserverclient as TSC
import yaml

from . import pipeline, rebuild, tableau
from .config import ConfigError, ViewConfig, load_view_config

FILE = "coverage.json"


@dataclass(frozen=True)
class Coverage:
    """What Tableau published when last checked.

    Attributes:
        checked: ISO 8601 UTC time the published worksheets last changed, as
            of a check; a check that finds the same worksheets keeps it, so a
            verdict file that carries it does not churn.
        workbooks: Workbook luid to its sorted published worksheet names.
    """

    checked: str
    workbooks: dict[str, list[str]]


def published_worksheets(twb_xml: str, views: Iterable[str]) -> set[str]:
    """The published sheets of a workbook that show a number
    (`tableau.shows_a_number`), without its dashboards.

    Args:
        twb_xml: The workbook's `.twb` XML.
        views: The workbook's views as Tableau Server lists them.
    """
    # trunk-ignore(bandit/B314): workbook XML comes from the org's own Tableau server over authenticated REST
    root = ET.fromstring(twb_xml)
    names = {
        w.get("name") or "" for w in root.iter("worksheet") if tableau.shows_a_number(w)
    }
    return tableau.published_sheets(root, views) & names


def dashboard_files(path: Path, cfg: ViewConfig) -> list[ViewConfig]:
    """`cfg`, then each sibling file that serves the same Asana dashboard.

    A sibling that fails to load is skipped with a line on stderr.
    """
    if cfg.asana_dashboard is None:
        return [cfg]
    found = [cfg]
    for p in sorted(path.parent.glob("*.yml"), key=lambda p: p.name):
        if p.name == path.name:
            continue
        try:
            other = load_view_config(p)
        except (ConfigError, yaml.YAMLError) as exc:
            print(f"{p.name}: skipped for sheet coverage: {exc}", file=sys.stderr)
            continue
        if other.asana_dashboard == cfg.asana_dashboard:
            found.append(other)
    return found


def workbooks(configs: list[ViewConfig]) -> list[str]:
    """Sorted workbook luids the files' comparisons name, with a sheet."""
    return sorted(
        {
            c.workbook
            for cfg in configs
            for c in cfg.comparisons
            if c.workbook and c.sheet
        }
    )


def covered(configs: list[ViewConfig]) -> set[str]:
    """Sheets a comparison names (on or off) or a `not_compared` entry excuses."""
    return {c.sheet for cfg in configs for c in cfg.comparisons if c.sheet} | {
        n.sheet for cfg in configs for n in cfg.not_compared
    }


def _published(cov: Coverage) -> set[str]:
    return {s for sheets in cov.workbooks.values() for s in sheets}


def gaps(cov: Coverage, configs: list[ViewConfig]) -> list[str]:
    """Sorted published worksheets no file covers."""
    return sorted(_published(cov) - covered(configs))


def stale_entries(cov: Coverage, configs: list[ViewConfig]) -> list[str]:
    """Sorted `not_compared` sheets that are unpublished or also compared."""
    compared = {c.sheet for cfg in configs for c in cfg.comparisons if c.sheet}
    published = _published(cov)
    return sorted(
        {
            n.sheet
            for cfg in configs
            for n in cfg.not_compared
            if n.sheet not in published or n.sheet in compared
        }
    )


def save(cache_root: Path, key: str, cov: Coverage) -> Path:
    """Write `cov` to `cache_root/<key>/coverage.json` and return the path."""
    path = cache_root / key / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"checked": cov.checked, "workbooks": cov.workbooks}, indent=2)
        + "\n"
    )
    return path


def load(cache_root: Path, key: str) -> Coverage | None:
    """The saved check, or None when absent or unreadable."""
    try:
        data = json.loads((cache_root / key / FILE).read_text())
        return Coverage(
            checked=str(data["checked"]),
            workbooks={k: list(v) for k, v in data["workbooks"].items()},
        )
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return None


def sheets_verdict(cfg: ViewConfig, cache_root: Path, base: Path) -> dict | None:
    """The sheet coverage a verdicts file carries: today's gaps against the save.

    Never raises: a verdict write must not fail on coverage. None means the
    sheets were not checked, and one stderr line says why: no saved check, a
    workbook today's files name that the save never read (its sheets are
    unknown, so they cannot count as covered), or files that could not be read.

    Args:
        cfg: The validation file as loaded.
        cache_root: Where the check was saved, under `cfg.key`.
        base: The validation file's directory.
    """
    cov = load(cache_root, cfg.key)
    if cov is None:
        print(
            f"{cfg.key}: sheets not checked: no saved check; run validate",
            file=sys.stderr,
        )
        return None
    try:
        configs = dashboard_files(base / f"{cfg.key}.yml", cfg)
        if unread := sorted(set(workbooks(configs)) - set(cov.workbooks)):
            print(
                f"{cfg.key}: sheets not checked: workbook {', '.join(unread)} is "
                "named since the last check; run validate",
                file=sys.stderr,
            )
            return None
        return {"checked": cov.checked, "not_covered": gaps(cov, configs)}
    # Deliberately broad: a verdict write must not fail on coverage.
    except Exception as exc:
        print(
            f"{cfg.key}: sheet coverage not read: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return None


def coverage_lines(cov: Coverage, configs: list[ViewConfig]) -> list[str]:
    """The report: the uncovered sheets, then any stale `not_compared` entries."""
    missing = gaps(cov, configs)
    lines = (
        [f"Sheets not covered: {len(missing)}", *(f"  {s}" for s in missing)]
        if missing
        else ["Every published sheet is covered."]
    )
    if stale := stale_entries(cov, configs):
        lines += [
            f"Stale not_compared entries: {len(stale)}",
            *(f"  {s}" for s in stale),
        ]
    return lines


def coverage_step(
    path: Path,
    cfg: ViewConfig,
    *,
    session: Callable[[], AbstractContextManager[tableau.Tableau]],
    cache_root: Path,
    now: Callable[[], datetime],
) -> Coverage | None:
    """Read the dashboard's published worksheets, save them and print the gaps.

    Never raises: this check must not end the command that runs it. When it
    cannot finish it prints why on one `Sheets not checked:` line, saves
    nothing (the earlier save stands) and returns None. A check that finds the
    same worksheets as the save keeps its `checked` time and rewrites nothing.

    Args:
        path: The validation file; its siblings on the same Asana dashboard
            are checked together.
        cfg: The loaded file.
        session: Opens a signed-in Tableau session.
        cache_root: Where the check is saved, under `cfg.key`.
        now: The clock.
    """
    try:
        configs = dashboard_files(path, cfg)
        luids = workbooks(configs)
        if not luids:
            print("Sheets not checked: no comparison names a workbook.")
            return None
        found: dict[str, list[str]] = {}
        with session() as tbl:
            cache = rebuild.WorkbookCache(tbl)
            for luid in luids:
                try:
                    found[luid] = sorted(
                        published_worksheets(cache.twb(luid), cache.views(luid))
                    )
                except TSC.ServerResponseError as exc:
                    print(
                        f"Sheets not checked: workbook {luid}: {exc.code} {exc.summary}"
                    )
                    return None
        saved = load(cache_root, cfg.key)
        if saved is not None and saved.workbooks == found:
            cov = saved
        else:
            cov = Coverage(
                checked=now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                workbooks=found,
            )
            save(cache_root, cfg.key, cov)
        print("\n".join(coverage_lines(cov, configs)))
        return cov
    except pipeline.Refusal as exc:
        print(f"Sheets not checked: {exc}")
    # Deliberately broad: the step must never end the command.
    except Exception as exc:
        print(f"Sheets not checked: {type(exc).__name__}: {exc}")
    return None
