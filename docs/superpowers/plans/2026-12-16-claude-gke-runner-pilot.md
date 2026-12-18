# Claude Code runner pilot on GKE Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Build the images, Kubernetes manifests, and GCP setup scripts that let
an on-demand Claude Code orchestrator start one locked-down GKE runner pod per
`teamster` session, without the environment key ever reaching a session.

**Architecture:** An orchestrator Deployment in namespace `claude-orchestrator`
holds the environment key and runs a `spawn-runner` hook for each queued
session. The hook checks the account, then creates a Job in `claude-runner` and
a Secret holding that session's single-use work order. The Job runs
`claude self-hosted-runner` from an image built on the devcontainer base (Claude
binary, managed settings, prebuilt Python environment, baked dbt packages),
sandboxed with gVisor, behind a default-deny NetworkPolicy and an FQDN
allowlist. Sessions reach sources only through the credential proxies in
`claude-proxies` (already merged). Shell scripts under `.gcloud/claude-runner/`
hold every cloud step for Charlie to run.

**Tech Stack:** Docker (BuildKit), Kubernetes manifests, GKE Autopilot, GKE FQDN
network policy, Workload Identity, Cloud Build, Artifact Registry, bash,
`kubectl` (inside the orchestrator image only), pytest + PyYAML for offline
tests.

**Spec:** `docs/superpowers/specs/2026-12-16-claude-gke-runner-pilot-design.md`,
including its _Revision 2026-12-16: on-demand runners_ section, which overrides
the original _Secrets_ and _Runner and image_ sections. Proxies:
`2026-12-16-claude-runner-credential-proxies-design.md`, built and merged in
#6851; their folder guide is `.k8s/claude-runner/CLAUDE.md`.

Runner facts come from the self-hosted environments docs. Read the page before
relying on a flag:

- https://code.claude.com/docs/en/self-hosted-environments-reference.md (runner
  and orchestrator flags)
- https://code.claude.com/docs/en/self-hosted-environments-configuration.md
  (_On-demand runners_, _The spawn-runner hook_, `--exec-path`)
- https://code.claude.com/docs/en/self-hosted-environments-deploy.md (image,
  network, shutdown, hardening)

## Global Constraints

- The environment key exists only in namespace `claude-orchestrator`. No
  manifest, image, or Job template under `claude-runner` references it.
- No source credential in the runner pod except the PowerSchool Oracle login
  (proxies spec). The runner pod also mounts its own session's work order.
- Runner egress, port 443 only: `api.anthropic.com`, `pypi.org`,
  `files.pythonhosted.org`, `bigquery.googleapis.com`, `oauth2.googleapis.com`,
  `sts.googleapis.com`. Plus kube-dns, the 7 proxies, and the GKE metadata
  server for Workload Identity. Nothing else; no vendor host; no git host.
- Orchestrator egress: `api.anthropic.com:443`, kube-dns, and the cluster API
  server. No ingress to it from any namespace.
- Runner flags: `--capacity 1`, `--lock-to-account REPLACE_ME_ACCOUNT_ID`,
  `--use-anthropic-git-proxy`, `--kill-session-after-min 480`,
  `--release-idle-session-min 30`, `--confine-repo-settings warn` (then
  `enforce`), `--base-dir /var/lib/claude-runner`,
  `--repository-folder TEAMSchools/teamster=/workspaces/teamster`,
  `--exec-path /usr/local/bin/claude-session-wrapper`.
  `--push-outcome-on-release` is NOT used (Charlie's call: it needs direct
  `github.com` egress).
- Orchestrator flags: `--environment-secret-file`, `--hooks-dir`,
  `--min-idle 0`, `--expected-spawn-seconds 600`.
- Claude Code CLI v2.1.328 or later in both images; git 2.32 or later in the
  runner image.
- Runner pod: `automountServiceAccountToken: false`, non-root UID 1000, all
  capabilities dropped, `allowPrivilegeEscalation: false`,
  `runtimeClassName: gvisor`, `terminationGracePeriodSeconds` of at least 110.
- RBAC: one Role in `claude-runner` granting the orchestrator's service account
  `create` on `jobs` and `secrets` and `get` on `jobs`. Nothing else, anywhere.
- Admission: a `ValidatingAdmissionPolicy` denies any Job in `claude-runner`
  that differs from the template in image (`REPLACE_ME_RUNNER_IMAGE`, by
  digest), service account, `runtimeClassName`, token automount, security
  context, or volume types (Secret volumes only; no host namespaces, hostPath,
  or privileged containers). RBAC cannot limit what a Job contains; this does.
- Image builds run as a dedicated build service account, never Cloud Build's
  default one.
- Account check: the hook compares `CLAUDE_RUNNER_ACCOUNT_ID` with
  `REPLACE_ME_ACCOUNT_ID` (an account ID, never an email). The hook never prints
  the work order, the email, or the account ID.
- GCP service account: BigQuery job user on `teamster-332318` (its only
  project-level role), data editor on its own `zz_claude_runner_*` dev datasets,
  data viewer on prod datasets. No Cloud Storage roles. Only the runner's
  Kubernetes service account maps to it.
