"""BigQuery: run a check's query, and see whether its tables were just written."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

PROJECT = "teamster-332318"

# A table written this recently may be part of a dbt build still writing its
# neighbors, so a check that read it runs once more.
SETTLE = timedelta(minutes=5)
CACHE = timedelta(minutes=1)

_TABLE = re.compile(r"(?:`?[\w-]+`?\.)?`?(kipptaf_\w+)`?\.`?(\w+)`?", re.IGNORECASE)


@dataclass
class QueryResult:
    """A query's rows and what it cost.

    Attributes:
        rows: One dict per row.
        bytes_billed: Bytes BigQuery billed.
        seconds: Wall time of the query.
        tables: The base tables BigQuery read, as `dataset.table`; views are
            resolved to the tables under them.
    """

    rows: list[dict]
    bytes_billed: int
    seconds: float
    tables: list[str] = field(default_factory=list)


class Warehouse:
    """BigQuery reads for cube-match.

    Args:
        client: A `google.cloud.bigquery.Client`, or a fake with `query`.
        project: The project queries run in.
    """

    def __init__(
        self,
        client: Any | None = None,
        project: str = PROJECT,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if client is None:
            from google.cloud import bigquery

            client = bigquery.Client(project=project)
        self._client = client
        self._project = project
        self._clock = clock
        # Modified times read within the last minute, reused by later checks.
        self._stamps: dict[str, datetime | None] = {}
        self._read_at: dict[str, datetime] = {}
        self._lock = threading.Lock()

    def run(self, sql: str) -> QueryResult:
        """Run one query and return its rows."""
        start = time.monotonic()
        job = self._client.query(sql)
        rows = [dict(r) for r in job.result()]
        tables = [
            f"{t.dataset_id}.{t.table_id}"
            for t in getattr(job, "referenced_tables", None) or []
        ]
        return QueryResult(
            rows, int(job.total_bytes_billed or 0), time.monotonic() - start, tables
        )

    def tables_in(self, sql: str) -> list[str]:
        """Return the `dataset.table` names a query reads, in first-seen order."""
        seen: dict[str, None] = {}
        for ds, table in _TABLE.findall(sql):
            if table.upper() != "__TABLES__":
                seen[f"{ds}.{table}"] = None
        return list(seen)

    def modified(self, tables: list[str]) -> dict[str, datetime]:
        """Return each table's last change, read from table metadata.

        Metadata calls bill nothing, unlike a query over INFORMATION_SCHEMA.
        Times read within the last minute are reused; a table with no recorded
        change is left out.
        """
        now = self._clock()
        with self._lock:
            stale = [
                t
                for t in tables
                if t not in self._read_at or now - self._read_at[t] > CACHE
            ]

        def look(table: str) -> tuple[str, datetime | None]:
            try:
                return table, self._client.get_table(
                    f"{self._project}.{table}"
                ).modified
            except Exception:  # noqa: BLE001 - an unreadable table counts as quiet
                return table, None

        if stale:
            with ThreadPoolExecutor(max_workers=16) as pool:
                found = dict(pool.map(look, stale))
            with self._lock:
                for t in stale:
                    self._stamps[t] = found.get(t)
                    self._read_at[t] = now
        with self._lock:
            return {t: s for t in tables if (s := self._stamps.get(t)) is not None}


def run_settled(
    wh: Warehouse, sql: str, now: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> QueryResult:
    """Run a query, and once more if a table it read was written in the last 5 minutes.

    BigQuery reads every table as of the moment a query starts, so both sides
    of a check read the same moment. A dbt build caught mid-write can still
    leave 2 tables seconds apart. The rerun is immediate, so it helps only when
    that write has finished by then; a build still running can leave the rerun
    in the same state, and a table rebuilt more often than every 5 minutes makes
    every query that reads it bill twice.
    """
    started = now()
    result = wh.run(sql)
    # The base tables BigQuery read: a dashboard model is a view, whose own
    # modified time is its definition's, not its data's.
    tables = result.tables or wh.tables_in(sql)
    if tables and any(
        started - stamp < SETTLE for stamp in wh.modified(tables).values()
    ):
        first = result.bytes_billed
        result = wh.run(sql)
        result.bytes_billed += first
    return result
