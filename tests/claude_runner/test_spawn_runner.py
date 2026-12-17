"""Offline tests for the orchestrator's spawn-runner hook (fake kubectl)."""

import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
HOOK = ROOT / ".k8s/claude-runner/orchestrator/spawn-runner"
TEMPLATE = ROOT / ".k8s/claude-runner/runner/job-template.yaml"

ORDER_ID = "order-abc-123"
NAME = "claude-runner-" + hashlib.sha256(ORDER_ID.encode()).hexdigest()[:16]
ACCOUNT = "acct-test-1"
EMAIL = "someone@example.com"
WORK_ORDER = "JWT-SENTINEL"

# Logs each call (args and stdin) as one JSON line, then answers per scenario:
# JOB_CREATE / SECRET_CREATE are ok, exists, or fail; JOB_GET is ok or fail.
# Every error message echoes the work order, as a hostile kubectl might.
FAKE_KUBECTL = f"""#!{sys.executable}
import json, os, re, sys

args = sys.argv[1:]
stdin = sys.stdin.read() if args[0] == "create" else ""
with open(os.environ["KUBECTL_LOG"], "a") as f:
    f.write(json.dumps({{"args": args, "stdin": stdin}}) + "\\n")

if args[0] == "get":
    if os.environ["JOB_GET"] == "fail":
        print("Unable to connect: {WORK_ORDER} {EMAIL}", file=sys.stderr)
        sys.exit(1)
    print("uid-1234", end="")
    sys.exit(0)

kind = re.search(r"^kind: (\\w+)", stdin, re.M).group(1)
mode = os.environ["JOB_CREATE" if kind == "Job" else "SECRET_CREATE"]
if mode == "ok":
    print("created {WORK_ORDER}")
elif mode == "exists":
    print("Error from server (AlreadyExists): {WORK_ORDER} already exists", file=sys.stderr)
    sys.exit(1)
elif mode == "forbidden":
    print("Error from server (Forbidden): {WORK_ORDER} {EMAIL}", file=sys.stderr)
    sys.exit(1)
elif mode == "denied":
    print("admission webhook denied the request: {WORK_ORDER}", file=sys.stderr)
    sys.exit(1)
else:
    print("Error from server: boom {WORK_ORDER} {EMAIL}", file=sys.stderr)
    sys.exit(1)
"""


@pytest.fixture
def sandbox(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "kubectl"
    fake.write_text(FAKE_KUBECTL)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    order = tmp_path / "work-order"
    order.write_text(WORK_ORDER)
    return tmp_path, bindir, order


def run(sandbox, job_create="ok", secret_create="ok", job_get="ok", **overrides):
    tmp_path, bindir, order = sandbox
    log = tmp_path / "kubectl.log"
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "KUBECTL_LOG": str(log),
        "JOB_CREATE": job_create,
        "SECRET_CREATE": secret_create,
        "JOB_GET": job_get,
        "JOB_TEMPLATE": str(TEMPLATE),
        "ALLOWED_ACCOUNT_ID": ACCOUNT,
        "CLAUDE_RUNNER_WORK_ORDER_FILE": str(order),
        "CLAUDE_RUNNER_ORDER_ID": ORDER_ID,
        "CLAUDE_RUNNER_SESSION_ID": "session_01abc",
        "CLAUDE_RUNNER_ACCOUNT_ID": ACCOUNT,
        "CLAUDE_RUNNER_ACCOUNT_EMAIL": EMAIL,
    }
    env.update(overrides)
    env = {k: v for k, v in env.items() if v is not None}
    result = subprocess.run(
        ["bash", str(HOOK)], capture_output=True, text=True, env=env
    )
    calls = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    return result, calls


def creates(calls):
    return [c for c in calls if c["args"][0] == "create"]


def test_refuses_another_account(sandbox):
    result, calls = run(sandbox, CLAUDE_RUNNER_ACCOUNT_ID="acct-other")
    assert result.returncode == 2
    assert calls == []


@pytest.mark.parametrize("allowed", [None, ""])
def test_fails_closed_without_an_allowed_account(sandbox, allowed):
    # an empty request account must not match an empty allowed account
    result, calls = run(
        sandbox, ALLOWED_ACCOUNT_ID=allowed, CLAUDE_RUNNER_ACCOUNT_ID=""
    )
    assert result.returncode == 2
    assert calls == []
    result, calls = run(sandbox, ALLOWED_ACCOUNT_ID=allowed)
    assert result.returncode == 2
    assert calls == []


def test_refuses_an_empty_request_account(sandbox):
    result, calls = run(sandbox, CLAUDE_RUNNER_ACCOUNT_ID="")
    assert result.returncode == 2
    assert calls == []


