# CLAUDE.md — `.k8s/claude-runner/`

The self-hosted Claude runner pilot: an on-demand orchestrator, the runner Job,
and the credential proxies (pilot cluster). Specs:
`docs/superpowers/specs/2026-12-16-claude-gke-runner-pilot-design.md` and
`docs/superpowers/specs/2026-12-16-claude-runner-credential-proxies-design.md`.
Claude writes these files and never applies them. Every `kubectl`, `gcloud`,
`op`, and `helm` step goes to the user, as in `.k8s/CLAUDE.md`.

## Layout

- `http-proxy/`, `ps-tunnel/`, `ldap-proxy/`: proxy image sources.
- `proxies/`: manifests for namespace `claude-proxies`. One file per proxy, plus
  `namespace.yaml` (default-deny) and `onepassword-items.yaml`.
- `runner/`: the runner image, its session wrapper, and namespace
  `claude-runner`: `job-template.yaml`, egress, the Oracle and known-hosts
  `OnePasswordItem`s.
- `orchestrator/`: the orchestrator image and `spawn-runner` hook, and namespace
  `claude-orchestrator`: the Deployment, its egress, the environment key's
  `OnePasswordItem`, `rbac.yaml` (the only RBAC), and `admission-policy.yaml`.
- `tests/claude_runner/test_*_manifests.py` pin the invariants below offline. A
  manifest edit that loosens one fails there, including an extra NetworkPolicy,
  since policies are additive: every policy must be its namespace's single
  default-deny or select exactly one workload.

## Three namespaces

- `claude-orchestrator`: the orchestrator and the environment key. Nothing
  reaches it: its NetworkPolicy has no ingress rule.
- `claude-runner`: one runner Job per session. The pod mounts no service account
  token and has no RBAC, so a session reads only its own work order (mounted)
  and PowerSchool's Oracle login (environment variables from a synced Secret),
  plus the proxy's public SSH host key (`known_hosts`, mounted). The environment
  key stays in `claude-orchestrator`, which a session cannot reach.
- `claude-proxies`: every proxy and the 1Password operator's synced Secrets. The
  runner reaches only each proxy's port, never this namespace's API objects.

## Orchestrator and runner

- For each queued session the orchestrator runs `orchestrator/spawn-runner`. It
  creates Job and Secret `claude-runner-<first 16 hex of sha256(order id)>` from
  the template, so a redelivered order finds the same objects. Exit 0 means
  submitted or already submitted, 1 retryable, 2 refused (wrong account,
  pre-warm request). Its output never carries the work order, email, or account
  ID.
- The template is baked into the orchestrator image: a `job-template.yaml` edit
  needs an orchestrator rebuild, including the `known-hosts` volume.
- The Role grants `create` on `jobs` and `secrets` and `get` on `jobs` in
  `claude-runner`, nothing else. RBAC cannot limit what a Job contains, so
  `admission-policy.yaml` denies a Job whose image, service account,
  `runtimeClassName`, token automount, arch, security context, host namespaces,
  or volume types differ from the template. Its image and service account
  literals must match `job-template.yaml`.
- The runner image ships a full clone of the repo at `/workspaces/teamster`:
  `--repository-folder` needs an existing clone owned by the runner user with an
  `origin` remote.
- Both images are linux-amd64 only, so both pods select
  `kubernetes.io/arch: amd64`.
- The orchestrator's `/healthz` (on `--health-port`, default 8080) always
  returns 200, so its probes catch only a dead process. Its `connected` field
  says whether the last poll worked.
- `--push-outcome-on-release` is off: it needs direct `github.com` egress and a
  GitHub credential in the pod. A released session's workspace is deleted, so
  `runner/stop-hook-nudge.sh` (the docs' reference Stop hook, seeded through
  `~/.claude`) tells the session to commit and push through the git proxy after
  each turn. Uncommitted work at release is still lost.

## Invariants