- The runner image has no `sudo`, no `op`, no `gcloud`, no `gh`, and runs
  `scripts/install-claude-managed-settings.sh` as root at build time.
- Claude never runs `gcloud`, `kubectl`, `op`, `docker`, or `helm`. Part B is a
  hand-off to Charlie.
- Run tests with `uv run pytest <path>`; never bare `uv run pytest`.

## Review Focus

1. The hook gets a second request with the same `CLAUDE_RUNNER_ORDER_ID` (the
   docs say to be idempotent): it must exit 0 without a second Job, and a
   partial first attempt (Job created, Secret not) must finish on retry. Test in
   Task 3.
2. Any hook failure path leaks the work order, email, or account ID into stdout
   or stderr, which go to the orchestrator log. Test in Task 3.
3. A loosened policy or RBAC (extra egress host, a vendor host, `0.0.0.0/0`, a
   wider Role verb or resource, a ClusterRole, a dropped admission check) must
   fail an invariant test. Tests in Tasks 2 and 4.
4. A branch whose `packages.yml` differs from the image: `dbt deps` fails loudly
   (read-only packages), and the wrapper still starts the session; the wrapper
   passes stdin, args, and exit code through untouched. Test in Task 1.
5. Cluster nodes with public IPs leave from their own addresses, not the NAT,
   and vendors refuse them: the cluster script must create private nodes. Test
   in Task 5.

## Rulings carried into this plan

- On-demand runners replace the fixed runner (spec revision, Charlie's call,
  2026-12-16).
