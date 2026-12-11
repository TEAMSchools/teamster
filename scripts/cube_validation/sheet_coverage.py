"""Which published sheets of a dashboard's workbooks no validation file covers.

Files written measure-first compare the sheets their author thought of, so a
published sheet can go unchecked without anyone noticing. This module lists those
gaps: published worksheets that no comparison names and no `not_compared` entry
excuses.

The published worksheets are read from Tableau once and saved; the gaps are
computed from today's files against that save. A comparison added afterwards
clears its sheet without another trip to Tableau.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import tableau
from .config import ConfigError, ViewConfig, load_view_config

FILE = "coverage.json"


@dataclass(frozen=True)
class Coverage:
    """What Tableau published when last checked.

    Attributes:
        checked: ISO 8601 UTC time of the check.
        workbooks: Workbook luid to its sorted published worksheet names.
    """

    checked: str
    workbooks: dict[str, list[str]]


def published_worksheets(twb_xml: str, views: Iterable[str]) -> set[str]:
    """The published sheets of a workbook, without its dashboards.

    Args:
        twb_xml: The workbook's `.twb` XML.
        views: The workbook's views as Tableau Server lists them.
    """
    # trunk-ignore(bandit/B314): workbook XML comes from the org's own Tableau server over authenticated REST
    root = ET.fromstring(twb_xml)
    names = {w.get("name") or "" for w in root.iter("worksheet")}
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