- Each proxy accepts ingress only from pods labeled
  `app.kubernetes.io/name: claude-runner` in namespace `claude-runner`, on its
  pod port. Its egress is one vendor host and port, plus kube-dns. The exception
  is `directory-proxy`: 3 Google hosts plus the metadata server (see
  _Third-party behavior_). The DNS egress rule assumes kube-dns; if the cluster
  uses Cloud DNS, change that rule before applying.
- Proxy pods run non-root with all capabilities dropped and a read-only root
  filesystem. Only `directory-proxy` mounts a service account token among the
  proxies.
- The orchestrator mounts a service account token, since `spawn-runner` calls
  the API server.
- Third-party images are pinned by digest. Proxy images built from this folder
  use `REPLACE_ME_REGISTRY/...:REPLACE_ME_TAG`; the runner and orchestrator use
  `REPLACE_ME_RUNNER_IMAGE` and `REPLACE_ME_ORCHESTRATOR_IMAGE`.
- `REPLACE_ME_<NAME>` values are filled in by the user at apply time. The test
  lists the allowed names. A new placeholder needs a test entry.
- The HTTP proxies (`http-proxy/`) are GET-only: every other method returns 405
  and never reaches the vendor. Dagster only reads from these vendors.
- A proxy never returns a credential: see the spec, _What a proxy must never
  return_.

## Pilot network

- The pilot project sits in the same folder as `teamster-332318` and joins
  `dagster-hybrid-network` as a Shared VPC service project, on its own subnet.
  `.gcloud/claude-runner/02-shared-vpc.sh` makes `teamster-332318` a Shared VPC
  host, so its runner needs `roles/compute.xpnAdmin`, which the GCP network
  admins group holds.
- The host's Cloud NAT translates every subnet and range, so the pilot needs no
  NAT change. Pilot traffic leaves from prod's NAT IP: vendors that allowlist it
  accept the pilot and cannot tell its traffic from Dagster's.
- `roles/container.hostServiceAgentUser` gives the pilot's GKE agent only
  `compute.firewalls.get` on the host project, so GKE cannot create firewall
  rules there. When a cluster event names a missing rule, the network admin adds
  that rule. Do not grant GKE's agent a firewall role on the host project: it
  would cover every rule on prod's network.
- The control plane has no external IP endpoint. kubectl reaches it through the
  DNS endpoint (`gcloud container clusters get-credentials ... --dns-endpoint`),
  which needs `container.clusters.connect`; the orchestrator uses the internal
  IP endpoint. A kubectl timeout against a public IP means a stale kubeconfig
  entry; a 403 from the DNS endpoint means that permission is missing.
  Authorized networks are on with an empty list, which GKE requires for a
  private endpoint. Do not add
  `--enable-authorized-networks-on-private-endpoint`: with the empty list it
  would likely lock the orchestrator out of the internal endpoint.
- No NetworkPolicy here covers the 1Password Connect server or operator. Connect
  reaches 1Password on 443 through the NAT.
- `api.anthropic.com` is the only Anthropic host in the runner's FQDN allowlist,
  and sessions run with it alone.
- This repo is public, so the org, folder, billing account, and subnet ranges
  are not written here. To fill a `.gcloud/claude-runner/` placeholder, hand the
  user the lookup: `gcloud projects get-ancestors teamster-332318` (org and
  folder), `gcloud billing projects describe teamster-332318` (billing account),
  `gcloud compute networks subnets list --network=dagster-hybrid-network --project=teamster-332318`
  (ranges in use). A new range must not overlap those, the cluster's
  control-plane peering, or its services range.

## 1Password items

The operator needs its own Connect server and a token for one vault of pilot
copies (Part B of the plan, hand-off). Copy each prod item from the Data Team
vault whole, keeping its title and field names: the manifests read prod's keys.
Item titles are in each folder's `onepassword-items.yaml`. Only the extras below
are the pilot's own.

