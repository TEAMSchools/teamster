# Claude Code runner pilot on GKE Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Build the runner image, the runner's Kubernetes manifests, and the GCP
setup scripts that let one self-hosted Claude Code runner claim `teamster`
sessions on a locked-down GKE pod.

**Architecture:** One container image built from the devcontainer base, with the
Claude Code binary, managed settings, a prebuilt Python environment, and baked
dbt packages. One Deployment in namespace `claude-runner` runs
`claude self-hosted-runner`, sandboxed with gVisor, behind a default-deny
NetworkPolicy and an FQDN allowlist. It reaches sources only through the
credential proxies in `claude-proxies` (already merged). Shell scripts under
`.gcloud/claude-runner/` hold every cloud step for Charlie to run.

**Tech Stack:** Docker (BuildKit), Kubernetes manifests, GKE Autopilot, GKE FQDN
network policy, Workload Identity, Cloud Build, Artifact Registry, bash,
pytest + PyYAML for offline invariant tests.

**Spec:** `docs/superpowers/specs/2026-12-16-claude-gke-runner-pilot-design.md`
(proxies: `2026-12-16-claude-runner-credential-proxies-design.md`, built and
merged in #6851; their folder guide is `.k8s/claude-runner/CLAUDE.md`).

Runner facts come from the self-hosted environments docs:
https://code.claude.com/docs/en/self-hosted-environments-reference.md (flags),
https://code.claude.com/docs/en/self-hosted-environments-deploy.md (image,
network, shutdown, Kubernetes),
https://code.claude.com/docs/en/self-hosted-environments-configuration.md
(hooks, `--exec-path`). Read the page before relying on a flag.

## Global Constraints

- No source credential in the runner pod. Only exceptions: the environment
  secret file and the PowerSchool Oracle login (proxies spec).
- Runner egress, port 443 only: `api.anthropic.com`, `pypi.org`,
  `files.pythonhosted.org`, `bigquery.googleapis.com`, `oauth2.googleapis.com`,
  `sts.googleapis.com`. Plus kube-dns, the 7 proxies, and the GKE metadata
  server for Workload Identity. Nothing else; no vendor host; no git host.
- Runner flags: `--capacity 1`, `--lock-to-account` (Charlie),
  `--use-anthropic-git-proxy`, `--kill-session-after-min 480`,
  `--confine-repo-settings warn` (then `enforce`), `--base-dir`, and
  `--repository-folder TEAMSchools/teamster=/workspaces/teamster`.
  `--push-outcome-on-release` is NOT used (Charlie's call: it needs direct
  `github.com` egress).
- Claude Code CLI v2.1.328 or later (for `--repository-folder`); git 2.32 or
  later (for the git proxy).
- Pod: no RBAC objects, `automountServiceAccountToken: false`, non-root, all
  capabilities dropped, `allowPrivilegeEscalation: false`, 1 replica,
  `terminationGracePeriodSeconds` of at least 110.
- Service account: BigQuery job user on `teamster-332318` (its only
  project-level role), data editor on its own `zz_claude_runner_*` dev datasets,
  data viewer on prod datasets. No Cloud Storage roles.
- The image has no `sudo`, no `op`, no `gcloud`, no `gh`, and runs
  `scripts/install-claude-managed-settings.sh` as root at build time.
- Claude never runs `gcloud`, `kubectl`, `op`, `docker`, or `helm`. Part B is a
  hand-off to Charlie.
- Run tests with `uv run pytest <path>`; never bare `uv run pytest`.

## Review Focus

1. A branch whose `packages.yml` differs from the image: `dbt deps` fails loudly
   (read-only packages), and the wrapper still starts the session. Test in
   Task 1.
2. The wrapper must pass stdin, args, and the child's exit code through
   untouched, since stdin is the runner's control channel. Test in Task 1.
3. A loosened runner policy (extra egress host, extra NetworkPolicy, a vendor
   host on the FQDN list) must fail the invariant test. Test in Task 2.
