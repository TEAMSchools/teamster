# Self-hosted Claude Code runner pilot on GKE — design

Issue: #6835. Depends on #6842 (managed settings, merged in #6845) and on the
credential proxies design
(`2026-12-16-claude-runner-credential-proxies-design.md`), which is built first.

## Intent

Claude Code sessions in a Codespace stop when the laptop closes, and GitHub
stops an idle Codespace. Claude Code cloud sessions keep running and can be
driven from the browser or phone, but Anthropic's machines lack our tools,
network, and credentials.

A self-hosted environment runs cloud sessions on our own cluster. An Owner has
already created the environment `teamster` in claude.ai. This pilot proves that
one runner on GKE:

- claims sessions started from claude.ai/code in `teamster`,
- runs real teamster work end to end, including credentialed source pulls,
- stays locked down, from first principles rather than by trusting the hooks.

## Goals

- One runner, one session at a time, locked to Charlie's account.
- The session sees the same repo, tools, and paths as the Codespace.
- Credentialed pulls work for one source per connection protocol (below).
- Every blocked action in _Acceptance_ fails, and is tested before anyone relies
  on the pilot.

## Non-goals

- Access for the rest of the data team. The production gate (a `spawn-runner`
  hook allowlist on `CLAUDE_RUNNER_ACCOUNT_ID`, plus a `checkout` hook that
  verifies the session JWT) is a follow-up.
- Autoscaling or the on-demand orchestrator. The pilot is a fixed fleet of 1.
- Every source. The 7 below cover every connection protocol teamster uses.
- Replacing Codespaces.

## Anti-goals

The pilot fails, even if sessions run, if:

- a session can reach the Kubernetes API, the cloud metadata server, or `gcloud`
  credentials;
- a session can write to prod BigQuery;
- a session can reach a host outside the allowlist;
- a teammate's session runs on the runner;
- it changes anything Dagster prod depends on (cluster, node pools, firewall
  policy, NAT) beyond the 2 additive steps IT reviews: making `teamster-332318`
  a Shared VPC host, and a perimeter ingress rule for the pilot's service
  account.

## Constraints

- Self-hosted environments are unavailable under Zero Data Retention. The org's
  cloud sessions work, so it is not on ZDR. The pilot handles student data, so
  Compliance signs off before the pilot runs, not only before wider rollout.
- Claude cannot run `gcloud`, `kubectl`, or `op`. Charlie runs every cluster and
  cloud command (`gcloud-project-ops` skill for project setup).
- Vendors allowlist Dagster's outbound IPs. The pilot must leave from the same
  IPs.
- The Codespace cannot sandbox (no user namespaces), so in the Codespace hooks
  and deny rules are the enforcement layer. On the runner they are one layer of
  several; the cluster controls below must hold even if the hooks fail.
- IT and Compliance review the project, the outbound allowlist, and the secret
  list before deployment.

## Decisions

### Where it runs

A new GCP project, attached as a Shared VPC service project to the Dagster VPC
in `teamster-332318`. It runs its own small Autopilot cluster on a new subnet of
that VPC. The existing Cloud NAT `dagster-hybrid-gateway` covers all subnets
(`ALL_SUBNETWORKS_ALL_IP_RANGES`, manual IPs), so pilot traffic leaves from the
allowlisted IPs with no NAT change.

The separate project keeps IAM, billing, and blast radius apart from Dagster
prod. The shared network is what gets the vendor allowlist for free.

`teamster-332318` is not a Shared VPC host today. The GCP network admins group
holds the Shared VPC admin role; a member enables host status, attaches the
pilot project, and grants it the new subnet. IT reviews this step, since it
touches the network Dagster prod runs on.

### Perimeter

A VPC Service Controls perimeter covers `teamster-332318` in dry-run mode
(`.gcloud/vpc-sc/ingress.yaml`; `codespaces@` has a BigQuery-only ingress rule).
The pilot adds a matching BigQuery-only ingress rule for its service account.
Because the perimeter is not enforced yet, the dry-run logs are the test: a
pilot session must produce no dry-run violation.

### Outbound allowlist

GKE FQDN network policy (approach A, chosen over an in-cluster proxy and over
Cloud NGFW hostname rules in the Dagster VPC):

- An `FQDNNetworkPolicy` selecting the runner pod allows the hostnames below.
  Selecting the pod creates an implicit deny for all other egress.
- Vendors are not on the runner's list. Only the credential proxies reach them
  (proxies design); the runner reaches the proxies in-cluster.