| Pilot item (a copy of prod's, unless marked)  | What the pilot reads, and its own extras                                                                                                                                         |
| --------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Overgrad API - Newark                         | `credential`                                                                                                                                                                     |
| DeansList API - Newark                        | the whole item: one field per school id, plus `subdomain`                                                                                                                        |
| RenLearning SFTP Exports - Miami              | `username`, `password`. Extra: `host_key`, the proxy's private host key (`ssh-keygen -t ecdsa -b 384 -N '' -f host_key`)                                                         |
| Illuminate ODBC                               | `username`, `password`; PgBouncer writes its auth file from them at start                                                                                                        |
| Active Directory Service Account              | `password`. Extra: `bind_dn`, the account's full DN (`distinguished_name` in `kipptaf_ldap.stg_ldap__user_person`); slapd rejects prod's `DOMAIN\user` `username`                |
| PowerSchool SSH - Newark                      | `username`, `password`                                                                                                                                                           |
| SSH Known Hosts                               | `known_hosts.txt`: the PowerSchool tunnel and `renlearn-sftp` check vendor host keys against it. Extra: the Renaissance host's ECDSA line (see _Third-party behavior_, sshpiper) |
| PowerSchool DB - Newark                       | `username`, `password`, `database`; synced into `claude-runner`                                                                                                                  |
| Claude Runner Known Hosts (pilot only)        | a Document item whose file is named `known_hosts.txt`: one line, `renlearn-sftp.claude-proxies.svc ecdsa-sha2-nistp384 <base64 from host_key.pub>`; synced into `claude-runner`  |
| Claude Runner Environment Secret (pilot only) | `environment-secret`; synced into `claude-orchestrator` only                                                                                                                     |

The operator re-reads items on a timer. To sync an item edit now, restart the
operator, not the Connect server:
`kubectl -n onepassword-connect rollout restart deploy/onepassword-connect-operator`.
A mounted file updates in a running pod; a proxy that reads its Secret only at
start needs its own restart after the sync.

## Runner settings

The runner points each resource at its proxy. Prod leaves all of these unset.
Service DNS names are `<proxy>.claude-proxies.svc`.

| Source           | Runner setting                                                                                                                                                                                                                                                           |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Overgrad         | `OvergradResource.base_url` = `http://overgrad-proxy.claude-proxies.svc:8080/api`; `api_key` unset                                                                                                                                                                       |
| DeansList        | `DeansListResource.base_url` = `http://deanslist-proxy.claude-proxies.svc:8080/api`. The resource sends the school as `X-School-Id`. `api_key_dir` unset                                                                                                                 |
| Google Directory | `GoogleDirectoryResource.api_endpoint` = `http://directory-proxy.claude-proxies.svc:8080`                                                                                                                                                                                |
| Active Directory | `LdapResource` with host `ldap-proxy.claude-proxies.svc`, port `1389`, `use_ssl=False`, `user` and `password` unset                                                                                                                                                      |
| Illuminate       | the `ILLUMINATE_DB_*` variables: host `illuminate-pg.claude-proxies.svc`, password empty (PgBouncer `trust`), user as in prod. `ILLUMINATE_DB_DATABASE` must equal the `REPLACE_ME_ILLUMINATE_DBNAME` alias, the only database PgBouncer serves. The Service serves 5432 |
| Renaissance      | the `RENLEARN_SFTP_*` variables: host `renlearn-sftp.claude-proxies.svc`, username `renlearn`, password `renlearn-via-proxy` (fixed, not a secret). The Service serves 22                                                                                                |
| Large pages      | The proxy buffers the full upstream response before scrubbing it. Set `request_timeout` on `DeansListResource` and `OvergradResource` higher than prod's 60.0                                                                                                            |
| PowerSchool      | `OracleResource` host `ps-tunnel.claude-proxies.svc`, port `1521`. The Oracle login stays in the session, the one allowed exception. `SSHResource` is not used                                                                                                           |

## Accepted risk: password changes

Postgres and Oracle let a login change its own password, and the proxies pass
that through. A session can lock Dagster prod out of Illuminate or PowerSchool,
because the pilot uses copies of prod's logins. Charlie accepts this for the
pilot and Compliance signs off. See the spec, _Accepted risk: a session can set
a password_. Do not widen it: no new proxy may pass a credential-changing call.

## Third-party behavior

- Google FQDN policy: `apiVersion: networking.gke.io/v1alpha1`,
  `kind: FQDNNetworkPolicy`, `spec.egress[].matches[].name` and
  `spec.egress[].ports[]`. It needs Dataplane V2, kube-dns or Cloud DNS, and
  gcloud 462.0.0 or later. Enable it with
  `gcloud container clusters update <cluster> --enable-fqdn-network-policy`.
  Each policy resolves to at most 50 IPs. It does not block DNS lookups, but the
  default-deny `NetworkPolicy` does, so each proxy's `NetworkPolicy` allows
  kube-dns. Source:
  https://docs.cloud.google.com/kubernetes-engine/docs/how-to/fqdn-network-policies.
- Google APIs share IPs, so the FQDN policy does not stop other Google hosts
  behind the same addresses. For `directory-proxy`, IAM is the real control: the
  runner's service account has no Workspace admin role and no
  `serviceAccountTokenCreator`. `directory-proxy` egress names
  `accounts.google.com` because `http_proxy.py` exchanges its signed token there
  (`token_uri`); change both together.
- GKE metadata server (Workload Identity tokens): the runner and
  `directory-proxy` allow 169.254.169.252 port 988 and 169.254.169.254 port 80.
  Those 2 are enough, Workload Identity included, under GKE Sandbox (gVisor).
  Google's network policy page reportedly also lists port 987 on .252 and, on
  Dataplane V2, port 8080 on .254 (read only through search summaries). If a pod
  ever fails to get a Google token, add those 2 ports to both policies and their
  tests before suspecting IAM.
- sshpiper (`farmer1992/sshpiperd`, `full-v1.6.4`): the YAML plugin cannot send
  a fixed password upstream. Its `to.password` field exists in the source, but
  `OverridePassword` returns nothing, and the README marks it unimplemented. The
  Kubernetes plugin can (`password_secret`), but it needs a service account,
  RBAC, and a CRD in `claude-proxies`. So `renlearn-sftp` uses the Lua plugin
  (`sshpiper_on_password` returns `host`, `username`, `password`,
  `known_hosts_data`) from the plugin at `/sshpiperd/plugins/lua`. The proxy
  loads one fixed host key (`--server-key`, which turns off key generation) from
  the RenLearning SFTP Exports - Miami item's `host_key`. The runner's
  `SSHResource` checks it against the `known_hosts` mounted at
  `/etc/secret-volume`, so rotating `host_key` means updating the Claude Runner
  Known Hosts item too. The daemon runs with `--disable-local-forwarding`,
  `--disable-remote-forwarding`, and `--allowed-channel-types=session` (all
  present in the v1.6.4 `main.go`), so the session cannot tunnel through the
  vendor server. The Lua `known_hosts_data` is the copy of prod's SSH Known
  Hosts document, read whole; the script refuses an empty file, because an empty
  value skips upstream host-key verification. sshpiper takes it as raw text and
  finds the vendor's line among the other hosts. It negotiates ECDSA with the
  Renaissance server, so the pilot copy needs that host's ECDSA line; prod's
  file has only its ED25519 key. Scan both types in one
  `ssh-keyscan -t ed25519,ecdsa <host>`, and take the ECDSA line only if the
  scanned ED25519 key matches prod's.
- PgBouncer (`edoburu/pgbouncer`, `v1.26.1-p1`): `auth_type = trust` still needs
  the user in `auth_file`. With no `user=` in `[databases]`, the client's own
  user selects the `auth_file` entry, and its password goes upstream. Empty
  `admin_users` and `stats_users` leave the console closed (the docs name no off
  switch). `server_tls_sslmode = require` assumes the Illuminate server accepts
  TLS and does not verify its certificate. Source:
  https://www.pgbouncer.org/config.html.