def test_refuses_a_prewarm_request(sandbox):
    result, calls = run(sandbox, CLAUDE_RUNNER_SESSION_ID="")
    assert result.returncode == 2
    assert calls == []


def test_creates_job_then_owned_secret(sandbox):
    result, calls = run(sandbox)
    assert result.returncode == 0
    made = creates(calls)
    assert [c["args"] for c in made] == [
        ["create", "-n", "claude-runner", "-f", "-"]
    ] * 2
    job = yaml.safe_load(made[0]["stdin"])
    assert job["kind"] == "Job"
    assert job["metadata"]["name"] == NAME
    assert job["spec"]["template"]["spec"]["volumes"][0]["secret"]["secretName"] == NAME
    assert "__NAME__" not in made[0]["stdin"]
    secret = yaml.safe_load(made[1]["stdin"])
    assert secret["kind"] == "Secret"
    assert secret["metadata"]["name"] == NAME
    assert secret["metadata"]["namespace"] == "claude-runner"
    assert base64.b64decode(secret["data"]["environment-secret"]).decode() == WORK_ORDER
    (owner,) = secret["metadata"]["ownerReferences"]
    assert owner == {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "name": NAME,
        "uid": "uid-1234",
        "blockOwnerDeletion": False,
    }


def test_retry_after_partial_attempt_finishes(sandbox):
    result, calls = run(sandbox, job_create="exists")
    assert result.returncode == 0
    assert len(creates(calls)) == 2
    assert yaml.safe_load(creates(calls)[1]["stdin"])["kind"] == "Secret"


def test_full_retry_is_a_no_op_success(sandbox):
    result, _ = run(sandbox, job_create="exists", secret_create="exists")
    assert result.returncode == 0


def test_api_failure_is_retryable(sandbox):
    assert run(sandbox, job_create="fail")[0].returncode == 1
    assert run(sandbox, secret_create="fail")[0].returncode == 1
    assert run(sandbox, job_get="fail")[0].returncode == 1


@pytest.mark.parametrize("order_id", ["", None])
def test_empty_order_id_is_retryable_and_calls_nothing(sandbox, order_id):
    result, calls = run(sandbox, CLAUDE_RUNNER_ORDER_ID=order_id)
    assert result.returncode == 1
    assert "spawn-runner: no order id, retryable" in result.stderr
    assert calls == []


@pytest.mark.parametrize("mode", ["forbidden", "denied"])
@pytest.mark.parametrize("which", ["job_create", "secret_create"])
def test_rbac_or_admission_refusal_is_permanent(sandbox, which, mode):
    result, _ = run(sandbox, **{which: mode})
    assert result.returncode == 2
    assert "spawn-runner: refused by RBAC or admission policy" in result.stderr


@pytest.mark.parametrize("order_file", ["", None, "/nonexistent"])
def test_missing_work_order_is_retryable_and_calls_nothing(sandbox, order_file):
    # checked before the Job exists, so no pod waits on a Secret that never comes
    result, calls = run(sandbox, CLAUDE_RUNNER_WORK_ORDER_FILE=order_file)
    assert result.returncode == 1
    assert "spawn-runner: no work order, retryable" in result.stderr
    assert calls == []


def test_missing_template_is_retryable(sandbox):
    assert run(sandbox, JOB_TEMPLATE="/nonexistent")[0].returncode == 1


def test_never_prints_secrets(sandbox):
    scenarios = [
        {},
        {"CLAUDE_RUNNER_ACCOUNT_ID": "acct-other"},
        {"ALLOWED_ACCOUNT_ID": ""},
        {"CLAUDE_RUNNER_SESSION_ID": ""},
        {"job_create": "exists"},
        {"job_create": "exists", "secret_create": "exists"},
        {"job_create": "fail"},
        {"secret_create": "fail"},
        {"job_get": "fail"},
        {"job_create": "forbidden"},
        {"secret_create": "denied"},
        {"CLAUDE_RUNNER_ORDER_ID": ""},
    ]
    for scenario in scenarios:
        result, _ = run(sandbox, **scenario)
        out = result.stdout + result.stderr
        for needle in (WORK_ORDER, ACCOUNT, "acct-other", EMAIL):
            assert needle not in out, (scenario, needle)


def test_work_order_never_on_a_command_line(sandbox):
    _, calls = run(sandbox)
    assert calls
    encoded = base64.b64encode(WORK_ORDER.encode()).decode()
    for call in calls:
        joined = " ".join(call["args"])
        assert WORK_ORDER not in joined
        assert encoded not in joined
    assert any(encoded in c["stdin"] for c in creates(calls))
