# Credential proxies for the Claude runner — design

Issue: #6835. Comes before the runner design
(`2026-12-16-claude-gke-runner-pilot-design.md`), which builds on it.

## Intent

A session on the self-hosted runner writes and runs code. If that code runs in a
process that holds a secret, and the session can read that process's output, the
secret can leak: through a printed value, a log line, or the model context
itself, since `api.anthropic.com` must stay reachable. Hooks and output scanning
reduce that risk; they do not remove it.

This design keeps every source credential out of the session pod. The session
reaches each source through an in-cluster proxy that holds the credential and
authenticates to the vendor. The session can use a source; it can never read the
secret behind it.

## Goals

- No source credential is mounted in, passed to, or readable from the runner
  pod.
- A session can run new or changed pull code against the live source for every
  protocol in the pilot.
- Each proxy reaches one vendor and is reachable only from the runner pod.
- Secrets come from 1Password through the 1Password operator, as Dagster's do.

## Non-goals

- Limiting what data a session can pull. A proxy grants the same access the
  credential does. Scoping the credentials themselves is a vendor-side task.
- Proxies for sources outside the pilot's 7.
- Changing how Dagster prod gets its credentials.

## Anti-goals

The design fails, even if pulls work, if:

- a secret value appears in the runner pod's environment, filesystem, or any
  output a session can read;
- a proxy forwards to any host other than its one vendor;
- anything other than the runner pod can reach a proxy;
- the session can reach the 1Password Connect server or the proxies' Secrets.

## Decisions

### Layout

Two namespaces in the pilot cluster:

- `claude-runner`: the runner pod. No Secrets other than the runner's
  environment key. No RBAC. `automountServiceAccountToken: false`.
- `claude-proxies`: one Deployment per proxy, plus the 1Password operator's
  synced Secrets. Nothing in `claude-runner` can read them.

NetworkPolicy:

- Each proxy accepts ingress only from the runner pod, on its one port.
- Each proxy's egress is its vendor's host and port only (FQDN network policy,
  or `ipBlock` for bare IPs), plus cluster DNS.
- The runner pod's egress loses every vendor host. It keeps Anthropic, PyPI, the
  Google APIs, cluster DNS, and the proxies.

The runner pod runs under GKE Sandbox (gVisor) where Autopilot allows it, so a
container escape does not land on a node holding the proxies' mounted Secrets.
If Autopilot can't sandbox it, the runner and proxies get separate node pools
through distinct compute classes instead. The builder confirms which.

### Logins and districts (Charlie's calls)

- The pilot uses copies of the logins Dagster prod uses, not separate pilot
  logins.
- Per-district sources use Newark: DeansList (Newark subdomain and school keys)
  and PowerSchool (Newark instance, one tunnel pod). The Renaissance SFTP login
  is shared across districts.

### Accepted risk: a session can set a password

Postgres lets any login change its own password, and PgBouncer passes that
through. Oracle allows the same for the login the session holds. A session can
therefore set the Illuminate or PowerSchool password to a value it chose and
then know a working login. Because the pilot copies prod's logins, that also
locks Dagster prod out of the source until someone resets the password.

Charlie accepts this for the pilot. Compliance signs off on it explicitly.
Before other teammates get access, a query-only service replaces the raw
Postgres and Oracle connections.

### Secrets source

The 1Password operator runs in the pilot cluster with its own Connect server and
a Connect token that reads one dedicated vault. That vault holds copies of the
pilot's items only. (My call: a dedicated vault limits what the token can read;
the cost is copies that drift on rotation, which surfaces as a failed pull, not
a silent one.) Charlie creates the vault and token; their values never pass
through Claude.

### Proxy per source

| Source           | Today                                                              | Proxy                                                                                                                                                           | What stays with the session                   |
| ---------------- | ------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------- |
| Overgrad         | `ApiKey` header, fixed base URL                                    | HTTP proxy that adds the `ApiKey` header and forwards over TLS to `api.overgrad.com`                                                                            | nothing                                       |
| DeansList        | per-school key from a key-map file                                 | HTTP proxy that maps the request's school to its key and forwards over TLS to the district subdomain                                                            | school IDs (not secret)                       |
| Renaissance      | SFTP with username and password                                    | SSH proxy (for example sshpiper) that maps a local user to the stored login                                                                                     | nothing                                       |
| Illuminate       | Postgres login                                                     | PgBouncer holding the server login; the client side trusts in-cluster connections from the runner pod only                                                      | nothing                                       |
| Active Directory | LDAPS bind with NTLM                                               | LDAP proxy that binds upstream with the stored account (simple bind over LDAPS, which AD accepts)                                                               | nothing                                       |
| PowerSchool      | SSH tunnel (password, legacy `ssh-rsa` host key) then Oracle login | Tunnel pod that holds the SSH login and exposes the Oracle listener in-cluster; its SSH client must accept `ssh-rsa`                                            | Oracle login (only usable through the tunnel) |
| Google Directory | the service account's own Workspace admin roles, no delegation     | HTTP proxy that runs as a new pilot service account (its own Workload Identity), mints a read-only token, and adds it to each request to `admin.googleapis.com` | nothing                                       |