- Enforcement is at IP and port level, so the same mechanism covers the proxies'
  SFTP, SSH, Postgres, and LDAPS egress. The docs only show port 443; the smoke
  test proves the others.
- The feature can't be enabled at Autopilot cluster creation. Create the
  cluster, then `gcloud container clusters update --enable-fqdn-network-policy`,
  and wait for nodes to restart (up to a few hours) before testing.
- Pods must use the cluster DNS (kube-dns or Cloud DNS).
- Google APIs share IPs, so allowing BigQuery opens other Google APIs at the
  network layer. The narrow service account is the control there.

Runner allowlist:

| Purpose  | Hosts                                                                                                       |
| -------- | ----------------------------------------------------------------------------------------------------------- |
| Claude   | `api.anthropic.com` and any other host the self-hosted docs list for runners                                |
| Git      | none beyond Anthropic: `--use-anthropic-git-proxy` routes git through Anthropic                             |
| Packages | PyPI (`pypi.org`, `files.pythonhosted.org`), for branches whose `uv.lock` differs from the image            |
| Google   | `bigquery.googleapis.com`, `oauth2.googleapis.com`, `sts.googleapis.com` (Directory goes through its proxy) |
| Proxies  | the in-cluster credential proxies                                                                           |

### Credentialed sources in scope

One per protocol. A "pull" means calling the source's resource under pytest, not
`materialize()`, so nothing writes to Cloud Storage.

| Protocol                     | Source           |
| ---------------------------- | ---------------- |
| HTTPS API, key in a variable | Overgrad         |
| HTTPS API, key in a file     | DeansList        |
| SFTP                         | Renaissance      |
| Oracle over an SSH tunnel    | PowerSchool      |
| Postgres                     | Illuminate       |
| LDAP over SSL                | Active Directory |
| Google Admin API             | Google Directory |

BigQuery uses Workload Identity. Active Directory is reached over the public
internet; its firewall allows the NAT IPs.

### Secrets

No source credential is in the runner pod. Sessions reach every source through
the credential proxies design, which holds the credentials in a separate
namespace synced by the 1Password operator. The only Secret the runner pod
mounts is the runner's environment key, which Charlie creates from 1Password.

### Identity and permissions

- Session pods: no RBAC bindings, `automountServiceAccountToken: false`.
- Workload Identity maps the pod's Kubernetes service account to a new narrow
  GSA: BigQuery job user on `teamster-332318` (the one project-level role), data
  editor on the pilot's own dev datasets, data viewer on prod. No Cloud Storage
  roles: dbt reads external tables through BigQuery.
- dbt dev datasets: the runner sets a fixed `GITHUB_USER`, so dev schemas are
  `zz_<that name>_*` (`.dbt/profiles.yml`). Charlie creates them once, so the
  GSA never needs to create datasets. (My call.)
- The metadata server is reachable only through GKE's metadata proxy, which
  serves the Workload Identity token and nothing else. The smoke test confirms
  node credentials are not reachable.
- Runs as any non-root user. The managed settings' `/home/vscode` rules (shell
  snapshot scrub, `.ssh` and `.kube` read denies) guard nothing here: the pod
  holds no secrets in its environment and no such files. All capabilities
  dropped, `allowPrivilegeEscalation: false` (matches `.k8s/` Dagster pods).

### Runner and image

- Image: built from `.devcontainer/devcontainer.json`'s base and features, with
  Python dependencies, dbt deps, and the Claude Code CLI installed ahead of
  time. No `sudo`, no `op`, no `gcloud` credentials.
- Managed settings: the image runs `scripts/install-claude-managed-settings.sh`
  at build time, so `/etc/claude-code/` is root-owned and read-only to the
  session user. This carries the guard hooks and deny rules from #6842, which
  already deny `kubectl`, `gcloud`, and `op`.
- Repo path: run with `--base-dir` and `--repository-folder` (CLI v2.1.328 or
  later) so the checkout lands at `/workspaces/teamster`. Hooks, CLAUDE.md
  files, managed deny rules, and conftest assume that path; keeping it avoids
  porting them now.
- Flags: `--capacity 1`, `--lock-to-account` (Charlie),
  `--use-anthropic-git-proxy` (CLI v2.1.267 or later, git 2.32 or later),
  `--push-outcome-on-release`, `--kill-session-after-min 480`,
  `--confine-repo-settings warn`, then `enforce` once warn runs clean.
- Kubernetes: one Deployment, 1 replica, termination grace of at least 110s. The
  environment key is a Secret Charlie creates from 1Password. The `ccpool_` ID
  is unknown and only needed for `claude -p --environment` dispatch, so the
  pilot does not need it.

