# /// script
# requires-python = ">=3.13"
# dependencies = ["httpx>=0.27", "google-auth[requests]>=2.35"]
# ///
"""Day-2 ops data collector — replaces Phase 1 of the /dagster-day2 skill.

Runs 17 steps against Dagster Cloud GraphQL and GCP REST APIs (Cloud
Logging, Service Health, Error Reporting, Cloud Monitoring). Writes a single
artifact to .claude/scratch/day2.json keyed by step.

Authentication mirrors scripts/dagster-mcp-launch.sh: reads the 1Password
service-account token from /etc/secret-volume/.op-token, exchanges it for a
scoped Dagster Cloud API token via `op read`, then POSTs to
https://kipptaf.dagster.cloud/prod/graphql.

GCP calls authenticate with Application Default Credentials — the same
impersonated-service-account credential the GCP MCP servers read from
~/.config/gcloud/application_default_credentials.json. This is deliberately NOT
the `gcloud auth login` user credential: the two stores are independent, and a
Workspace Cloud-session-length policy expires the user one roughly daily, which
used to break steps 8, 10, 11, and 12 with no effect on anything else.

Usage:
    uv run scripts/day2_collect.py                  # default: 5pm ET prev biz day → now
    uv run scripts/day2_collect.py --hours 24
    uv run scripts/day2_collect.py --since 2026-04-27
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from time import sleep
from typing import Any
from zoneinfo import ZoneInfo

import google.auth
import google.auth.transport.requests
import httpx

ORG = "kipptaf"
DEPLOYMENT = "prod"
GRAPHQL_URL = f"https://{ORG}.dagster.cloud/{DEPLOYMENT}/graphql"
OUTPUT_PATH = Path(".claude/scratch/day2.json")

# Classification rules — applied in order, first match wins.
CATEGORY_RULES: list[tuple[str, list[str]]] = [
    (
        "Preemption/Interrupt",
        [
            "DagsterExecutionInterruptedError",
            "Step execution terminated by interrupt",
            "received SIGTERM",
            "received termination signal",
        ],
    ),
    ("Node OOM/eviction", ["low on resource: memory", "exit code 137", "Evicted"]),
    (
        "Scheduling failure",
        ["FailedScheduling", "Insufficient cpu", "Insufficient memory"],
    ),
    ("K8s API failure", ["DagsterK8sUnrecoverableAPIError"]),
    ("Backoff limit", ["BackoffLimitExceeded"]),
    (
        "Step preempt-hang",
        ["Exiting to prevent re-running", "completed without a step result"],
    ),
    # BigQuery failed the job itself; dbt never resubmits one (job_retries
    # covers only the submit and poll API calls), so only a Dagster retry helps.
    (
        "BigQuery transient",
        [
            "reason: internalError",
            "reason: backendError",
            "This is usually caused by a transient issue",
        ],
    ),
    (
        "Network/SSH",
        [
            "paramiko.",
            "socket.timeout",
            "OSError: [Errno",
            "SSH tunnel failed",
            "port 22",
            "port 5484",
        ],
    ),
    ("Connection failure", ["grpc.", "gRPC Error code: UNAVAILABLE"]),
    ("Infra timeout", ["run worker failed", "Run timed out due to taking longer"]),
]


def classify(message: str) -> str:
    for category, signals in CATEGORY_RULES:
        if any(s in message for s in signals):
            return category
    return "Unclassified"


def launch_source(tags: dict[str, str]) -> str:
    """How a run was started, from its Dagster tags.

    Automation, manual, and other ad hoc runs all share the job name `__ASSET_JOB`,
    so only the tags tell them apart. Retries and re-executions copy the parent
    run's tags, so they are prefixed `retry of` or `re-execution of`.
    """
    if tags.get("dagster/from_automation_condition"):
        source = "automation"
    elif name := tags.get("dagster/schedule_name"):
        source = f"schedule:{name}"
    elif name := tags.get("dagster/sensor_name"):
        source = f"sensor:{name}"
    elif tags.get("dagster/backfill"):
        source = "backfill"
    elif tags.get("dagster/from_ui"):
        source = "manual"
    else:
        source = "unknown"
    if tags.get("dagster/retry_number"):
        return f"retry of {source}"
    if tags.get("dagster/parent_run_id"):
        return f"re-execution of {source}"
    return source


ET = ZoneInfo("America/New_York")


def to_et(epoch: float | None) -> str | None:
    """Float-seconds epoch as an ET wall-clock string."""
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, ET).strftime("%Y-%m-%d %H:%M:%S %Z")


def get_token() -> str:
    if env := os.environ.get("DAGSTER_CLOUD_API_TOKEN"):
        return env
    op_token = Path("/etc/secret-volume/.op-token").read_text().strip()
    # trunk-ignore(bandit/B105): sentinel string written by postStart.sh after token scrub, not a credential
    if not op_token or op_token == "revoked-after-injection":
        sys.exit("OP token unavailable — rebuild Codespace to re-provision")
    # trunk-ignore(bandit/B603,bandit/B607): trusted CLI on PATH, fixed argv
    result = subprocess.run(
        ["op", "read", "op://Data Team/Dagster Cloud Agent/credential"],
        env={**os.environ, "OP_SERVICE_ACCOUNT_TOKEN": op_token},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def compute_window(args: argparse.Namespace) -> tuple[float, str, str]:
    """Returns (epoch_start, utc_start_iso, utc_end_iso)."""
    now_utc = datetime.now(UTC)
    if args.hours:
        start = now_utc - timedelta(hours=args.hours)
    elif args.since:
        date = datetime.strptime(args.since, "%Y-%m-%d").date()
        start = datetime.combine(date, time(17, 0), tzinfo=ET).astimezone(UTC)
    else:
        # Default: 5pm ET previous business day.
        today_et = now_utc.astimezone(ET).date()
        offset = {0: 3, 6: 2}.get(today_et.weekday(), 1)  # Mon→Fri, Sun→Fri
        prev = today_et - timedelta(days=offset)
        start = datetime.combine(prev, time(17, 0), tzinfo=ET).astimezone(UTC)
    return (
        start.timestamp(),
        start.isoformat().replace("+00:00", "Z"),
        now_utc.isoformat().replace("+00:00", "Z"),
    )


class GraphQL:
    def __init__(self, token: str) -> None:
        self.client = httpx.AsyncClient(
            base_url=GRAPHQL_URL,
            headers={
                "Dagster-Cloud-Api-Token": token,
                "Content-Type": "application/json",
            },
            timeout=60.0,
        )

    async def query(
        self, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        resp = await self.client.post(
            "", json={"query": query, "variables": variables or {}}
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        body = resp.json()
        if "errors" in body:
            raise RuntimeError(f"GraphQL errors: {json.dumps(body['errors'])[:1000]}")
        return body["data"]

    async def aclose(self) -> None:
        await self.client.aclose()


# ─── Step 1: Failed runs ──────────────────────────────────────────────────

RUNS_QUERY = """
query Runs($filter: RunsFilter!, $cursor: String, $limit: Int!) {
  runsOrError(filter: $filter, cursor: $cursor, limit: $limit) {
    __typename
    ... on Runs {
      results {
        runId
        status
        jobName
        startTime
        endTime
        creationTime
        tags { key value }
      }
    }
    ... on PythonError { message }
  }
}
"""

RUN_EVENTS_QUERY = """
query RunEvents($runId: ID!) {
  logsForRun(runId: $runId, limit: 500) {
    __typename
    ... on EventConnection {
      events {
        __typename
        ... on MessageEvent { message }
        ... on RunFailureEvent { error { message className } }
        ... on ExecutionStepFailureEvent { stepKey error { message className } }
        ... on LogsCapturedEvent { stepKeys }
      }
    }
    ... on PythonError { message }
  }
}
"""


async def paginate_runs(
    gql: GraphQL, status: str, after_epoch: float, limit: int = 100
) -> list[dict]:
    runs: list[dict] = []
    cursor: str | None = None
    while True:
        data = await gql.query(
            RUNS_QUERY,
            {
                "filter": {"statuses": [status], "createdAfter": after_epoch},
                "cursor": cursor,
                "limit": limit,
            },
        )
        results = data["runsOrError"]["results"]
        runs.extend(results)
        if len(results) < limit:
            break
        cursor = results[-1]["runId"]
    # Dedupe by runId (boundary overlap).
    seen: set[str] = set()
    return [r for r in runs if not (r["runId"] in seen or seen.add(r["runId"]))]


ENGINE_KEYWORDS = (
    "terminat",
    "SIGTERM",
    "preempt",
    "BackoffLimit",
    "OOM",
    "Evicted",
    "interrupt",
    "Deleting Kubernetes job",
    "Exiting to prevent re-running",
)


async def fetch_failure_detail(gql: GraphQL, run: dict) -> dict:
    data = await gql.query(RUN_EVENTS_QUERY, {"runId": run["runId"]})
    conn = data.get("logsForRun") or {}
    events = conn.get("events") or []
    run_failure_msg = ""
    error_class = ""
    error_detail = ""
    engine_match = ""
    failed_step = ""
    captured_steps: set[str] = set()
    for ev in events:
        t = ev.get("__typename")
        msg = ev.get("message") or ""
        err = ev.get("error") or {}
        if t == "RunFailureEvent":
            run_failure_msg = msg
            error_class = (err.get("className") or "") or error_class
        elif t == "ExecutionStepFailureEvent":
            error_class = error_class or (err.get("className") or "")
            error_detail = error_detail or (err.get("message") or "")
            failed_step = failed_step or (ev.get("stepKey") or "")
        elif t == "LogsCapturedEvent":
            captured_steps.update(ev.get("stepKeys") or [])
        elif (
            t == "EngineEvent"
            and not engine_match
            and any(k in msg for k in ENGINE_KEYWORDS)
        ):
            engine_match = msg
    tags = {t["key"]: t["value"] for t in run.get("tags", [])}
    haystack = " ".join([run_failure_msg, error_class, error_detail, engine_match])
    category = classify(haystack)
    max_runtime = tags.get("dagster/max_runtime")
    start, end = run.get("startTime"), run.get("endTime")
    runtime = round(end - start) if start is not None and end is not None else None
    if max_runtime and runtime is not None and runtime >= float(max_runtime) - 5:
        # The cap's SIGTERM reads as an interrupt and often leaves no failure
        # message, so the run's own duration is the only reliable signal.
        category = "Max runtime"
    elif (
        category == "Unclassified"
        and "Discovered failed Kubernetes job" in error_detail
        and failed_step not in captured_steps
    ):
        # No captured logs for the step: its container never ran user code.
        category = "K8s pre-start kill"
    elif category == "Unclassified" and error_detail:
        # Step-level Python exception with no infra signals → user code error.
        category = "Code error"
    return {
        "runId": run["runId"],
        "jobName": run.get("jobName"),
        "codeLocation": tags.get("dagster/code_location"),
        "launchedBy": launch_source(tags),
        "startTime": run.get("startTime"),
        "endTime": run.get("endTime"),
        "startTimeEt": to_et(run.get("startTime")),
        "endTimeEt": to_et(run.get("endTime")),
        "willRetry": tags.get("dagster/will_retry"),
        "autoRetryRunId": tags.get("dagster/auto_retry_run_id"),
        "runFailureMessage": run_failure_msg,
        "errorClass": error_class,
        "errorDetail": error_detail,
        "engineEventMatch": engine_match,
        "maxRuntimeSeconds": max_runtime,
        "runtimeSeconds": runtime,
        "category": category,
    }


async def step_01_failed_runs(gql: GraphQL, after_epoch: float) -> dict:
    failures, successes, canceled = await asyncio.gather(
        paginate_runs(gql, "FAILURE", after_epoch),
        paginate_runs(gql, "SUCCESS", after_epoch),
        paginate_runs(gql, "CANCELED", after_epoch),
    )
    failure_details = await asyncio.gather(
        *(fetch_failure_detail(gql, r) for r in failures)
    )
    return {
        "failureCount": len(failures),
        "successCount": len(successes),
        "canceledCount": len(canceled),
        "failures": failure_details,
        "successRunIds": [r["runId"] for r in successes],
    }


# ─── Step 7: Agent health ─────────────────────────────────────────────────

AGENTS_QUERY = """
query Agents {
  agents {
    id
    status
    lastHeartbeatTime
    errors { error { message } timestamp }
  }
}
"""


async def step_07_agents(gql: GraphQL, after_epoch: float) -> dict:
    data = await gql.query(AGENTS_QUERY)
    agents = []
    for a in data["agents"]:
        errs = [
            {
                "timestamp": e["timestamp"],
                "message": (e["error"]["message"] or "")[:300],
            }
            for e in (a.get("errors") or [])
            if e["timestamp"] >= after_epoch
        ]
        agents.append(
            {
                "id": a["id"],
                "status": a["status"],
                "lastHeartbeatTime": a["lastHeartbeatTime"],
                "errors": errs,
            }
        )
    return {"agents": agents, "agentCount": len(agents)}


# ─── Step 9: Daemon health ────────────────────────────────────────────────

DAEMONS_QUERY = """
query DaemonHealth {
  instance {
    daemonHealth {
      allDaemonStatuses { daemonType healthy }
    }
  }
}
"""


async def step_09_daemons(gql: GraphQL) -> dict:
    data = await gql.query(DAEMONS_QUERY)
    daemons = data["instance"]["daemonHealth"]["allDaemonStatuses"]
    return {"daemons": daemons, "allHealthy": all(d["healthy"] for d in daemons)}


# ─── Step 14: Queued/stuck runs ───────────────────────────────────────────


async def step_14_queued(gql: GraphQL, after_epoch: float) -> dict:
    now = datetime.now(UTC).timestamp()
    runs: list[dict] = []
    for status in ("QUEUED", "NOT_STARTED", "MANAGED", "STARTING"):
        runs.extend(await paginate_runs(gql, status, after_epoch, limit=20))
    out = []
    for r in runs:
        age = now - (r.get("creationTime") or now)
        out.append(
            {
                "runId": r["runId"],
                "status": r["status"],
                "jobName": r.get("jobName"),
                "creationTime": r.get("creationTime"),
                "ageSeconds": int(age),
                "stuck": age > 900,
            }
        )
    return {"runs": out, "stuckCount": sum(1 for r in out if r["stuck"])}


# ─── Step 15: Backfills ───────────────────────────────────────────────────

BACKFILLS_QUERY = """
query Backfills($status: BulkActionStatus!, $limit: Int!) {
  partitionBackfillsOrError(status: $status, limit: $limit) {
    __typename
    ... on PartitionBackfills {
      results { id status numPartitions timestamp error { message } }
    }
    ... on PythonError { message }
  }
}
"""


async def step_15_backfills(gql: GraphQL, after_epoch: float) -> dict:
    out: dict[str, list] = {}
    for status in ("REQUESTED", "FAILED"):
        data = await gql.query(BACKFILLS_QUERY, {"status": status, "limit": 10})
        results = data["partitionBackfillsOrError"].get("results", [])
        out[status.lower()] = [
            r for r in results if (r.get("timestamp") or 0) >= after_epoch
        ]
    return out


# ─── Step 16: Failed asset checks ─────────────────────────────────────────

ASSET_CHECKS_DISCOVERY_QUERY = """
query AssetChecksDiscovery {
  assetNodes {
    assetChecksOrError {
      __typename
      ... on AssetChecks {
        checks { name assetKey { path } }
      }
    }
  }
}
"""

ASSET_CHECK_LATEST_QUERY = """
query AssetCheckLatest($assetKey: AssetKeyInput!, $checkName: String!) {
  assetCheckExecutions(
    assetKey: $assetKey
    checkName: $checkName
    limit: 1
  ) {
    runId
    status
    timestamp
    evaluation {
      severity
      description
      metadataEntries {
        label
        ... on TextMetadataEntry { text }
        ... on JsonMetadataEntry { jsonString }
        ... on IntMetadataEntry { intValue }
        ... on FloatMetadataEntry { floatValue }
      }
    }
  }
}
"""


def _summarize_check_metadata(entries: list[dict] | None) -> str:
    """Squash metadata entries into a short string for the report."""
    if not entries:
        return ""
    parts: list[str] = []
    for m in entries:
        label = m.get("label") or ""
        val = (
            m.get("text")
            or m.get("jsonString")
            or m.get("intValue")
            or m.get("floatValue")
        )
        if val is None or val == "":
            continue
        parts.append(f"{label}={str(val)[:200]}")
    return "; ".join(parts)[:600]


async def step_16_asset_checks(gql: GraphQL, after_epoch: float) -> dict:
    """Surface asset checks whose latest execution is FAILED.

    Buckets by severity (ERROR vs WARN) and timing (inWindow vs stale).
    `avro_schema_valid` checks fall under WARN severity by design.
    """
    discovery = await gql.query(ASSET_CHECKS_DISCOVERY_QUERY)
    seen: set[tuple[tuple[str, ...], str]] = set()
    pairs: list[tuple[tuple[str, ...], str]] = []
    for node in discovery.get("assetNodes") or []:
        ck = node.get("assetChecksOrError") or {}
        if ck.get("__typename") != "AssetChecks":
            continue
        for c in ck.get("checks") or []:
            key = (tuple(c["assetKey"]["path"]), c["name"])
            if key in seen:
                continue
            seen.add(key)
            pairs.append(key)

    sem = asyncio.Semaphore(20)

    async def fetch(asset_path: tuple[str, ...], check_name: str) -> dict | None:
        async with sem:
            d = await gql.query(
                ASSET_CHECK_LATEST_QUERY,
                {"assetKey": {"path": list(asset_path)}, "checkName": check_name},
            )
        execs = d.get("assetCheckExecutions") or []
        if not execs:
            return None
        ex = execs[0]
        status = ex.get("status")
        if status not in ("FAILED", "EXECUTION_FAILED"):
            return None
        ev = ex.get("evaluation") or {}
        return {
            "asset": "/".join(asset_path),
            "check": check_name,
            "status": status,
            "severity": ev.get("severity") or "UNKNOWN",
            "timestamp": ex.get("timestamp"),
            "runId": ex.get("runId"),
            "description": ev.get("description"),
            "metadata": _summarize_check_metadata(ev.get("metadataEntries")),
        }

    results = await asyncio.gather(*(fetch(p, n) for p, n in pairs))
    buckets: dict[str, list[dict]] = {
        "inWindow_error": [],
        "inWindow_warn": [],
        "stale_error": [],
        "stale_warn": [],
    }
    for r in results:
        if r is None:
            continue
        in_window = (r["timestamp"] or 0) >= after_epoch
        # EXECUTION_FAILED has no evaluation/severity — bucket as error so it
        # surfaces alongside check-evaluation ERRORs rather than getting buried
        # in WARN noise. WARN-severity FAILED is the documented avro_schema_valid
        # path; anything else (including UNKNOWN) is treated as error.
        is_warn = r["status"] == "FAILED" and r["severity"] == "WARN"
        bucket = (
            f"{'inWindow' if in_window else 'stale'}_{'warn' if is_warn else 'error'}"
        )
        buckets[bucket].append(r)
    return {
        "totalChecks": len(pairs),
        "failedCount": sum(len(b) for b in buckets.values()),
        **buckets,
    }


# ─── Step 17: Degraded assets (latestRun.status = FAILURE) ────────────────

ASSETS_LATEST_QUERY = """
query AssetsLatest($keys: [AssetKeyInput!]!) {
  assetsLatestInfo(assetKeys: $keys) {
    assetKey { path }
    latestRun { runId status endTime }
  }
}
"""

ASSET_MATERIALIZATION_TYPE_QUERY = """
query AssetMaterializationType($keys: [AssetKeyInput!]!) {
  assetNodes(assetKeys: $keys) {
    assetKey { path }
    metadataEntries { label ... on TextMetadataEntry { text } }
  }
}
"""


async def step_17_degraded_assets(gql: GraphQL, after_epoch: float) -> dict:
    """Assets whose latest run failed.

    Caveat: dbt failures are run-level, not step-level, so an asset can be
    flagged here even though its own materialization step succeeded mid-run.
    Use this list as a starting point and verify per-asset.

    `materializationType` is the dbt materialization (view/table/...) or null
    for non-dbt assets. A plain dbt view only re-runs on a code change, so a
    failed view run stays flagged until someone materializes it by hand.
    """
    nodes = (await gql.query(ASSETS_QUERY)).get("assetNodes") or []
    keys = [{"path": n["assetKey"]["path"]} for n in nodes]

    degraded: list[dict] = []
    chunk = 200
    for i in range(0, len(keys), chunk):
        batch = keys[i : i + chunk]
        data = await gql.query(ASSETS_LATEST_QUERY, {"keys": batch})
        for info in data.get("assetsLatestInfo") or []:
            latest = info.get("latestRun") or {}
            if latest.get("status") != "FAILURE":
                continue
            degraded.append(
                {
                    "asset": "/".join(info["assetKey"]["path"]),
                    "latestRunId": latest.get("runId"),
                    "latestRunEndTime": latest.get("endTime"),
                }
            )

    mat_type: dict[str, str | None] = {}
    degraded_keys = [{"path": d["asset"].split("/")} for d in degraded]
    for i in range(0, len(degraded_keys), chunk):
        data = await gql.query(
            ASSET_MATERIALIZATION_TYPE_QUERY, {"keys": degraded_keys[i : i + chunk]}
        )
        for node in data.get("assetNodes") or []:
            mat_type["/".join(node["assetKey"]["path"])] = next(
                (
                    e.get("text")
                    for e in node.get("metadataEntries") or []
                    if e.get("label") == "dagster-dbt/materialization_type"
                ),
                None,
            )
    for d in degraded:
        d["materializationType"] = mat_type.get(d["asset"])

    by_run: dict[str, list[dict]] = {}
    for d in degraded:
        by_run.setdefault(d["latestRunId"] or "", []).append(d)
    clusters = []
    for rid, items in sorted(by_run.items(), key=lambda x: -len(x[1])):
        end = items[0]["latestRunEndTime"]
        clusters.append(
            {
                "runId": rid,
                "endTime": end,
                "endTimeEt": to_et(end),
                "inWindow": end is not None and end >= after_epoch,
                "count": len(items),
                "byMaterializationType": dict(
                    Counter(d["materializationType"] or "non-dbt" for d in items)
                ),
                "assets": [d["asset"] for d in items],
            }
        )
    return {
        "totalAssets": len(keys),
        "degradedCount": len(degraded),
        "inWindowCount": sum(c["count"] for c in clusters if c["inWindow"]),
        "staleCount": sum(c["count"] for c in clusters if not c["inWindow"]),
        "degraded": degraded,
        "byRun": clusters,
    }


# ─── Step 2: Retry verification ───────────────────────────────────────────

RUNS_BY_ID_QUERY = """
query RunsById($runIds: [String!]!) {
  runsOrError(filter: {runIds: $runIds}, limit: 100) {
    ... on Runs { results { runId status startTime endTime } }
  }
}
"""

TERMINAL_EVENT_QUERY = """
query Terminal($runId: ID!) {
  logsForRun(runId: $runId, limit: 500) {
    ... on EventConnection {
      events { __typename ... on MessageEvent { message } }
    }
  }
}
"""


async def _terminal_status(gql: GraphQL, run_id: str) -> str:
    data = await gql.query(TERMINAL_EVENT_QUERY, {"runId": run_id})
    events = (data.get("logsForRun") or {}).get("events") or []
    for ev in reversed(events):
        if ev["__typename"] == "RunSuccessEvent":
            return "SUCCESS"
        if ev["__typename"] == "RunFailureEvent":
            return "FAILURE"
    return "UNKNOWN"


async def step_02_retries(gql: GraphQL, step_01: dict) -> dict:
    pairs = [
        (f["runId"], f["autoRetryRunId"])
        for f in step_01.get("failures", [])
        if f.get("autoRetryRunId")
    ]
    if not pairs:
        return {"retries": []}
    retry_ids = [c for _, c in pairs]
    data = await gql.query(RUNS_BY_ID_QUERY, {"runIds": retry_ids})
    by_id = {r["runId"]: r for r in data["runsOrError"]["results"]}
    statuses = await asyncio.gather(*(_terminal_status(gql, c) for _, c in pairs))
    return {
        "retries": [
            {
                "parentRunId": p,
                "retryRunId": c,
                "retryStatus": s
                if s != "UNKNOWN"
                else by_id.get(c, {}).get("status", "UNKNOWN"),
            }
            for (p, c), s in zip(pairs, statuses, strict=True)
        ],
    }


# ─── Workspace (shared by 3, 5, 6) ────────────────────────────────────────

WORKSPACE_QUERY = """
query Workspace {
  workspaceOrError {
    ... on Workspace {
      locationEntries {
        name
        loadStatus
        locationOrLoadError {
          __typename
          ... on RepositoryLocation {
            repositories {
              name
              sensors { name sensorType sensorState { status } }
              schedules { name scheduleState { status } }
            }
          }
          ... on PythonError { message }
        }
      }
    }
  }
}
"""


async def fetch_workspace(gql: GraphQL) -> list[dict]:
    data = await gql.query(WORKSPACE_QUERY)
    return data["workspaceOrError"]["locationEntries"]


# ─── Step 3: Sensor tick failures ─────────────────────────────────────────

TICKS_QUERY = """
query Ticks($selector: InstigationSelector!, $afterTs: Float, $statuses: [InstigationTickStatus!]) {
  instigationStateOrError(instigationSelector: $selector) {
    ... on InstigationState {
      ticks(afterTimestamp: $afterTs, statuses: $statuses, limit: 100) {
        id timestamp status error { message errorChain { error { message } } }
      }
    }
    ... on PythonError { message }
  }
}
"""


def _first_chain_message(err: dict) -> str:
    """Return the first errorChain entry's message — the actual root cause.

    The top-level `error.message` on a sensor/schedule tick is a generic
    `SensorExecutionError` / `ScheduleExecutionError` boundary message. The
    underlying cause (e.g. `oracledb DPY-4024 call timeout`) lives in
    `error.errorChain[0].error.message`.
    """
    chain = err.get("errorChain") or []
    if not chain:
        return ""
    return (chain[0].get("error") or {}).get("message") or ""


async def _ticks(
    gql: GraphQL, loc: str, repo: str, name: str, after_epoch: float
) -> list[dict]:
    data = await gql.query(
        TICKS_QUERY,
        {
            "selector": {
                "repositoryLocationName": loc,
                "repositoryName": repo,
                "name": name,
            },
            "afterTs": after_epoch,
            "statuses": ["FAILURE"],
        },
    )
    state = data.get("instigationStateOrError") or {}
    return state.get("ticks") or []


async def step_03_sensor_ticks(
    gql: GraphQL, after_epoch: float, locations: list[dict]
) -> dict:
    pairs: list[tuple[str, str, str]] = []
    for loc in locations:
        if loc["loadStatus"] != "LOADED":
            continue
        body = loc.get("locationOrLoadError") or {}
        if body.get("__typename") != "RepositoryLocation":
            continue
        for repo in body.get("repositories", []):
            for s in repo.get("sensors", []):
                if (s.get("sensorState") or {}).get("status") == "RUNNING":
                    pairs.append((loc["name"], repo["name"], s["name"]))

    tick_lists = await asyncio.gather(
        *(_ticks(gql, lo, r, n, after_epoch) for lo, r, n in pairs)
    )

    out: dict[str, dict] = {}
    for (loc, _repo, name), ticks in zip(pairs, tick_lists, strict=True):
        if not ticks:
            continue
        out.setdefault(loc, {})[name] = {
            "failureCount": len(ticks),
            "ticks": [
                {
                    "tickId": t.get("id"),
                    "timestamp": t.get("timestamp"),
                    "error": ((t.get("error") or {}).get("message") or "")[:300],
                    "errorChainTop": _first_chain_message(t.get("error") or {})[:300],
                }
                for t in ticks
            ],
        }
    return out


# ─── Step 5: Location load failures ───────────────────────────────────────

LOCATION_HISTORY_QUERY = """
query LocHistory($name: String!) {
  locationStatusesOrError {
    ... on WorkspaceLocationStatusEntries {
      entries { name loadStatus updateTimestamp permissions { permission } }
    }
  }
}
"""


async def step_05_load_failures(gql: GraphQL, locations: list[dict]) -> dict:
    failures = []
    for loc in locations:
        if loc["loadStatus"] == "LOADED":
            continue
        body = loc.get("locationOrLoadError") or {}
        err = ""
        if body.get("__typename") == "PythonError":
            err = (body.get("message") or "")[:500]
        failures.append(
            {"locationName": loc["name"], "loadStatus": loc["loadStatus"], "error": err}
        )
    return {"loadFailures": failures}


# ─── Step 6: Schedule tick failures ───────────────────────────────────────


async def step_06_schedule_ticks(
    gql: GraphQL, after_epoch: float, locations: list[dict]
) -> dict:
    pairs: list[tuple[str, str, str]] = []
    for loc in locations:
        if loc["loadStatus"] != "LOADED":
            continue
        body = loc.get("locationOrLoadError") or {}
        if body.get("__typename") != "RepositoryLocation":
            continue
        for repo in body.get("repositories", []):
            for s in repo.get("schedules", []):
                if (s.get("scheduleState") or {}).get("status") == "RUNNING":
                    pairs.append((loc["name"], repo["name"], s["name"]))

    tick_lists = await asyncio.gather(
        *(_ticks(gql, lo, r, n, after_epoch) for lo, r, n in pairs)
    )
    out: dict[str, list] = {}
    for (loc, _repo, name), ticks in zip(pairs, tick_lists, strict=True):
        if not ticks:
            continue
        out[f"{loc}/{name}"] = [
            {
                "tickId": t.get("id"),
                "timestamp": t.get("timestamp"),
                "error": ((t.get("error") or {}).get("message") or "")[:300],
                "errorChainTop": _first_chain_message(t.get("error") or {})[:300],
            }
            for t in ticks
        ]
    return {"scheduleTickFailures": out}


# ─── Step 4: Freshness ────────────────────────────────────────────────────

ASSETS_QUERY = """
query AssetsWithFreshness {
  assetNodes {
    assetKey { path }
    freshnessPolicy { __typename }
  }
}
"""

ASSET_HEALTH_QUERY = """
query AssetHealth($keys: [AssetKeyInput!]!) {
  assetsOrError(assetKeys: $keys) {
    ... on AssetConnection {
      nodes {
        key { path }
        latestMaterializationByPartition(partitions: null) { timestamp }
      }
    }
  }
}
"""


async def step_04_freshness(gql: GraphQL, _after_epoch: float) -> dict:
    data = await gql.query(ASSETS_QUERY)
    nodes = data.get("assetNodes") or []
    flagged = [n for n in nodes if n.get("freshnessPolicy")]
    return {"flaggedAssets": flagged, "policyCount": len(flagged)}


# ─── GCP helpers ──────────────────────────────────────────────────────────

PROJECT_ID = "teamster-332318"


CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


@functools.cache
def _adc() -> Any:
    """Application Default Credentials, resolved once per process."""
    credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
    return credentials


def gcp_token() -> str:
    """Bearer token from ADC.

    Reads ~/.config/gcloud/application_default_credentials.json (an impersonated
    service account), NOT the `gcloud auth login` user credential — see the
    module docstring for why the distinction matters.
    """
    credentials = _adc()
    if not credentials.valid:
        credentials.refresh(google.auth.transport.requests.Request())
    return credentials.token


LOG_MAX_PAGES = 10


def logging_read(
    query: str, utc_start: str, utc_end: str, limit: int = 100
) -> list[dict]:
    # Pages newest-first; a single page would drop the oldest events of a burst.
    full = f'({query}) AND timestamp >= "{utc_start}" AND timestamp <= "{utc_end}"'
    entries: list[dict] = []
    token = None
    for _ in range(LOG_MAX_PAGES):
        body = {
            "resourceNames": [f"projects/{PROJECT_ID}"],
            "filter": full,
            "orderBy": "timestamp desc",
            "pageSize": limit,
        }
        if token:
            body["pageToken"] = token
        # The read quota is per minute and shared project-wide; wait it out.
        for wait in (0, 20, 40, 60):
            sleep(wait)
            resp = httpx.post(
                "https://logging.googleapis.com/v2/entries:list",
                headers={"Authorization": f"Bearer {gcp_token()}"},
                json=body,
                timeout=60.0,
            )
            if resp.status_code != 429:
                break
        if resp.status_code >= 400:
            raise RuntimeError(f"logging HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        entries.extend(data.get("entries", []))
        token = data.get("nextPageToken")
        if not token:
            break
    return entries


# ─── Step 8: Agent pod churn ──────────────────────────────────────────────


def step_08_agent_pod_churn(utc_start: str, utc_end: str, agents: dict) -> dict:
    if all(
        a["status"] == "RUNNING" and not a["errors"] for a in agents.get("agents", [])
    ):
        return {"events": [], "skipped": True, "reason": "all agents healthy"}
    query = (
        'resource.type="k8s_cluster" '
        'AND log_name=~"logs/events" '
        'AND resource.labels.cluster_name="autopilot-cluster-dagster-hybrid-1" '
        'AND jsonPayload.involvedObject.namespace="dagster-cloud" '
        'AND jsonPayload.involvedObject.name:"user-cloud-dagster-cloud-agent-agent" '
        'AND jsonPayload.reason="SuccessfulCreate"'
    )
    entries = logging_read(query, utc_start, utc_end)
    return {
        "events": [
            {
                "timestamp": e["timestamp"],
                "podName": e.get("jsonPayload", {})
                .get("involvedObject", {})
                .get("name"),
                "message": e.get("jsonPayload", {}).get("message"),
            }
            for e in entries
        ],
    }


# ─── Step 10: GKE critical events ─────────────────────────────────────────


DAGSTER_RUN_POD_RE = re.compile(
    r"^dagster-run-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})-"
)


def _attribute_pod_event(
    pod_name: str | None,
    failed_ids: set[str],
    success_ids: set[str],
    step_run_ids: dict[str, str] | None = None,
) -> tuple[str | None, str]:
    if not pod_name:
        return None, "UNKNOWN"
    m = DAGSTER_RUN_POD_RE.match(pod_name)
    run_id = m.group(1) if m else (step_run_ids or {}).get(pod_name)
    if not run_id:
        return None, "UNKNOWN"
    if run_id in success_ids:
        return run_id, "SUCCESS"
    if run_id in failed_ids:
        return run_id, "FAILURE"
    return run_id, "UNKNOWN"


def _step_pod_labels(
    pod_names: list[str], utc_start: str, utc_end: str
) -> dict[str, dict]:
    """Dagster labels of each step pod, from the audit log entry that created it.

    A step pod's name hashes its run id, so the pod event alone cannot name the
    run. Pods can be created before the window opens, so the search starts 12h
    earlier.
    """
    lead = (
        datetime.fromisoformat(utc_start.replace("Z", "+00:00")) - timedelta(hours=12)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    names = sorted(set(pod_names))
    labels: dict[str, dict] = {}
    for i in range(0, len(names), 50):
        quoted = " OR ".join(f'"{n}"' for n in names[i : i + 50])
        query = (
            f'logName="projects/{PROJECT_ID}/logs/cloudaudit.googleapis.com%2Factivity" '
            'AND protoPayload.methodName="io.k8s.core.v1.pods.create" '
            f"AND protoPayload.response.metadata.name=({quoted})"
        )
        for e in logging_read(query, lead, utc_end):
            md = e.get("protoPayload", {}).get("response", {}).get("metadata", {})
            if md.get("name"):
                labels[md["name"]] = md.get("labels") or {}
    return labels


def step_10_gke_events(utc_start: str, utc_end: str, step_01: dict) -> dict:
    cluster_query = (
        'resource.type="k8s_cluster" '
        'AND log_name=~"logs/events" '
        'AND resource.labels.cluster_name="autopilot-cluster-dagster-hybrid-1" '
        'AND jsonPayload.involvedObject.namespace="dagster-cloud" '
        'AND jsonPayload.reason=("ScaleUpFailed" OR "BackoffLimitExceeded" '
        'OR "NodeNotReady" OR "FailedCreate" OR "FailedScheduling")'
    )
    pod_query = (
        'resource.type="k8s_pod" '
        'AND resource.labels.cluster_name="autopilot-cluster-dagster-hybrid-1" '
        'AND resource.labels.namespace_name="dagster-cloud" '
        'AND jsonPayload.reason=("Preempted" OR "Evicted" OR "OOMKilling" '
        'OR "Preempting" OR "BackOff")'
    )
    cluster = logging_read(cluster_query, utc_start, utc_end)
    pod = logging_read(pod_query, utc_start, utc_end)
    failed_ids = {f.get("runId") for f in step_01.get("failures", []) if f.get("runId")}
    success_ids = set(step_01.get("successRunIds", []) or [])
    step_pods = [
        n
        for e in pod
        if (
            n := e.get("resource", {}).get("labels", {}).get("pod_name") or ""
        ).startswith("dagster-step-")
    ]
    step_labels: dict[str, dict] = {}
    step_lookup_error = None
    if step_pods:
        # Enrichment only: a failed lookup leaves step pods unattributed.
        try:
            step_labels = _step_pod_labels(step_pods, utc_start, utc_end)
        except (RuntimeError, httpx.HTTPError) as exc:
            step_lookup_error = str(exc)[:300]
    step_run_ids = {
        n: lb["dagster/run-id"]
        for n, lb in step_labels.items()
        if "dagster/run-id" in lb
    }
    pod_events = []
    for e in pod:
        pod_name = e.get("resource", {}).get("labels", {}).get("pod_name")
        run_id, run_status = _attribute_pod_event(
            pod_name, failed_ids, success_ids, step_run_ids
        )
        pod_events.append(
            {
                "timestamp": e["timestamp"],
                "timestampEt": to_et(
                    datetime.fromisoformat(
                        e["timestamp"].replace("Z", "+00:00")
                    ).timestamp()
                ),
                "podName": pod_name,
                "reason": e.get("jsonPayload", {}).get("reason"),
                "message": e.get("jsonPayload", {}).get("message"),
                "runId": run_id,
                "runStatus": run_status,
                "stepKey": step_labels.get(pod_name or "", {}).get("dagster/op"),
            }
        )
    return {
        "stepPodLookupError": step_lookup_error,
        # Step pods the audit lookup did not find; they stay UNKNOWN.
        "stepPodsUnmatched": len(set(step_pods) - set(step_labels)),
        # At the page cap, the oldest events of the window are missing.
        "podEventsTruncated": len(pod) >= 100 * LOG_MAX_PAGES,
        "clusterEvents": [
            {
                "timestamp": e["timestamp"],
                "reason": e.get("jsonPayload", {}).get("reason"),
                "object": e.get("jsonPayload", {})
                .get("involvedObject", {})
                .get("name"),
                "message": e.get("jsonPayload", {}).get("message"),
            }
            for e in cluster
        ],
        "podEvents": pod_events,
    }


# ─── Step 11: Cloud Monitoring alerts ─────────────────────────────────────


def step_11_alerts(utc_start: str) -> dict:
    """Cloud Monitoring alert-policy violations: open now, or opened in window.

    Alerts opened in the 24 hours before the window go in `priorDay`: one that
    opened and closed just before the window start is otherwise never seen.

    Uses Monitoring rather than the Service Health API because the codespaces
    service account ADC resolves to can read Monitoring but not
    `servicehealth.events.list`. Monitoring is also the better fit: it covers
    GKE-side alerts (pod eviction, memory/CPU limit utilization) AND Google
    incidents, which reach it through the log-based `Confirmed relevant
    incidents` policy.
    """
    prior_start = (
        datetime.fromisoformat(utc_start.replace("Z", "+00:00")) - timedelta(days=1)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Follow every page: an OPEN alert older than the lookback can sort past page 1.
    alerts, token = [], None
    while True:
        params = {"pageSize": 50, "orderBy": "open_time desc"}
        if token:
            params["pageToken"] = token
        resp = httpx.get(
            f"https://monitoring.googleapis.com/v3/projects/{PROJECT_ID}/alerts",
            headers={"Authorization": f"Bearer {gcp_token()}"},
            params=params,
            timeout=30.0,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"monitoring HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        alerts.extend(data.get("alerts", []))
        token = data.get("nextPageToken")
        if not token:
            break
    out, prior = [], []
    for a in alerts:
        open_time = a.get("openTime") or ""
        if open_time >= utc_start or a.get("state") == "OPEN":
            bucket = out
        elif open_time >= prior_start:
            bucket = prior
        else:
            continue
        resource = a.get("resource") or {}
        labels = resource.get("labels") or {}
        extracted = (a.get("log") or {}).get("extractedLabels") or {}
        policy = a.get("policy") or {}
        bucket.append(
            {
                "name": a.get("name"),
                "state": a.get("state"),
                "title": policy.get("displayName") or extracted.get("title"),
                "severity": policy.get("severity"),
                "openTime": a.get("openTime"),
                "closeTime": a.get("closeTime"),
                "resourceType": resource.get("type"),
                "podName": labels.get("pod_name"),
                "metricType": (a.get("metric") or {}).get("type"),
                "reason": extracted.get("reason"),
                "message": extracted.get("message") or extracted.get("description"),
            }
        )
    return {"alerts": out, "priorDay": prior}


# ─── Step 18: Dagster+ alert notifications ────────────────────────────────

ALERT_POLICIES_QUERY = "{ alertPolicies { id name enabled eventTypes } }"

ALERT_NOTIFICATIONS_QUERY = """
query Notifications($id: String!, $cursor: String) {
  alertPolicyNotifications(alertPolicyId: $id, limit: 100, cursor: $cursor) {
    cursor
    hasMore
    results {
      __typename
      ... on JobRunAlertNotification {
        status sendTimestamp errorMessage jobName eventType runId
      }
      ... on AssetAlertNotification {
        status sendTimestamp errorMessage runId
        assetsEvents { assetKey { path } eventType }
      }
      ... on TickAlertNotification {
        status sendTimestamp errorMessage
        instigatorEvents { instigatorName codeLocationName eventType }
      }
      ... on AgentAlertNotification { status sendTimestamp errorMessage }
      ... on CodeLocationAlertNotification {
        status sendTimestamp errorMessage codeLocationName failureMessage
      }
      ... on InsightsAlertNotification {
        status sendTimestamp errorMessage metricName
      }
      ... on MetricsAlertNotification {
        status sendTimestamp errorMessage metricName
      }
    }
  }
}
"""


async def _policy_notifications(
    gql: GraphQL, policy: dict, after_epoch: float
) -> tuple[list[dict], set[str], bool]:
    """Returns (notifications in window, unhandled __typenames, truncated)."""
    out: list[dict] = []
    unhandled: set[str] = set()
    cursor = None
    for _ in range(20):  # shortcut: 2,000 notifications per policy, raise if hit
        conn = (
            await gql.query(
                ALERT_NOTIFICATIONS_QUERY, {"id": policy["id"], "cursor": cursor}
            )
        )["alertPolicyNotifications"]
        results = conn.get("results") or []
        for n in results:
            ts = n.get("sendTimestamp")
            if ts is None:
                # A union member the query has no fragment for.
                unhandled.add(n.get("__typename") or "?")
                continue
            if ts < after_epoch:
                continue
            subjects = (
                [n["jobName"]]
                if n.get("jobName")
                else [
                    "/".join(e["assetKey"]["path"]) for e in n.get("assetsEvents") or []
                ]
                or [
                    f"{e['codeLocationName']}/{e['instigatorName']}"
                    for e in n.get("instigatorEvents") or []
                ]
                or ([n["codeLocationName"]] if n.get("codeLocationName") else [])
                or ([n["metricName"]] if n.get("metricName") else [])
            )
            event_types = sorted(
                {n["eventType"]}
                if n.get("eventType")
                else {
                    e["eventType"]
                    for e in (n.get("assetsEvents") or [])
                    + (n.get("instigatorEvents") or [])
                }
            )
            out.append(
                {
                    "policy": policy["name"],
                    "kind": n["__typename"],
                    "sendTimestamp": ts,
                    "sendTimeEt": to_et(ts),
                    "status": n.get("status"),
                    "eventTypes": event_types,
                    "subjects": subjects,
                    "runId": n.get("runId"),
                    "errorMessage": n.get("errorMessage") or n.get("failureMessage"),
                }
            )
        # Newest first: stop once a page reaches back past the window start.
        stamps = [r["sendTimestamp"] for r in results if r.get("sendTimestamp")]
        cursor = conn.get("cursor")
        if (
            not conn.get("hasMore")
            or not cursor
            or min(stamps, default=0) < after_epoch
        ):
            return out, unhandled, False
    return out, unhandled, True


async def step_18_dagster_alerts(gql: GraphQL, after_epoch: float) -> dict:
    """Notifications Dagster+ alert policies sent in the window.

    These are what reached #dagster-alerts. Step 11 covers GCP Monitoring only,
    so without this step a report can say "no alerts" while Slack was posting.
    """
    policies = (await gql.query(ALERT_POLICIES_QUERY))["alertPolicies"]
    per_policy = await asyncio.gather(
        *(_policy_notifications(gql, p, after_epoch) for p in policies)
    )
    notifications = sorted(
        (n for ns, _, _ in per_policy for n in ns), key=lambda n: n["sendTimestamp"]
    )
    return {
        "notifications": notifications,
        # A disabled policy sends nothing; list what it covers so silence is
        # not misread.
        "disabledPolicies": [
            {"name": p["name"], "eventTypes": p.get("eventTypes")}
            for p in policies
            if not p.get("enabled")
        ],
        # Either one means the list above can be missing notifications.
        "unhandledKinds": sorted({k for _, u, _ in per_policy for k in u}),
        "truncatedPolicies": [
            p["name"] for p, (_, _, t) in zip(policies, per_policy, strict=True) if t
        ],
    }


# ─── Step 12: Error groups ────────────────────────────────────────────────


EXCEPTION_LINE_RE = re.compile(
    r"^([A-Za-z_][\w\.]*(?:Error|Exception|Interrupt|Warning))(?::|$)"
)
SIGTERM_EXC_CLASSES = {
    "DagsterExecutionInterruptedError",
    "KeyboardInterrupt",
    "SystemExit",
}


def _resolve_exception_line(pod_name: str, last_seen: str) -> str | None:
    """Find the bottom-of-traceback exception class on the affected pod ±2s."""
    if not pod_name or not last_seen:
        return None
    try:
        ts = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
    except ValueError:
        return None
    start = (ts - timedelta(seconds=2)).isoformat().replace("+00:00", "Z")
    end = (ts + timedelta(seconds=2)).isoformat().replace("+00:00", "Z")
    try:
        entries = logging_read(
            f'resource.labels.pod_name="{pod_name}" severity>=ERROR',
            start,
            end,
            limit=100,
        )
    except RuntimeError, httpx.HTTPError:
        return None
    candidates: list[str] = []
    # Entries arrive newest-first; walk oldest-first so the last match is newest.
    for e in reversed(entries):
        text = e.get("textPayload") or e.get("jsonPayload", {}).get("message") or ""
        for line in text.splitlines():
            stripped = line.strip()
            if EXCEPTION_LINE_RE.match(stripped):
                candidates.append(stripped[:300])
    return candidates[-1] if candidates else None


def _correlate_pod_event(
    pod_names: list[str], last_seen: str, pod_events: list[dict]
) -> dict | None:
    """Find a preemption, eviction, or OOM event on the same pod within ±10s."""
    if not pod_names or not last_seen or not pod_events:
        return None
    try:
        ts = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
    except ValueError:
        return None
    target_pods = set(pod_names)
    benign_reasons = {"Preempted", "Preempting", "Evicted", "OOMKilling"}
    for ev in pod_events:
        if ev.get("podName") not in target_pods:
            continue
        if ev.get("reason") not in benign_reasons:
            continue
        try:
            ev_ts = datetime.fromisoformat(ev["timestamp"].replace("Z", "+00:00"))
        except KeyError, ValueError:
            continue
        if abs((ev_ts - ts).total_seconds()) <= 10:
            return {
                "reason": ev.get("reason"),
                "timestamp": ev.get("timestamp"),
                "podName": ev.get("podName"),
            }
    return None


def step_12_error_groups(utc_start: str, step_10: dict) -> dict:
    token = gcp_token()
    url = f"https://clouderrorreporting.googleapis.com/v1beta1/projects/{PROJECT_ID}/groupStats"
    params = {
        "timeRange.period": "PERIOD_30_DAYS",
        "order": "LAST_SEEN_DESC",
        "pageSize": 25,
    }
    out: list[dict] = []
    page_token: str | None = None
    while True:
        if page_token:
            params["pageToken"] = page_token
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=30.0,
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"error-reporting HTTP {resp.status_code}: {resp.text[:300]}"
            )
        data = resp.json()
        for g in data.get("errorGroupStats", []):
            affected = [
                {
                    "service": (s.get("service") or ""),
                    "version": (s.get("version") or ""),
                }
                for s in (g.get("affectedServices") or [])
            ]
            out.append(
                {
                    "groupId": g.get("group", {}).get("groupId"),
                    "count": g.get("count"),
                    "firstSeenTime": g.get("firstSeenTime"),
                    "lastSeenTime": g.get("lastSeenTime"),
                    "resolutionStatus": g.get("group", {}).get(
                        "resolutionStatus", "OPEN"
                    ),
                    "exception": (g.get("representative", {}).get("message") or "")[
                        :300
                    ],
                    "affectedServices": affected,
                }
            )
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    pod_events = step_10.get("podEvents", []) or []
    events_url = f"https://clouderrorreporting.googleapis.com/v1beta1/projects/{PROJECT_ID}/events"
    for g in out:
        if g.get("resolutionStatus") != "OPEN":
            continue
        ev_resp = httpx.get(
            events_url,
            headers={"Authorization": f"Bearer {token}"},
            params={
                "groupId": g["groupId"],
                "pageSize": 1,
                "timeRange.period": "PERIOD_30_DAYS",
            },
            timeout=30.0,
        )
        recent_pod = ""
        recent_ts = g.get("lastSeenTime", "")
        if ev_resp.status_code < 400:
            events = ev_resp.json().get("errorEvents", []) or []
            if events:
                recent_pod = (events[0].get("serviceContext") or {}).get(
                    "version"
                ) or ""
                recent_ts = events[0].get("eventTime") or recent_ts
        g["mostRecentPod"] = recent_pod
        g["mostRecentEventTime"] = recent_ts
        g["exceptionLine"] = _resolve_exception_line(recent_pod, recent_ts)
        g["correlatedPodEvent"] = _correlate_pod_event(
            [recent_pod] if recent_pod else [], recent_ts, pod_events
        )
        exc = g.get("exceptionLine") or ""
        exc_class = exc.split(":")[0].split(".")[-1] if exc else ""
        if exc_class in SIGTERM_EXC_CLASSES:
            g["category"] = "sigterm_during_import"
        elif g["correlatedPodEvent"]:
            g["category"] = "preemption_artifact"
        else:
            g["category"] = "unclassified"
    in_window = [
        g
        for g in out
        if (g.get("lastSeenTime") or "") >= utc_start
        and g.get("resolutionStatus") == "OPEN"
    ]
    stale_open = [
        g
        for g in out
        if (g.get("lastSeenTime") or "") < utc_start
        and g.get("resolutionStatus") == "OPEN"
    ]
    return {"groups": out, "buckets": {"inWindow": in_window, "staleOpen": stale_open}}


# ─── Step 13: OOM drill-down ──────────────────────────────────────────────


def step_13_oom_metrics(step_01: dict, _utc_end: str) -> dict:
    oom_runs = [
        f
        for f in step_01.get("failures", [])
        if f.get("category") == "Node OOM/eviction"
    ]
    if not oom_runs:
        return {"skipped": True, "reason": "no OOM/eviction failures"}
    token = gcp_token()
    url = f"https://monitoring.googleapis.com/v3/projects/{PROJECT_ID}/timeSeries"
    out = []
    for run in oom_runs:
        start_iso = (
            datetime.fromtimestamp(run["startTime"] - 300, tz=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )
        end_iso = (
            datetime.fromtimestamp(
                (run.get("endTime") or run["startTime"]) + 300, tz=UTC
            )
            .isoformat()
            .replace("+00:00", "Z")
        )
        params = {
            "filter": f'metric.type="kubernetes.io/container/memory/used_bytes" AND resource.labels.pod_name=starts_with("dagster-run-{run["runId"]}")',
            "interval.startTime": start_iso,
            "interval.endTime": end_iso,
            "aggregation.alignmentPeriod": "60s",
            "aggregation.perSeriesAligner": "ALIGN_MAX",
        }
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=30.0,
        )
        if resp.status_code >= 400:
            out.append({"runId": run["runId"], "error": f"HTTP {resp.status_code}"})
            continue
        series = resp.json().get("timeSeries", [])
        peaks = [
            max(
                (
                    float(
                        p["value"].get("int64Value")
                        or p["value"].get("doubleValue")
                        or 0
                    )
                    for p in s.get("points", [])
                ),
                default=0,
            )
            for s in series
        ]
        out.append({"runId": run["runId"], "peakBytes": max(peaks, default=0)})
    return {"oomRuns": out}


# ─── Driver ───────────────────────────────────────────────────────────────


POD_EVENT_CATEGORY = {
    "Preempted": "Preemption/Interrupt",
    "Preempting": "Preemption/Interrupt",
    "Evicted": "Node OOM/eviction",
    "OOMKilling": "Node OOM/eviction",
}


def reclassify_from_pod_events(step_01: dict, step_10: dict) -> None:
    """Relabel Unclassified failures whose own pod was preempted or evicted.

    A run whose pod GKE removed often ends "marked as failed from outside the
    execution context" with no other message, so only the pod event shows why.
    """
    reasons: dict[str, str] = {}
    for e in step_10.get("podEvents", []):
        if e.get("runId") and e.get("reason") in POD_EVENT_CATEGORY:
            reasons.setdefault(e["runId"], e["reason"])
    for f in step_01.get("failures", []):
        if f.get("category") == "Unclassified" and f.get("runId") in reasons:
            f["podEventReason"] = reasons[f["runId"]]
            f["category"] = POD_EVENT_CATEGORY[reasons[f["runId"]]]


# A step whose parent errored runs on an empty stand-in and still reports ok,
# so re-running the parent must re-run it too.
STEP_PARENTS = {
    "step_02_retries": "step_01_failed_runs",
    "step_08_agent_pod_churn": "step_07_agents",
    "step_10_gke_events": "step_01_failed_runs",
    "step_12_error_groups": "step_10_gke_events",
    "step_13_oom_metrics": "step_01_failed_runs",
}


def retry_set(artifact: dict[str, Any]) -> set[str]:
    """Steps --retry-errored re-runs: errored ones plus their dependents.

    A step-10 audit lookup that hit the logging quota leaves step pods
    unattributed without erroring the step, so it counts as errored too.
    """
    rerun = {
        k
        for k, v in artifact.items()
        if k.startswith("step_")
        and (not isinstance(v, dict) or "error" in v or v.get("stepPodLookupError"))
    }
    while grown := {c for c, p in STEP_PARENTS.items() if p in rerun} - rerun:
        rerun |= grown
    return rerun


async def main() -> None:
    parser = argparse.ArgumentParser()
    window = parser.add_mutually_exclusive_group()
    window.add_argument("--hours", type=int)
    window.add_argument("--since", help="YYYY-MM-DD; window starts 5pm ET that date")
    window.add_argument(
        "--retry-errored",
        action="store_true",
        help="re-run only the steps that errored in the existing artifact, same window",
    )
    args = parser.parse_args()

    if args.retry_errored:
        if not OUTPUT_PATH.exists():
            parser.error(f"no {OUTPUT_PATH}; run without --retry-errored")
        artifact: dict[str, Any] = json.loads(OUTPUT_PATH.read_text())
        epoch, utc_start, utc_end = (
            artifact["window"][k] for k in ("epoch", "utc_start", "utc_end")
        )
    else:
        epoch, utc_start, utc_end = compute_window(args)
        artifact = {
            "window": {"epoch": epoch, "utc_start": utc_start, "utc_end": utc_end},
        }
    print(f"Window: {utc_start} → {utc_end} (epoch {epoch:.0f})", file=sys.stderr)

    rerun = retry_set(artifact) if args.retry_errored else None

    def keep(name: str) -> bool:
        return rerun is not None and name in artifact and name not in rerun

    async def run_step(name: str, coro: Any) -> None:
        if keep(name):
            coro.close()
            print(f"  {name}: kept", file=sys.stderr)
            return
        try:
            artifact[name] = await coro
            print(f"  {name}: ok", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            artifact[name] = {"error": f"{type(exc).__name__}: {exc}"}
            print(f"  {name}: FAILED — {exc}", file=sys.stderr)

    def run_sync(name: str, fn: Any, *args: Any) -> None:
        if keep(name):
            print(f"  {name}: kept", file=sys.stderr)
            return
        try:
            artifact[name] = fn(*args)
            print(f"  {name}: ok", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            artifact[name] = {"error": f"{type(exc).__name__}: {exc}"}
            print(f"  {name}: FAILED — {exc}", file=sys.stderr)

    gql = GraphQL(get_token())
    try:
        # Phase A — independent Dagster GraphQL queries in parallel.
        await asyncio.gather(
            run_step("step_01_failed_runs", step_01_failed_runs(gql, epoch)),
            run_step("step_07_agents", step_07_agents(gql, epoch)),
            run_step("step_09_daemons", step_09_daemons(gql)),
            run_step("step_14_queued_runs", step_14_queued(gql, epoch)),
            run_step("step_15_backfills", step_15_backfills(gql, epoch)),
            run_step("step_04_freshness", step_04_freshness(gql, epoch)),
            run_step("step_16_asset_checks", step_16_asset_checks(gql, epoch)),
            run_step("step_17_degraded_assets", step_17_degraded_assets(gql, epoch)),
            run_step("step_18_dagster_alerts", step_18_dagster_alerts(gql, epoch)),
        )
        # Workspace once for steps 3, 5, 6.
        ws_error: Exception | None = None
        try:
            locations = await fetch_workspace(gql)
        except Exception as exc:  # noqa: BLE001
            print(f"  workspace fetch FAILED — {exc}", file=sys.stderr)
            locations, ws_error = [], exc

        async def fail_ws() -> dict:
            raise RuntimeError(f"workspace fetch: {ws_error}")

        def ws(coro: Any) -> Any:
            # Empty locations would report ok with no data; record the error so
            # the gate and --retry-errored see it.
            if ws_error is None:
                return coro
            coro.close()
            return fail_ws()

        # Phase B — depends on step 1 (retries) + workspace (3, 5, 6).
        s1 = artifact.get("step_01_failed_runs", {})
        await asyncio.gather(
            run_step(
                "step_02_retries", step_02_retries(gql, s1 if "error" not in s1 else {})
            ),
            run_step(
                "step_03_sensor_ticks", ws(step_03_sensor_ticks(gql, epoch, locations))
            ),
            run_step(
                "step_05_load_failures", ws(step_05_load_failures(gql, locations))
            ),
            run_step(
                "step_06_schedule_ticks",
                ws(step_06_schedule_ticks(gql, epoch, locations)),
            ),
        )
    finally:
        await gql.aclose()

    # GCP-side steps (sync REST, authenticated with ADC).
    s7 = artifact.get("step_07_agents", {})
    run_sync(
        "step_08_agent_pod_churn",
        step_08_agent_pod_churn,
        utc_start,
        utc_end,
        s7 if "error" not in s7 else {"agents": []},
    )
    run_sync(
        "step_10_gke_events",
        step_10_gke_events,
        utc_start,
        utc_end,
        s1 if "error" not in s1 else {"failures": [], "successRunIds": []},
    )
    run_sync("step_11_alerts", step_11_alerts, utc_start)
    s10 = artifact.get("step_10_gke_events", {})
    if "error" not in s1 and "error" not in s10:
        reclassify_from_pod_events(s1, s10)
    run_sync(
        "step_12_error_groups",
        step_12_error_groups,
        utc_start,
        s10 if "error" not in s10 else {"podEvents": []},
    )
    run_sync(
        "step_13_oom_metrics",
        step_13_oom_metrics,
        s1 if "error" not in s1 else {"failures": []},
        utc_end,
    )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(artifact, indent=2, default=str))
    print(f"Wrote {OUTPUT_PATH}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
