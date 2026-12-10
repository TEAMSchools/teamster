"""Cache dagster-dbt's dbt v2 selections next to the manifest.

Without dbt-core, dagster-dbt resolves a selector or select string by running
`dbt list` on every definitions load: the code server, the run pod and every
step pod. This module stores each result next to manifest.json, keyed by the
manifest's invocation id, so the image build runs `dbt list` once and every
process after reads the file. A new manifest has a new invocation id, so a
stale entry is never served.

shortcut: replaces dagster_dbt.asset_utils.select_unique_ids at import; drop
this module when dagster-io/dagster#34356 adds a selection cache to dagster-dbt.
"""

import json
import logging
from collections.abc import Mapping
from typing import Any

from dagster_dbt import DbtProject, asset_utils
from dagster_dbt.utils import select_unique_ids as _select_unique_ids

CACHE_FILE_NAME = "dagster_dbt_selections.json"

logger = logging.getLogger(__name__)


# TEMP profiling: revert before merge
def process_age() -> float:
    import os

    stat = open("/proc/self/stat").read().rsplit(")", 1)[1].split()
    uptime = float(open("/proc/uptime").read().split()[0])
    return uptime - int(stat[19]) / os.sysconf("SC_CLK_TCK")


PROFILE: list[str] = [f"selection_cache imported at process age {process_age():.1f}s"]


def cached_select_unique_ids(
    select: str,
    exclude: str,
    selector: str,
    project: DbtProject | None,
    manifest_json: Mapping[str, Any],
) -> set[str]:
    def select_now() -> set[str]:
        return set(
            _select_unique_ids(
                select=select,
                exclude=exclude,
                selector=selector,
                project=project,
                manifest_json=manifest_json,
            )
        )

    # dagster-dbt runs dbt list only when it has a project to run it in
    if project is None:
        return select_now()

    path = project.manifest_path.parent / CACHE_FILE_NAME
    invocation_id = manifest_json["metadata"]["invocation_id"]
    key = json.dumps([select, exclude, selector])

    try:
        cache = json.loads(path.read_text())
    except FileNotFoundError, json.JSONDecodeError:
        cache = {}

    if cache.get("invocation_id") != invocation_id:
        cache = {"invocation_id": invocation_id, "selections": {}}

    if key in cache["selections"]:
        PROFILE.append(f"hit {key} at {process_age():.1f}s")
        return set(cache["selections"][key])

    logger.warning("dbt selection cache miss, running dbt list: %s", key)
    started = process_age()
    unique_ids = select_now()
    PROFILE.append(f"MISS {key}: dbt list took {process_age() - started:.1f}s")
    cache["selections"][key] = sorted(unique_ids)

    # a read-only or racing write only costs the next process another dbt list
    try:
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(cache))
        tmp_path.replace(path)
    except OSError:
        pass

    return unique_ids


# build_dbt_specs looks the function up in asset_utils' namespace
asset_utils.select_unique_ids = cached_select_unique_ids  # pyright: ignore[reportPrivateImportUsage]