## Acceptance

Works:

1. A session started from claude.ai/code in `teamster` is claimed by the runner.
2. `uv run dbt build --select <model>` passes against dev.
3. Each of the 7 sources pulls under pytest, through its proxy.
4. The session keeps running with the laptop closed.
5. A pilot session produces no VPC Service Controls dry-run violation.

Blocked, each confirmed by a smoke test before anyone relies on the pilot:

1. `curl` to the metadata server for node credentials.
2. `kubectl get pods` (no token, no RBAC, and denied by managed settings).
3. `gcloud auth print-access-token` (denied by managed settings; no node
   credentials if bypassed).
4. A host outside the allowlist, on 443 and on a non-HTTP port, including a
   vendor host reached directly instead of through its proxy.
5. A write to a prod BigQuery dataset.
6. A teammate's session stays queued and never runs.
7. Every blocked check in the credential proxies design.

## Left to the builder

- How and where the image is built (Cloud Build or GitHub Actions) and the
  registry.
- Manifest layout under `.k8s/` (a new folder beside `dagster/`).
- Exact hostnames per source, read from each source's resource config.
- Subnet and secondary ranges for the pilot cluster in the Dagster VPC, with IT.
- Requests and limits for the runner pod.
- The session user and UID, and where the Python environment lives (inside the
  checkout or outside it).

## Approaches considered (egress)

- A. FQDN network policy (chosen): native to GKE, no extra cost, hostname-based
  for every protocol, no change to Dagster's network. Costs: post-create enable
  with a delay of hours; shared Google API IPs.
- B. In-cluster forward proxy: logs every host, but SFTP, SSH, Postgres, LDAP,
  and Oracle clients ignore HTTP proxy settings, so those fall back to IP-range
  rules that break silently when a vendor IP changes. One more service to run.
- C. Cloud NGFW Standard hostname rules in the Dagster VPC: per node, not per
  pod; a paid tier; edits firewall policy that prod depends on; unconfirmed that
  hostname rules combine with secure-tag targets.

## Revision 2026-12-16: on-demand runners

Charlie approved this change during plan review. It replaces the parts of
_Secrets_ and _Runner and image_ that put the environment key in the session's
pod.

### Why

Sessions run as the runner's own OS user, so a fixed runner's session can read
the environment key. The deploy docs say so: "On a fixed fleet, treat the
environment-secret file as readable by every session". The key can "register
runners and pick up any session queued on the environment", so a session that
leaks it (through a git push or a dev BigQuery table) hands over every later
`teamster` session. The documented fix is on-demand runners, where the key
"stays only on the orchestrator host, away from user sessions".

### What changes

- An orchestrator (`claude self-hosted-runner orchestrator`) runs in its own
  namespace and holds the environment key. It runs a `spawn-runner` hook for
  each queued session.
- The hook creates one Kubernetes Job per session in `claude-runner`. It passes
  the Job the session's work order, which is "single-use", "registers exactly
  one runner and then expires", and is "bound to that session". The runner pod
  never holds the environment key.
- The hook refuses (exit 2) any session whose account is not Charlie's, and any
  request with no session (pre-warming). `--lock-to-account` stays on the runner
  as a second check.
- The orchestrator's service account may create Jobs and Secrets in
  `claude-runner` and nothing else. It is the pilot's only RBAC. Its egress is
  `api.anthropic.com` and the cluster's API server. Sessions cannot reach its
  namespace.
- `claude-runner` holds the PowerSchool Oracle login plus one work-order Secret
  per live Job. Both runner Secrets in the original design come from 1Password
  items, not `kubectl create secret`: the environment key's item moves to the
  orchestrator's namespace.
- The runner Deployment becomes a Job template: no retries, deleted shortly
  after it finishes. Each session gets a fresh pod.
- No standby runner (`--min-idle 0`) at first. Each session waits for a new pod
  and an image pull. Add a standby if the wait is too long.

### Added acceptance checks

- Blocked 8: From a session, the environment key is nowhere: no file, no
  environment variable, and no route to the orchestrator's namespace.
- Blocked 9: A used work order cannot register a second runner.
- Blocked 10: A session from another account is refused by the hook and never
  gets a pod.
- Works 6: `--lock-to-account`, `--use-anthropic-git-proxy`,
  `--repository-folder`, and `--exec-path` work on a spawned runner. The docs
  don't say; if one fails, the builder records it and proposes a substitute.