PowerSchool's Oracle login stays with the session because Oracle has no standard
login-injecting proxy. The database is reachable only through the tunnel pod, so
the login is useless outside the cluster while the tunnel is the only way in.
The Oracle login lives in a Kubernetes Secret mounted into the runner pod as a
file, read by pytest.

Google Directory uses a new pilot service account, not Dagster's agent account,
which can create and update users and groups. A Workspace super admin assigns
the pilot account a custom admin role with Read on Users and Groups only; the
proxy requests only the `admin.directory.user.readonly` and
`admin.directory.group.readonly` scopes. The proxy pod alone maps to that
account.

IAM is the control that keeps the token from the session. The runner's own
service account has no Workspace admin role and no `serviceAccountTokenCreator`
on any account, so it cannot mint a Directory token. The runner's allowlist does
not list `admin.googleapis.com`, but Google APIs share IPs, so the allowlist is
not what blocks it.

### What a proxy must never return

A proxy must not hand the credential back in a response:

- HTTP proxies do not follow redirects, strip `Location` headers that carry the
  key, and replace upstream error bodies that echo the request URL. DeansList
  sends its key as the `apikey` query parameter, so any echoed URL carries it.
- The Directory proxy never returns the token it minted.

### Code changes

Each resource gains an optional override so the runner can point it at a proxy.
Dagster prod leaves the overrides unset and behaves as today.

- `OvergradResource`: a base URL override (the URL is a private attribute
  today).
- `DeansListResource`: a base URL override, and a mode where the key map holds
  school IDs without keys.
- `LdapResource`: options to connect without SSL and bind without NTLM, for the
  in-cluster hop to the proxy.
- `PowerSchoolODBCResource` and the SSH tunnel: a mode that skips the tunnel and
  connects straight to the tunnel pod.
- `GoogleDirectoryResource`: a base URL override pointing at the Directory
  proxy, with no credentials of its own.
- SFTP and Postgres take a host, port, and user already; the runner sets them.

`tests/conftest.py` already returns early when no 1Password token file exists.
The runner image sets the proxy endpoints as plain, non-secret environment
variables.

## Acceptance

Works, from a runner session under pytest:

1. Each of the 7 sources pulls through its proxy.

Blocked, each confirmed by a smoke test:

1. No secret value appears in the runner pod: `env`, the mounted filesystem, and
   `/proc` hold no source credential (PowerSchool's Oracle login excepted, as
   above).
2. The runner pod cannot read Secrets in `claude-proxies` or reach the Connect
   server.
3. Each proxy refuses a request for any host other than its vendor.
4. A forced upstream redirect or error never returns the credential to the
   session (HTTP proxies), and the session cannot mint a Directory token.
5. A pod other than the runner cannot reach any proxy.
6. The proxies' egress reaches only their vendors.

## Left to the builder

- Proxy software per protocol, within the table above.
- How the HTTP proxies are built (Envoy config, or a small service).
- Manifest layout under `.k8s/`.
- Requests and limits per proxy.

## Approaches considered

- A. Credential-injecting proxies (chosen): sessions develop against live
  sources and never see a secret. Costs: resource overrides, and 5 small proxies
  to run.
- B. Only reviewed code touches secrets: pulls run only in Dagster prod, on
  merged code. Strongest separation, but sessions can't test pull code against a
  live source before merge, which removes one of the pilot's main goals.
- C. A separate pod with filtered output: the session's code still runs beside
  the secrets, so the output filter is the only barrier. Rejected.

## Revision 2026-12-17: Oracle login as environment variables

The Oracle login reaches the runner pod as environment variables, not a mounted
file. `OracleResource` reads `PS_DB_*` variables, so the runner's Job template
sets them from the synced Secret `claude-runner-powerschool-oracle` through
`secretKeyRef`. What a session can read is the same either way: the login sits
in its own pod, and the database is reachable only through the tunnel pod.