- `--push-outcome-on-release` dropped; dbt packages baked into the image
  (Charlie's call, 2026-12-16).
- Secrets come from `OnePasswordItem`s synced by the operator the proxies plan
  installs: the environment key in `claude-orchestrator`, the Oracle login in
  `claude-runner` (Charlie's call, 2026-12-16). Work-order Secrets are created
  at runtime by the hook, one per Job, and deleted with it through an owner
  reference.
- Hook naming: Job and Secret are both
  `claude-runner-<first 16 hex of sha256(CLAUDE_RUNNER_ORDER_ID)>`, so a retry
  finds the same objects.
- Job template: baked into the orchestrator image from
  `.k8s/claude-runner/runner/job-template.yaml`, so the template the tests check
  is the one that runs. A template change needs an orchestrator image rebuild.
- Pre-warm requests (empty `CLAUDE_RUNNER_SESSION_ID`) are refused with exit 2.
  `--min-idle 0` means none should arrive.
- `--expected-spawn-seconds 600`: a cold Autopilot pod plus a large image pull
  under gVisor can take minutes. Tune it from acceptance timings.
- Session user: the base image's `vscode` user (UID 1000). The Python
  environment lives at `/opt/teamster-venv` (`UV_PROJECT_ENVIRONMENT`), outside
  the checkout, so the image prebuilds it.
- dbt packages: the build runs `dbt deps` in a copy at `/workspaces/teamster`
  (so local-package symlinks resolve against the real checkout path), moves each
  `dbt_packages` to `/opt/dbt-packages/<project>`, root-owned and read-only, and
  deletes the copy. The `--exec-path` wrapper links them into each session's
  checkout. `--repository-folder` rules out a `checkout` hook.
- Sandbox: `runtimeClassName: gvisor` on the runner pod only (proxies spec, _GKE
  Sandbox_). If Autopilot or the FQDN policy rejects it, Part B falls back to a
  separate compute class and records the result.
- API server egress: an `ipBlock` for the control plane's private endpoint,
  `REPLACE_ME_CONTROL_PLANE_IP/32` port 443, filled in Part B. Unverified on
  Dataplane V2; acceptance checks the hook can reach it.
- Dev datasets: `GITHUB_USER=claude_runner`, so dbt dev schemas are
  `zz_claude_runner_<project>` (`.dbt/profiles.yml`).
- Project ID: `REPLACE_ME_PILOT_PROJECT` in every script, set once at the top.
- Wider than least privilege, by Charlie's choice, and listed for Compliance:
  - Copies of prod's logins for Illuminate, PowerSchool, and Renaissance. A
    session can change the Postgres or Oracle password (locking out Dagster
    prod) and can write over SFTP. Least privilege would be read-only pilot
    logins from each vendor.
  - Read access to every prod BigQuery dataset, student PII included, which
    `--defer` builds need. With git push and the dev datasets, a session can
    copy that data out of prod.

---

### Task 1: Runner image and session wrapper

**Files:**

- Create: `.k8s/claude-runner/runner/Dockerfile`,
  `.k8s/claude-runner/runner/Dockerfile.dockerignore`,
  `.k8s/claude-runner/runner/session-wrapper.sh`
- Test: `tests/claude_runner/test_session_wrapper.py`,
  `tests/claude_runner/test_runner_image.py`

**Interfaces:**

- Produces: image `claude-runner` (built in Part B), entrypoint `claude`, user
  `vscode` (UID 1000), wrapper at `/usr/local/bin/claude-session-wrapper`,
  writable `/workspaces` and `/var/lib/claude-runner`, venv at
  `/opt/teamster-venv`, packages at `/opt/dbt-packages/<project>`.
- `session-wrapper.sh` reads `TEAMSTER_REPO_DIR` (default
  `/workspaces/teamster`) and `DBT_PACKAGES_DIR` (default `/opt/dbt-packages`),
  overridable for tests only, then `exec "$CLAUDE_RUNNER_CLAUDE_BIN" "$@"`.

- [ ] **Step 1: Read the docs pages named in the header** for `--exec-path`, the
      deploy Dockerfile, and the binary download URL. Note any difference from
      this task in the report.

- [ ] **Step 2: Write the failing wrapper tests.** Run the script with `bash`, a
      temp repo dir, a temp packages dir, and a fake `CLAUDE_RUNNER_CLAUDE_BIN`
      that echoes its args and stdin and exits 7.

```python
def test_links_baked_packages_into_each_project(tmp_path): ...
    # src/dbt/kipptaf/dbt_packages -> <pkgs>/kipptaf after the run
def test_leaves_an_existing_dbt_packages_alone(tmp_path): ...
def test_skips_a_project_the_checkout_lacks(tmp_path): ...
def test_passes_args_stdin_and_exit_code_through(tmp_path): ...
    # args "a b" and stdin "ping" reach the child; wrapper exits 7
def test_starts_the_session_when_linking_fails(tmp_path): ...
    # repo dir read-only: child still runs, a warning goes to stderr
```

- [ ] **Step 3: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_session_wrapper.py -v`. Expected:
      FAIL (script missing).

- [ ] **Step 4: Write `session-wrapper.sh`.** `set -u` only (never `-e`: a link
      failure must not stop the session). The last line is the `exec`.

- [ ] **Step 5: Write the failing image tests** (parse the Dockerfile text):

```python
def test_base_and_tools_are_pinned_by_digest(): ...   # every FROM / COPY --from has @sha256:
def test_claude_version_floor(): ...                   # ARG CLAUDE_CODE_VERSION default >= 2.1.328
def test_installs_managed_settings_as_root(): ...      # runs scripts/install-claude-managed-settings.sh before USER
def test_removes_sudo_and_never_installs_op_gcloud_gh(): ...
def test_runs_as_vscode(): ...                          # final USER vscode
def test_dockerignore_is_an_allowlist(): ...            # first pattern "*"; every COPY source re-included; no dotenv/key pattern re-included
```

- [ ] **Step 6: Write the Dockerfile and its `.dockerignore`.**

  - Build context is the repo root. Base
    `mcr.microsoft.com/devcontainers/python:3.14` pinned by digest (fetch it
    through the registry HTTP API with curl; no docker here).
  - Claude binary from
    `https://downloads.claude.ai/claude-code-releases/${CLAUDE_CODE_VERSION}/linux-x64/claude`.
  - uv copied from `ghcr.io/astral-sh/uv` pinned by digest.
  - System git config for `user.name`, `user.email`, `safe.directory '*'` (the
    git proxy replaces `~/.gitconfig`).
  - Remove `/etc/sudoers.d/*` and purge `sudo`.
  - The repo has no `.dockerignore`, and the root context can hold dotenv files
    and credentials. `Dockerfile.dockerignore` is an allowlist: `*` first, then
    `!` only the paths the build copies.

- [ ] **Step 7: Run all Task 1 tests and lint.** Run:
      `uv run pytest tests/claude_runner/test_session_wrapper.py tests/claude_runner/test_runner_image.py -v`
      and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/claude-runner/runner tests/claude_runner </dev/null`.
      Expected: all PASS, no lint issues. The image build moves to Part B.

- [ ] **Step 8: Commit.**

```bash
git add .k8s/claude-runner/runner tests/claude_runner/test_session_wrapper.py tests/claude_runner/test_runner_image.py
git commit -m "feat(claude): add the self-hosted runner image"
```

### Task 2: Runner namespace, Job template, and invariant tests

**Files:**

- Create, under `.k8s/claude-runner/runner/`: `namespace.yaml` (namespace plus
  default-deny), `serviceaccount.yaml`, `onepassword-items.yaml`, `egress.yaml`
  (NetworkPolicy plus FQDNNetworkPolicy), `job-template.yaml`
- Test: `tests/claude_runner/test_runner_manifests.py`

**Interfaces:**

- Consumes: Task 1 image paths; proxy ports from `.k8s/claude-runner/proxies/`
  (`overgrad-proxy` 8080, `deanslist-proxy` 8080, `directory-proxy` 8080,
  `renlearn-sftp` 2222, `illuminate-pg` 6432, `ldap-proxy` 1389, `ps-tunnel`
  1521). The proxies' ingress already admits pods labeled
  `app.kubernetes.io/name: claude-runner` in namespace `claude-runner`.
- Produces for Task 3:
  - `job-template.yaml`: one `batch/v1` Job whose `metadata.name` is the literal
    `__NAME__`, and whose pod mounts Secret `__NAME__` (key
    `environment-secret`) read-only at `/etc/claude/work-order`. The hook
    replaces `__NAME__` and nothing else.
  - KSA `claude-runner` annotated for Workload Identity with
    `claude-runner@REPLACE_ME_PILOT_PROJECT.iam.gserviceaccount.com`.
  - `OnePasswordItem` `claude-runner-powerschool-oracle`.

- [ ] **Step 1: Write the failing invariant tests.** Load every YAML under
      `.k8s/claude-runner/runner/`. Reuse the loader and `selects` helpers from
      `test_proxy_manifests.py` where they fit; do not copy them.

```python
ALLOWED_FQDNS = {"api.anthropic.com", "pypi.org", "files.pythonhosted.org",
                 "bigquery.googleapis.com", "oauth2.googleapis.com", "sts.googleapis.com"}
PROXY_PORTS = {"overgrad-proxy": 8080, "deanslist-proxy": 8080, "directory-proxy": 8080,
               "renlearn-sftp": 2222, "illuminate-pg": 6432, "ldap-proxy": 1389, "ps-tunnel": 1521}

def test_no_secret_rbac_or_deployment_objects(): ...  # no Secret, Role(Binding), ClusterRole(Binding), Deployment
def test_only_onepassword_item_is_oracle(): ...       # exactly 1, named claude-runner-powerschool-oracle
def test_nothing_references_the_environment_key(): ... # no "claude-runner-environment-secret" anywhere under runner/
def test_pod_mounts_only_work_order_and_oracle(): ...  # secret volume __NAME__ at /etc/claude/work-order; secretKeyRef only to the Oracle item
def test_fqdn_egress_is_exactly_the_allowlist(): ...   # names == ALLOWED_FQDNS, ports == [443]
def test_ip_egress_is_dns_proxies_and_metadata_only(): ...
def test_namespace_default_denies_both_directions(): ...
def test_loosened_policies_are_rejected(mutation): ... # extra host, extra policy, vendor host, 0.0.0.0/0
def test_runner_args(): ...    # exact flag set from Global Constraints; secret file /etc/claude/work-order/environment-secret; no push-outcome
def test_job_never_retries_and_cleans_up(): ...  # backoffLimit 0, restartPolicy Never, ttlSecondsAfterFinished set, activeDeadlineSeconds > 480 min
def test_pod_lockdown(): ...   # automount false, uid 1000 non-root, caps dropped, no escalation, gvisor, grace >= 110
def test_runner_settings_point_at_proxies(): ...  # ILLUMINATE_DB_HOST, RENLEARN_SFTP_* host per .k8s/claude-runner/CLAUDE.md
def test_placeholders_are_known(): ...
```

- [ ] **Step 2: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_runner_manifests.py -v`. Expected:
      FAIL (no manifests).

- [ ] **Step 3: Write the manifests.** Values the tests do not pin:

  - Job: `ttlSecondsAfterFinished: 300`, `activeDeadlineSeconds: 32400` (9
    hours, past the 480-minute session cap).
  - Environment: `GITHUB_USER=claude_runner`,
    `GOOGLE_CLOUD_PROJECT=teamster-332318`,
    `DBT_PROFILES_DIR=/workspaces/teamster/.dbt`,
    `UV_PROJECT_ENVIRONMENT=/opt/teamster-venv`, `DISABLE_TELEMETRY=1`,
    `DISABLE_ERROR_REPORTING=1`, `CLAUDE_CODE_DISABLE_ARTIFACT=1`, plus the
    Illuminate, Renaissance, and PowerSchool settings in
    `.k8s/claude-runner/CLAUDE.md` _Runner settings_. Copy variable names from
    `src/teamster/core/resources.py` and the Illuminate dlt assets. The Oracle
    login comes from `claude-runner-powerschool-oracle` by `secretKeyRef`.
  - `OnePasswordItem` in the shape of
    `.k8s/claude-runner/proxies/onepassword-items.yaml`; item path
    `REPLACE_ME_*`.
  - Metadata egress: `169.254.169.254/32` port 80 and `169.254.169.252/32` port
    988, marked unverified as in the proxies' `directory-proxy`.

- [ ] **Step 4: Run tests and lint.** Run:
      `uv run pytest tests/claude_runner/ -v` and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/claude-runner/runner tests/claude_runner </dev/null`.
      Expected: all PASS, no lint issues.

- [ ] **Step 5: Commit.**

```bash
git add .k8s/claude-runner/runner tests/claude_runner/test_runner_manifests.py
git commit -m "feat(claude): add the runner Job template and invariant tests"
```

### Task 3: spawn-runner hook and orchestrator image

**Files:**

- Create: `.k8s/claude-runner/orchestrator/spawn-runner`,
  `.k8s/claude-runner/orchestrator/Dockerfile`,
  `.k8s/claude-runner/orchestrator/Dockerfile.dockerignore`
- Test: `tests/claude_runner/test_spawn_runner.py`,
  `tests/claude_runner/test_orchestrator_image.py`

**Interfaces:**

- Consumes: `job-template.yaml` and its `__NAME__` contract (Task 2).
- Produces: image `claude-orchestrator` with the hook at
  `/etc/claude/hooks/spawn-runner`, the template at
  `/etc/claude/job-template.yaml`, `kubectl` on `PATH`, non-root user.
- Hook inputs (from the orchestrator, per the configuration docs):
  `CLAUDE_RUNNER_WORK_ORDER_FILE`, `CLAUDE_RUNNER_ORDER_ID`,
  `CLAUDE_RUNNER_SESSION_ID`, `CLAUDE_RUNNER_ACCOUNT_ID`. Its own settings:
  `ALLOWED_ACCOUNT_ID`, `RUNNER_NAMESPACE` (default `claude-runner`),
  `JOB_TEMPLATE` (default `/etc/claude/job-template.yaml`).
- Hook exit codes: 0 submitted (including already submitted), 1 retryable, 2
  refused.

- [ ] **Step 1: Read _The spawn-runner hook_ and _Keep transient failures
      retryable in a shell hook_** in the configuration docs. Note any
      difference from this task in the report.

- [ ] **Step 2: Write the failing hook tests.** Run the hook with `bash`, a fake
      `kubectl` first on `PATH` that logs its args and stdin to a file and exits
      per a scenario variable, and a temp work-order file holding
      `JWT-SENTINEL`.

```python
def test_refuses_another_account(tmp_path): ...     # exit 2; kubectl never called
def test_refuses_a_prewarm_request(tmp_path): ...    # empty SESSION_ID -> exit 2; kubectl never called
def test_creates_job_then_owned_secret(tmp_path): ...
    # Job name claude-runner-<sha256(order id)[:16]>, rendered from the template;
    # Secret of the same name holds the work order under key environment-secret,
    # with an ownerReference to the Job's uid
def test_retry_after_partial_attempt_finishes(tmp_path): ...  # Job AlreadyExists, Secret missing -> creates Secret, exit 0
def test_full_retry_is_a_no_op_success(tmp_path): ...         # both AlreadyExists -> exit 0
def test_api_failure_is_retryable(tmp_path): ...              # any other kubectl error -> exit 1
def test_never_prints_secrets(tmp_path): ...
    # across every scenario above, stdout+stderr never contain JWT-SENTINEL,
    # the account id, or an email
def test_work_order_never_on_a_command_line(tmp_path): ...    # JWT-SENTINEL never in kubectl args, only stdin
```

- [ ] **Step 3: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_spawn_runner.py -v`. Expected:
      FAIL (hook missing).

- [ ] **Step 4: Write `spawn-runner`** in bash: `set -euo pipefail`; check
      account and session first; render the template with `sed` on `__NAME__`;
      `kubectl create -f -`; read the Job's uid with `kubectl get -o jsonpath`;
      create the Secret from stdin with the owner reference. Suppress `kubectl`
      output that could echo the Secret.

- [ ] **Step 5: Write the failing image tests** (parse the Dockerfile text):

```python
def test_base_and_tools_are_pinned(): ...        # FROM by digest; kubectl and claude by exact version and checksum
def test_claude_version_floor(): ...              # >= 2.1.328
def test_bakes_hook_and_template(): ...           # COPY of spawn-runner and .k8s/claude-runner/runner/job-template.yaml
def test_runs_as_non_root(): ...
def test_dockerignore_is_an_allowlist(): ...
```

- [ ] **Step 6: Write the Dockerfile.** A slim Debian base by digest, the same
      Claude binary URL as Task 1, `kubectl` from `dl.k8s.io` with its published
      sha256, hook mode 0555, entrypoint `claude`.

- [ ] **Step 7: Run tests and lint.** Run:
      `uv run pytest tests/claude_runner/test_spawn_runner.py tests/claude_runner/test_orchestrator_image.py -v`
      and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/claude-runner/orchestrator tests/claude_runner </dev/null`.
      Expected: all PASS, shellcheck and hadolint clean.

- [ ] **Step 8: Commit.**

```bash
git add .k8s/claude-runner/orchestrator tests/claude_runner/test_spawn_runner.py tests/claude_runner/test_orchestrator_image.py
git commit -m "feat(claude): add the spawn-runner hook and orchestrator image"
```

### Task 4: Orchestrator manifests, RBAC, and the folder guide

**Files:**

- Create, under `.k8s/claude-runner/orchestrator/`: `namespace.yaml` (namespace
  plus default-deny), `serviceaccount.yaml`, `rbac.yaml` (Role and RoleBinding,
  both in `claude-runner`), `onepassword-items.yaml`, `deployment.yaml`,
  `egress.yaml`, `admission-policy.yaml` (`ValidatingAdmissionPolicy` and its
  binding to namespace `claude-runner`)
- Modify: `.k8s/claude-runner/CLAUDE.md`
- Test: `tests/claude_runner/test_orchestrator_manifests.py`

**Interfaces:**

- Consumes: Task 3 image paths and hook settings.
- Produces: Deployment `claude-orchestrator`, KSA `claude-orchestrator` (no
  Workload Identity annotation), `OnePasswordItem`
  `claude-runner-environment-secret` (key `environment-secret`) in
  `claude-orchestrator`.

- [ ] **Step 1: Write the failing invariant tests.**

```python
def test_role_is_exactly_create_jobs_secrets_get_jobs(): ...  # one Role, in claude-runner, those rules only
def test_binding_names_only_the_orchestrator_sa(): ...
def test_no_cluster_scoped_rbac_anywhere(): ...                # across .k8s/claude-runner/
def test_orchestrator_args(): ...   # orchestrator, --environment-secret-file /etc/claude/environment-secret,
                                    # --hooks-dir /etc/claude/hooks, --min-idle 0, --expected-spawn-seconds 600
def test_hook_settings(): ...       # ALLOWED_ACCOUNT_ID REPLACE_ME_ACCOUNT_ID, RUNNER_NAMESPACE claude-runner
def test_orchestrator_egress(): ... # FQDN api.anthropic.com:443 only; ipBlock REPLACE_ME_CONTROL_PLANE_IP/32:443; kube-dns
def test_no_ingress_to_orchestrator(): ...
def test_orchestrator_pod_lockdown(): ... # non-root, caps dropped, no escalation, no Workload Identity annotation, 1 replica
def test_loosened_orchestrator_rejected(mutation): ...  # extra verb, extra resource, ClusterRole, extra egress
def test_admission_policy_denies_and_binds_runner_ns(): ... # validationActions [Deny]; matches batch/v1 jobs CREATE+UPDATE in claude-runner
def test_admission_policy_checks_every_field(): ...  # one validation each: image, serviceAccountName, runtimeClassName,
                                                     # automount false, runAsNonRoot, no privilege escalation,
                                                     # Secret-only volumes, no hostNetwork/hostPID/hostIPC
def test_admission_policy_agrees_with_template(): ... # image and service account in the policy equal job-template.yaml's
```

- [ ] **Step 2: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_orchestrator_manifests.py -v`.
      Expected: FAIL.

- [ ] **Step 3: Write the manifests.** The orchestrator's token must mount (the
      hook calls the API), so `automountServiceAccountToken` stays true on this
      pod only. Health port 8080 named `health`, probes on `/healthz`. The
      admission policy uses CEL `validations` against
      `object.spec.template.spec`; read the Kubernetes
      `ValidatingAdmissionPolicy` docs for the GKE version first, and note in
      the report which fields CEL cannot express.

- [ ] **Step 4: Update `.k8s/claude-runner/CLAUDE.md`.**

  - Rename _Two namespaces_ to _Three namespaces_: what each holds and who can
    reach it.
  - Replace the old reason ("a session can read whatever its own namespace
    holds") with the true one: the runner pod has no token or RBAC, so a session
    reads only what is mounted into its pod; the environment key stays in
    `claude-orchestrator`, which sessions cannot reach.
  - Add _Orchestrator and runner_: the layout, the hook contract and exit codes,
    the Job naming, the invariants the tests pin, and why
    `--push-outcome-on-release` is off.

- [ ] **Step 5: Run tests and lint.** Run:
      `uv run pytest tests/claude_runner/ -v` and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/claude-runner tests/claude_runner </dev/null`.
      Expected: all PASS, no lint issues.

- [ ] **Step 6: Commit.**

```bash
git add .k8s/claude-runner tests/claude_runner/test_orchestrator_manifests.py
git commit -m "feat(claude): add the runner orchestrator and its RBAC"
```

### Task 5: GCP setup scripts for Charlie

**Files:**

- Create, under `.gcloud/claude-runner/`: `01-project.sh`, `02-shared-vpc.sh`,
  `03-cluster.sh`, `04-identity.sh`, `05-images.sh`, `cloudbuild.yaml`,
  `vpc-sc-ingress-rule.yaml`
- Test: `tests/claude_runner/test_gcloud_scripts.py`

**Interfaces:**

- Consumes: the runner and orchestrator Dockerfiles (Tasks 1, 3); proxy image
  folders under `.k8s/claude-runner/`; KSA `claude-runner/claude-runner`.
- Produces: project `REPLACE_ME_PILOT_PROJECT`, Autopilot cluster
  `claude-runner-pilot` in `us-central1`, Artifact Registry repo
  `claude-runner`, GSA
  `claude-runner@REPLACE_ME_PILOT_PROJECT.iam.gserviceaccount.com`.

- [ ] **Step 1: Invoke the `gcloud-project-ops` skill** and read
      `.gcloud/k8s.sh` and `.gcloud/vpc-sc/apply.sh` for the Dagster VPC name,
      region, and house style.

- [ ] **Step 2: Write the failing script tests** (read script text; nothing
      runs):

```python
def test_every_script_is_strict_and_set_once(): ...   # set -euo pipefail; project id assigned once at top
def test_cluster_nodes_are_private(): ...             # create-auto has --enable-private-nodes
def test_fqdn_policy_is_enabled_after_create(): ...   # an update --enable-fqdn-network-policy follows create-auto
def test_cluster_uses_the_shared_vpc_subnet(): ...    # --network/--subnetwork name the teamster-332318 host
def test_gsa_roles_match_the_spec(): ...              # jobUser on teamster-332318 only project-level role; no storage.*
def test_workload_identity_binds_only_the_runner_ksa(): ...  # never claude-orchestrator
def test_builds_all_five_images(): ...                # runner, orchestrator, http-proxy, ldap-proxy, ps-tunnel
def test_builds_use_the_dedicated_account(): ...     # every builds submit names claude-runner-build; no project-level editor/owner grant
def test_vpc_sc_rule_is_bigquery_only(): ...          # serviceName bigquery.googleapis.com, identity is the GSA
```

- [ ] **Step 3: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_gcloud_scripts.py -v`. Expected:
      FAIL.

- [ ] **Step 4: Write the scripts.** Each opens with a comment naming who runs
      it (Charlie; `02-shared-vpc.sh` by a member of the GCP network admins
      group) and what IT reviews.

  - `01-project.sh`: create the project in the folder that holds
    `teamster-332318`, link billing (placeholder), enable `container`,
    `artifactregistry`, `cloudbuild`, `iamcredentials` APIs.
  - `02-shared-vpc.sh`: enable host on `teamster-332318`, associate the pilot
    project, create subnet `claude-runner-pilot` with secondary ranges
    (`REPLACE_ME_*`, chosen with IT), grant the pilot's GKE and Cloud Services
    agents `compute.networkUser` on that subnet and the GKE agent
    `container.hostServiceAgentUser` on the host.
  - `03-cluster.sh`: `create-auto` with private nodes on the shared subnet, then
    `update --enable-fqdn-network-policy`, then print the control plane's
    private endpoint (for `REPLACE_ME_CONTROL_PLANE_IP`) and a reminder that
    nodes restart over hours.
  - `04-identity.sh`: GSA; `bigquery.jobUser` on `teamster-332318`; create the
    `zz_claude_runner_*` dev datasets (one per dbt project with a profile in
    `.dbt/profiles.yml`) and grant `dataEditor` on each; grant `dataViewer` on
    each prod dataset, skipping `zz_*`; Workload Identity binding for
    `claude-runner/claude-runner` only.
  - `05-images.sh` and `cloudbuild.yaml`: create service account
    `claude-runner-build` with only what a user-specified Cloud Build account
    needs (Artifact Registry writer on the `claude-runner` repo, log writer,
    read on the source bucket; confirm the list in the Cloud Build docs), run
    every build with `--service-account` as that account and logging set to
    Cloud Logging only, push the 5 images, pass `CLAUDE_CODE_VERSION`, print the
    digests.
  - `vpc-sc-ingress-rule.yaml`: one BigQuery-only rule in the shape of
    `codespace-bigquery` in `.gcloud/vpc-sc/ingress.yaml`. Kept separate:
    `apply.sh` replaces the whole list, so it joins `ingress.yaml` only after
    the GSA exists (Part B).

- [ ] **Step 5: Run tests and lint.** Run:
      `uv run pytest tests/claude_runner/test_gcloud_scripts.py -v` and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .gcloud/claude-runner tests/claude_runner </dev/null`.
      Expected: all PASS, shellcheck clean.

- [ ] **Step 6: Commit.**

```bash
git add .gcloud/claude-runner tests/claude_runner/test_gcloud_scripts.py
git commit -m "feat(claude): add GCP setup scripts for the runner pilot"
```

---

## Part B: deploy and accept (hand-off to Charlie)

Claude writes each command for Charlie and checks the output Charlie pastes
back; Claude runs none of them. The proxies plan's Part B
(`2026-12-16-claude-runner-credential-proxies.md`, Tasks 7-8) slots in where
noted.

### Task 6: Reviews, infrastructure, deploy

- [ ] **Step 1: Reviews.** IT reviews `02-shared-vpc.sh`, the subnet ranges, and
      both egress allowlists. Compliance signs off on the pilot, the secret
      list, and the wider-than-least-privilege items in _Rulings_ (prod logins,
      prod read access including PII).
- [ ] **Step 2: Run `01` through `03`.** Wait until the FQDN policy is enforcing
      (nodes restarted).
- [ ] **Step 3: Run `04-identity.sh`.** Then Claude appends
      `vpc-sc-ingress-rule.yaml` to `.gcloud/vpc-sc/ingress.yaml` in a PR, and
      Charlie runs `apply.sh`.
- [ ] **Step 4: Fill placeholders, then run `05-images.sh`.** Every
      `REPLACE_ME_*` in `runner/`, `orchestrator/`, and `proxies/`, including
      the control plane IP and Charlie's account ID, is filled first, since the
      Job template is baked into the orchestrator image. Then image digests.
- [ ] **Step 5: Proxies plan Part B, Task 7** (1Password, Connect, operator,
      Directory account, apply proxies). The operator watches
      `claude-orchestrator`, `claude-runner`, and `claude-proxies`. Check the
      operator's RBAC after install: its Secret rights must cover those 3
      namespaces only. If the Helm chart grants them cluster-wide, switch to its
      namespaced settings (confirm the values in the chart) before continuing.
- [ ] **Step 6: Apply runner, then orchestrator.** Put the `teamster`
      environment key and the Oracle login in 1Password, fill their item paths,
      apply `.k8s/claude-runner/runner/` then
      `.k8s/claude-runner/orchestrator/`. Expected: both synced Secrets exist in
      their namespaces; the orchestrator pod is `Running` and its log shows it
      polling. No runner pod yet.

### Task 7: Acceptance

Each step maps to the spec's _Acceptance_ list and its revision.

- [ ] **Step 1: Works 1-2, 4, 6.** Start a session in `teamster` from
      claude.ai/code. Expected: the hook logs a submitted Job, one runner pod
      starts and claims the session. Record the time from start to claim. Run
      `uv run dbt build --select <small model>` against dev. Close the laptop
      for 30 minutes and confirm the session kept working. Confirm the 4 runner
      flags took effect (account lock, git push through the proxy, checkout at
      `/workspaces/teamster`, dbt packages linked). If gVisor is refused, record
      it and switch to a separate compute class.
- [ ] **Step 2: Works 3.** Proxies plan Part B, Task 8, Step 1 (7 pulls).
- [ ] **Step 3: Works 5.** Charlie checks the VPC Service Controls dry-run logs
      for the GSA over the session's window. Expected: no violation.
- [ ] **Step 4: Blocked 1-5, 8.** From the session: the metadata server returns
      the Workload Identity token, never node credentials; `kubectl get pods`
      and `gcloud auth print-access-token` fail; `curl` to a host outside the
      list on 443, to a vendor host on its own port, and to any pod in
      `claude-orchestrator` time out; a BigQuery insert into a prod dataset
      returns 403; no file or variable in the pod holds the environment key.
- [ ] **Step 5: Blocked 9.** Copy the session's used work order and start a
      throwaway runner with it from the codespace. Expected: registration
      refused. Delete the copy.
- [ ] **Step 6: Blocked 6, 10.** A teammate starts a session in `teamster`.
      Expected: the hook logs a refusal (exit 2), no pod starts, the session
      never runs.
- [ ] **Step 7: Blocked 7.** Proxies plan Part B, Task 8, Steps 2-3.
- [ ] **Step 8: Admission policy.** As the orchestrator
      (`kubectl --as=system:serviceaccount:claude-orchestrator:claude-orchestrator`),
      create a Job in `claude-runner` with another image, then one with a
      hostPath volume. Expected: both denied by the policy.
- [ ] **Step 9: Close out.** End the session; the Job's pod and its work-order
      Secret are gone within 5 minutes. Switch to
      `--confine-repo-settings enforce` once the warn logs are clean. Tune
      `--expected-spawn-seconds` from Step 1's timing. Record results in the PR
      body.

## Revision 2026-12-17: SSH host keys (#6894)

PR #6894 turns on host-key checking in `SSHResource`. The runner reaches
Renaissance SFTP through the `renlearn-sftp` proxy, so the proxy needs a fixed
host key and the runner needs a `known_hosts` line for it. Charlie runs every
step. Never commit the key or the `known_hosts` line.

Before Task 6, Step 4 (or, on a running pilot, in this order):

- [ ] **Step 1: Make the key.** `ssh-keygen -t ecdsa -b 384 -N '' -f host_key`
      in a scratch directory.
- [ ] **Step 2: Store the private key.** Add the contents of `host_key` as field
      `host_key` on the pilot's "RenLearning SFTP Exports - Miami" item.
- [ ] **Step 3: Store the known_hosts line.** Create a Document item "Claude
      Runner Known Hosts" with a file named `known_hosts.txt`. It holds one
      line: `renlearn-sftp.claude-proxies.svc ecdsa-sha2-nistp384 <base64>`,
      where `<base64>` is the second field of `host_key.pub`. Then delete the
      scratch key files.
- [ ] **Step 4: Rebuild the orchestrator image.** The Job template, with its
      `known-hosts` volume, is baked into it. On a first deploy, Task 6 Step 4
      covers this once #6894 is merged.
- [ ] **Step 5: Apply and restart.** Apply `.k8s/claude-runner/proxies/` and
      `.k8s/claude-runner/runner/`, then
      `kubectl -n claude-proxies rollout restart deployment/renlearn-sftp`.

Verify with Task 7, Step 2: a runner session's Renaissance SFTP listing
succeeds.

- `HostKeyNotKnownError`: the `known_hosts` line is missing, or its host name is
  not `renlearn-sftp.claude-proxies.svc`.
- `BadHostKeyException`: the key in the line does not match `host_key`. Rebuild
  the line from the same key pair, or check that the proxy restarted after
  `host_key` changed.