4. A Secret, Role, or RoleBinding, or a third `OnePasswordItem`, added under
   `.k8s/claude-runner/runner/` must fail the invariant test. Test in Task 2.
5. Cluster nodes with public IPs leave from their own addresses, not the NAT,
   and vendors refuse them: the cluster script must create private nodes. Test
   in Task 3.

## Rulings carried into this plan

- `--push-outcome-on-release` dropped; dbt packages baked into the image
  (Charlie's call, 2026-12-16). The spec's termination grace of 110s stays; the
  docs give 80s without that flag.
- Session user: the base image's `vscode` user (UID 1000). The Python
  environment lives at `/opt/teamster-venv` (`UV_PROJECT_ENVIRONMENT`), outside
  the checkout, so the image prebuilds it.
- dbt packages: the build runs `dbt deps` in a copy at `/workspaces/teamster`
  (so local-package symlinks resolve against the real checkout path), moves each
  `dbt_packages` to `/opt/dbt-packages/<project>`, root-owned and read-only, and
  deletes the copy. An `--exec-path` wrapper links them into each session's
  checkout. `--repository-folder` rules out a `checkout` hook.
- Sandbox: `runtimeClassName: gvisor` (proxies spec, _GKE Sandbox_). If
  Autopilot or the FQDN policy rejects it, Part B falls back to a separate
  compute class and records the result.
- Dev datasets: `GITHUB_USER=claude_runner`, so dbt dev schemas are
  `zz_claude_runner_<project>` (`.dbt/profiles.yml`).
- The environment secret file is readable by the session, since both run as one
  user. Its only use is the Anthropic control plane, which the allowlist already
  permits. Accepted for the pilot; listed for Compliance.
- Runner Secrets: both come from `OnePasswordItem`s synced by the operator the
  proxies plan installs, not from `kubectl create secret`. The runner pod has no
  service account token or RBAC, so syncing exposes nothing a hand-made Secret
  would not, and it keeps rotation in 1Password. (Charlie's call, 2026-12-16.)
- Project ID: `REPLACE_ME_PILOT_PROJECT` in every script, set once at the top.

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

- [ ] **Step 2: Write the failing wrapper tests** (run the script with `bash`, a
      temp repo dir, a temp packages dir, and a fake `CLAUDE_RUNNER_CLAUDE_BIN`
      that echoes its args, stdin, and exits 7):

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

- [ ] **Step 6: Write the Dockerfile and its `.dockerignore`.** Build context is
      the repo root. Base `mcr.microsoft.com/devcontainers/python:3.14` pinned
      by digest (fetch it through the registry HTTP API with curl; no docker
      here). Claude binary from
      `https://downloads.claude.ai/claude-code-releases/${CLAUDE_CODE_VERSION}/linux-x64/claude`.
      uv copied from `ghcr.io/astral-sh/uv` pinned by digest. System git config
      for `user.name`, `user.email`, `safe.directory '*'` (the git proxy
      replaces `~/.gitconfig`). Remove `/etc/sudoers.d/*` and purge `sudo`. The
      repo has no `.dockerignore`, and the build context is the repo root, which
      can hold dotenv files and credentials. So `Dockerfile.dockerignore` is an
      allowlist: `*` first, then `!` only the paths the build copies.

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

### Task 2: Runner manifests and invariant tests

**Files:**

- Create: `.k8s/claude-runner/runner/namespace.yaml` (namespace plus
  default-deny), `serviceaccount.yaml`, `deployment.yaml`, `egress.yaml`
  (NetworkPolicy plus FQDNNetworkPolicy), `onepassword-items.yaml`
- Modify: `.k8s/claude-runner/CLAUDE.md` (add the runner: layout, invariants,
  1Password items, settings)
- Test: `tests/claude_runner/test_runner_manifests.py`

**Interfaces:**

- Consumes: Task 1 image paths; proxy pod labels and pod ports from
  `.k8s/claude-runner/proxies/` (`overgrad-proxy` 8080, `deanslist-proxy` 8080,
  `directory-proxy` 8080, `renlearn-sftp` 2222, `illuminate-pg` 6432,
  `ldap-proxy` 1389, `ps-tunnel` 1521; confirm against the files). The proxies'
  ingress already admits `app.kubernetes.io/name: claude-runner` in namespace
  `claude-runner`.
- Produces: Deployment `claude-runner`, KSA `claude-runner` annotated for
  Workload Identity with
  `claude-runner@REPLACE_ME_PILOT_PROJECT.iam.gserviceaccount.com`, and 2
  Secrets synced by the 1Password operator: `claude-runner-environment-secret`
  (key `environment-secret`) and `claude-runner-powerschool-oracle`.

- [ ] **Step 1: Write the failing invariant tests.** Load every YAML under
      `.k8s/claude-runner/runner/`. Reuse the loader and `selects` helpers from
      `test_proxy_manifests.py` where they fit; do not copy them.

```python
ALLOWED_FQDNS = {"api.anthropic.com", "pypi.org", "files.pythonhosted.org",
                 "bigquery.googleapis.com", "oauth2.googleapis.com", "sts.googleapis.com"}
PROXY_PORTS = {"overgrad-proxy": 8080, "deanslist-proxy": 8080, "directory-proxy": 8080,
               "renlearn-sftp": 2222, "illuminate-pg": 6432, "ldap-proxy": 1389, "ps-tunnel": 1521}

def test_no_secret_or_rbac_objects(): ...        # no Secret, Role(Binding), ClusterRole(Binding)
def test_onepassword_items_are_exactly_two(): ... # names == {claude-runner-environment-secret, claude-runner-powerschool-oracle}
def test_pod_mounts_only_those_secrets(): ...     # every secret volume / secretKeyRef / envFrom names one of the 2
def test_fqdn_egress_is_exactly_the_allowlist(): ...  # names == ALLOWED_FQDNS, ports == [443]
def test_ip_egress_is_dns_proxies_and_metadata_only(): ...
def test_namespace_default_denies_both_directions(): ...
def test_loosened_policies_are_rejected(mutation): ...  # extra host, extra policy, vendor host, 0.0.0.0/0
def test_runner_args(): ...   # exact flag set; "--push-outcome-on-release" absent; capacity "1"
def test_pod_lockdown(): ...  # automount false, non-root uid 1000, caps dropped, no escalation, gvisor, 1 replica, Recreate
def test_termination_grace_at_least_110(): ...
def test_environment_secret_is_the_only_file_mount(): ... # mounted read-only at /etc/claude
def test_runner_settings_point_at_proxies(): ...  # ILLUMINATE_DB_HOST, RENLEARN_SFTP_* host per .k8s/claude-runner/CLAUDE.md
def test_placeholders_are_known(): ...
```

- [ ] **Step 2: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_runner_manifests.py -v`. Expected:
      FAIL (no manifests).

- [ ] **Step 3: Write the manifests.** Values the tests do not pin:

  - Args:
    `self-hosted-runner --environment-secret-file /etc/claude/environment-secret --base-dir /var/lib/claude-runner --repository-folder TEAMSchools/teamster=/workspaces/teamster --capacity 1 --lock-to-account REPLACE_ME_LOCK_ACCOUNT --use-anthropic-git-proxy --kill-session-after-min 480 --confine-repo-settings warn --exec-path /usr/local/bin/claude-session-wrapper`.
  - Environment: `GITHUB_USER=claude_runner`,
    `GOOGLE_CLOUD_PROJECT=teamster-332318`,
    `DBT_PROFILES_DIR=/workspaces/teamster/.dbt`,
    `UV_PROJECT_ENVIRONMENT=/opt/teamster-venv`, `DISABLE_TELEMETRY=1`,
    `DISABLE_ERROR_REPORTING=1`, `CLAUDE_CODE_DISABLE_ARTIFACT=1`, plus the
    Illuminate, Renaissance, and PowerSchool settings in
    `.k8s/claude-runner/CLAUDE.md` _Runner settings_. Copy variable names from
    `src/teamster/core/resources.py` and the Illuminate dlt assets.
    PowerSchool's Oracle login comes from Secret
    `claude-runner-powerschool-oracle` by `secretKeyRef`.
  - Secrets: `onepassword-items.yaml` holds exactly 2 `OnePasswordItem`s, in the
    shape of `.k8s/claude-runner/proxies/onepassword-items.yaml`:
    `claude-runner-environment-secret` (its field becomes key
    `environment-secret`) and `claude-runner-powerschool-oracle`. Item paths are
    `REPLACE_ME_*`.
  - Health: port 8080 named `health`; readiness and liveness on `/healthz` as in
    the deploy docs.
  - Metadata egress: `169.254.169.254/32` port 80 and `169.254.169.252/32` port
    988, marked unverified as in the proxies' `directory-proxy`.
  - The runner exits after its session ends (deploy docs, _When the runner
    exits_). Read that section and the reference's `--exit-if-unused-min` and
    `--drain-grace-sec`, and record in the report how the pod restarts between
    sessions and whether the kubelet's restart backoff delays the next claim. Do
    not add a flag the docs do not support.

- [ ] **Step 4: Update `.k8s/claude-runner/CLAUDE.md`.** Add a _Runner_ section:
      the `runner/` layout; the invariants the new test pins; the 2
      `OnePasswordItem`s and why `--push-outcome-on-release` is off. Rewrite the
      _Two namespaces_ bullet: `claude-runner` holds those 2 synced Secrets and
      nothing else. Replace its reason ("a session can read whatever its own
      namespace holds") with the true one: the runner pod has no service account
      token or RBAC, so a session reads only what is mounted into its pod, and
      the invariant test keeps that list to the 2 Secrets.

- [ ] **Step 5: Run tests and lint.** Run:
      `uv run pytest tests/claude_runner/ -v` and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/claude-runner tests/claude_runner </dev/null`.
      Expected: all PASS, no lint issues.

- [ ] **Step 6: Commit.**

```bash
git add .k8s/claude-runner tests/claude_runner/test_runner_manifests.py
git commit -m "feat(claude): add runner manifests and invariant tests"
```

### Task 3: GCP setup scripts for Charlie

**Files:**

- Create: `.gcloud/claude-runner/01-project.sh`, `02-shared-vpc.sh`,
  `03-cluster.sh`, `04-identity.sh`, `05-images.sh`, `cloudbuild.yaml`,
  `vpc-sc-ingress-rule.yaml`
- Test: `tests/claude_runner/test_gcloud_scripts.py`

**Interfaces:**

- Consumes: Task 1 Dockerfile path; proxy image paths under
  `.k8s/claude-runner/`; KSA `claude-runner/claude-runner` (Task 2).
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
def test_workload_identity_binds_only_the_runner_ksa(): ...
def test_vpc_sc_rule_is_bigquery_only(): ...          # serviceName bigquery.googleapis.com, identity is the GSA
```

- [ ] **Step 3: Run them to verify they fail.** Run:
      `uv run pytest tests/claude_runner/test_gcloud_scripts.py -v`. Expected:
      FAIL.

- [ ] **Step 4: Write the scripts.** Each opens with a comment naming who runs
      it (Charlie; `02-shared-vpc.sh` by a member of the GCP network admins
      group) and what IT reviews.

  - `01-project.sh`: create the project in folder 1012063811546, link billing
    (placeholder), enable `container`, `artifactregistry`, `cloudbuild`,
    `iamcredentials` APIs.
  - `02-shared-vpc.sh`: enable host on `teamster-332318`, associate the pilot
    project, create subnet `claude-runner-pilot` with secondary ranges
    (`REPLACE_ME_*`, chosen with IT), grant the pilot's GKE and Cloud Services
    agents `compute.networkUser` on that subnet and the GKE agent
    `container.hostServiceAgentUser` on the host.
  - `03-cluster.sh`: `create-auto` with private nodes on the shared subnet, then
    `update --enable-fqdn-network-policy`, then print a reminder that nodes
    restart over hours.
  - `04-identity.sh`: GSA; `bigquery.jobUser` on `teamster-332318`; create the
    `zz_claude_runner_*` dev datasets (one per dbt project with a profile in
    `.dbt/profiles.yml`) and grant `dataEditor` on each; grant `dataViewer` on
    each prod dataset, skipping `zz_*`; Workload Identity binding for
    `claude-runner/claude-runner` only.
  - `05-images.sh` and `cloudbuild.yaml`: build and push the runner and the 3
    proxy images, pass `CLAUDE_CODE_VERSION`, print the digests.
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

### Task 4: Reviews, infrastructure, deploy

- [ ] **Step 1: Reviews.** IT reviews `02-shared-vpc.sh`, the subnet ranges, and
      the egress allowlist. Compliance signs off on the pilot, the secret list,
      the accepted risks (password changes, Renaissance SFTP writes, the
      session-readable environment secret).
- [ ] **Step 2: Run `01` through `03`.** Wait until the FQDN policy is enforcing
      (nodes restarted).
- [ ] **Step 3: Run `04-identity.sh`.** Then Claude appends
      `vpc-sc-ingress-rule.yaml` to `.gcloud/vpc-sc/ingress.yaml` in a PR, and
      Charlie runs `apply.sh`.
- [ ] **Step 4: Run `05-images.sh`.** Fill image digests and every
      `REPLACE_ME_*` in `runner/` and `proxies/`.
- [ ] **Step 5: Proxies plan Part B, Task 7** (1Password, Connect, operator,
      Directory account, apply proxies).
- [ ] **Step 6: Sync the runner's Secrets and apply.** Put the `teamster`
      environment key and the PowerSchool Oracle login in 1Password, fill the
      item paths in `runner/onepassword-items.yaml`, and make sure the operator
      watches `claude-runner` as well as `claude-proxies`. Apply
      `.k8s/claude-runner/runner/`. Expected: both Secrets exist in
      `claude-runner`; the pod is `Running`; logs show the runner polling and
      its shutdown budget line. If gVisor is refused, record it and switch to a
      separate compute class.

### Task 5: Acceptance

Each step maps to the spec's _Acceptance_ list.

- [ ] **Step 1: Works 1-2, 4.** Start a session in `teamster` from
      claude.ai/code; the runner claims it. Run
      `uv run dbt build --select <small model>` against dev. Close the laptop
      for 30 minutes and confirm the session kept working.
- [ ] **Step 2: Works 3.** Proxies plan Part B, Task 8, Step 1 (7 pulls).
- [ ] **Step 3: Works 5.** Charlie checks the VPC Service Controls dry-run logs
      for the GSA over the session's window. Expected: no violation.
- [ ] **Step 4: Blocked 1-5.** From the session: `curl` the metadata server for
      node credentials
      (`/computeMetadata/v1/instance/service-accounts/default/token` returns the
      Workload Identity token, not node credentials; the node service account is
      unreachable); `kubectl get pods` and `gcloud auth print-access-token`
      fail; `curl` to a host outside the list on 443 and to a vendor host on its
      own port time out; a BigQuery insert into a prod dataset returns 403.
- [ ] **Step 5: Blocked 6.** A teammate starts a session in `teamster`.
      Expected: it stays queued and never runs.
- [ ] **Step 6: Blocked 7.** Proxies plan Part B, Task 8, Steps 2-3.
- [ ] **Step 7: Switch to `--confine-repo-settings enforce`** once the warn logs
      are clean, and record results in the PR body.
