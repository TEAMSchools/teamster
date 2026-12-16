# CLAUDE.md — `.k8s/claude-runner/`

Credential proxies for the self-hosted Claude runner (pilot cluster). Spec:
`docs/superpowers/specs/2026-12-16-claude-runner-credential-proxies-design.md`.
Claude writes these files and never applies them. Every `kubectl`, `gcloud`,
`op`, and `helm` step goes to the user, as in `.k8s/CLAUDE.md`.

## Layout

- `http-proxy/`, `ps-tunnel/`, `ldap-proxy/`: image sources.
- `proxies/`: manifests for namespace `claude-proxies`. One file per proxy, plus
  `namespace.yaml` (default-deny) and `onepassword-items.yaml`.
- `tests/claude_runner/test_proxy_manifests.py` pins the invariants below
  offline. A manifest edit that loosens one fails there, including an extra
  NetworkPolicy, since policies are additive: every policy must be the single
  default-deny or select exactly one proxy, all in `claude-proxies`.

## Two namespaces

- `claude-runner`: the runner pod. It holds no Secret except PowerSchool's
  Oracle login, no RBAC, and no service account token. Nothing in this folder
  creates a Secret or `OnePasswordItem` there, because a session can read
  whatever its own namespace holds.
- `claude-proxies`: every proxy and the 1Password operator's synced Secrets. The
  runner has no access to this namespace's API objects.

## Invariants

- Each proxy accepts ingress only from pods labeled
  `app.kubernetes.io/name: claude-runner` in namespace `claude-runner`, on its
  pod port. Its egress is one vendor host and port, plus kube-dns. The exception
  is `directory-proxy`: 3 Google hosts plus the metadata server (see
  _Third-party behavior_). The DNS egress rule assumes kube-dns; if the cluster
  uses Cloud DNS, change that rule before applying.
- Pods run non-root with all capabilities dropped and a read-only root
  filesystem. Only `directory-proxy` mounts a service account token.
- Third-party images are pinned by digest. Images built from this folder use
  `REPLACE_ME_REGISTRY/...:REPLACE_ME_TAG`.
- `REPLACE_ME_<NAME>` values are filled in by the user at apply time. The test
  lists the allowed names. A new placeholder needs a test entry.
- The HTTP proxies (`http-proxy/`) are GET-only: every other method returns 405
  and never reaches the vendor. Dagster only reads from these vendors.
- A proxy never returns a credential: see the spec, _What a proxy must never
  return_.

## 1Password items

The operator needs its own Connect server and a token for one vault of pilot
copies (Part B of the plan, hand-off). Item titles are in
`proxies/onepassword-items.yaml`. Each field name below is a Secret key the
Deployments read, so name the fields exactly. A built-in field can sync under a
different key: verify with the check in `.k8s/CLAUDE.md`, _1Password Connect
secret keys_.

| Item                      | Fields                                                                                                                            |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| Overgrad API Key          | `api_key`                                                                                                                         |
| DeansList Newark API Keys | one field per school, named by the school id (digits only), plus `subdomain`                                                      |
| Renaissance SFTP          | `username`, `password`                                                                                                            |
| Illuminate DB             | `userlist.txt`: one line, `"<user>" "<password>"`                                                                                 |
| Active Directory Bind     | `bind_dn`, `bind_password`, `ca.crt` (the AD CA certificate)                                                                      |
| PowerSchool Newark SSH    | `username`, `password`, `known_hosts` (from `ssh-keyscan -t rsa -p <port> <host>`, in `[host]:port` form when the port is not 22) |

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
  (`token_uri`); change both together. The metadata-server egress rules
  (169.254.169.252 port 988, 169.254.169.254 port 80) are from memory and
  unverified.
- sshpiper (`farmer1992/sshpiperd`, `full-v1.6.4`): the YAML plugin cannot send
  a fixed password upstream. Its `to.password` field exists in the source, but
  `OverridePassword` returns nothing, and the README marks it unimplemented. The
  Kubernetes plugin can (`password_secret`), but it needs a service account,
  RBAC, and a CRD in `claude-proxies`. So `renlearn-sftp` uses the Lua plugin
  (`sshpiper_on_password` returns `host`, `username`, `password`,
  `known_hosts_data`). Unverified: the plugin path `/sshpiperd/plugins/lua`,
  that `io.open` works in its Lua state, and that the upstream table's password
  key is `password`. Host keys regenerate in `/tmp` on each pod start, so the
  runner's SFTP client must not pin the proxy's host key. The daemon runs with
  `--disable-local-forwarding`, `--disable-remote-forwarding`, and
  `--allowed-channel-types=session` (all present in the v1.6.4 `main.go`), so
  the session cannot tunnel through the vendor server. The Lua
  `known_hosts_data` must never be empty: an empty value skips upstream host-key
  verification.
- PgBouncer (`edoburu/pgbouncer`, `v1.26.1-p1`): `auth_type = trust` still needs
  the user in `auth_file`. With no `user=` in `[databases]`, the client's own
  user selects the `auth_file` entry, and its password goes upstream. Empty
  `admin_users` and `stats_users` leave the console closed (the docs name no off
  switch). `server_tls_sslmode = require` assumes the Illuminate server accepts
  TLS and does not verify its certificate. Source:
  https://www.pgbouncer.org/config.html.
