# Claude runner credential proxies Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Build the in-cluster proxies, resource overrides, and manifests that
let a runner session pull from each pilot source without ever holding its
credential.

**Architecture:** One small Python HTTP proxy (3 modes: fixed header, DeansList
per-school key, Google token) plus off-the-shelf SSH, Postgres, and LDAP proxies
and an SSH tunnel pod, all in a `claude-proxies` namespace. Resources gain
optional overrides so the runner points them at a proxy; prod leaves them unset.
Manifests live under `.k8s/claude-runner/` and are pinned by offline invariant
tests.

**Tech Stack:** Python 3 stdlib `http.server` + `requests` + `google-auth`
(already dependencies), Docker, Kubernetes manifests, GKE FQDN network policy,
1Password operator, sshpiper, PgBouncer, OpenLDAP `slapd` (back-ldap), OpenSSH +
sshpass.

**Spec:**
`docs/superpowers/specs/2026-12-16-claude-runner-credential-proxies-design.md`
(context: `2026-12-16-claude-gke-runner-pilot-design.md`)

## Global Constraints

- No source credential is mounted in, passed to, or readable from the runner
  pod. Only exception: the PowerSchool Oracle login (spec, _Proxy per source_).
- Each proxy forwards to exactly one vendor host and accepts ingress only from
  the runner pod (label `app.kubernetes.io/name: claude-runner`).
- Prod behavior is unchanged: every new resource field defaults to today's
  behavior.
- Google Directory: pilot service account with a read-only custom admin role;
  scopes `admin.directory.user.readonly` and `admin.directory.group.readonly`
  only.
- Per-district sources use Newark. Logins are copies of prod's.
- Claude never runs `gcloud`, `kubectl`, `op`, or `helm` against a cluster.
  Every Part B step is a hand-off to Charlie.
- Run tests with `uv run pytest <path>` from the worktree root; never bare
  `uv run pytest`.

## Review Focus

1. Upstream error body or header that contains the credential (DeansList echoes
   `apikey` in URLs): the proxy must return it scrubbed. Test in Task 1.
2. Upstream 3xx redirect: the proxy must not follow it and must not pass the
   `Location` through. Test in Task 1.
3. A request whose `Host` or absolute URL names another host: the proxy still
   sends only to its configured upstream. Test in Task 1.
4. DeansList request with an unknown or missing `X-School-Id`: 400, no upstream
   call. Test in Task 2.
5. Prod config (no overrides set) builds each resource exactly as before. Test
   in Tasks 3 and 4.

## File Structure

- `.k8s/claude-runner/http-proxy/http_proxy.py`: the HTTP proxy (all 3 modes).
- `.k8s/claude-runner/http-proxy/Dockerfile`
- `.k8s/claude-runner/ps-tunnel/Dockerfile`, `entrypoint.sh`: PowerSchool
  tunnel.
- `.k8s/claude-runner/ldap-proxy/Dockerfile`, `slapd.conf.tpl`, `entrypoint.sh`
- `.k8s/claude-runner/proxies/*.yaml`: namespace, Deployments, Services,
  NetworkPolicies, FQDNNetworkPolicies, OnePasswordItems, sshpiper and PgBouncer
  config.
- `.k8s/claude-runner/CLAUDE.md`: what lives here and the invariants.
- `tests/claude_runner/test_http_proxy.py`
- `tests/claude_runner/test_resource_proxy_overrides.py`
- `tests/claude_runner/test_proxy_manifests.py`
- Modify: `src/teamster/libraries/overgrad/resources.py`,
  `src/teamster/libraries/deanslist/resources.py`,
  `src/teamster/libraries/ldap/resources.py`,
  `src/teamster/libraries/google/directory/resources.py`

Rulings carried into this plan:

- PowerSchool needs no tunnel-skip mode. The pilot pull builds `OracleResource`
  pointed at the tunnel pod; `SSHResource` is not used on the runner. Cost if
  wrong: the dlt PowerSchool assets (which always open a tunnel) can't run on
  the runner, which the pilot does not need.
- Illuminate and Renaissance need no code change: their host, user, and password
  already come from environment variables. The runner sets them to the proxy,
  with an empty Illuminate password (PgBouncer `trust`) and a fixed, non-secret
  sshpiper downstream password.

---

## Part A: repo work (no cluster needed)

### Task 1: HTTP proxy core, header mode

**Files:**

- Create: `.k8s/claude-runner/http-proxy/http_proxy.py`
- Test: `tests/claude_runner/test_http_proxy.py`

**Interfaces:**

- Produces:
  - `load_config(environ: Mapping[str, str]) -> ProxyConfig` where `ProxyConfig`
    is a frozen dataclass: `mode: Literal["header", "deanslist", "google"]`,
    `upstream: str` (scheme + host, e.g. `https://api.overgrad.com`),
    `header_name: str | None`, `secret_path: Path | None`,
    `listen_port: int = 8080`. Env keys: `PROXY_MODE`, `PROXY_UPSTREAM`,
    `PROXY_HEADER_NAME`, `PROXY_SECRET_PATH`, `PROXY_LISTEN_PORT`.
  - `scrub(data: bytes, secrets: Iterable[str]) -> bytes`: replaces each secret
    and its `urllib.parse.quote` form with `b"[redacted]"`.
  - `make_handler(config: ProxyConfig, session: requests.Session) -> type[BaseHTTPRequestHandler]`
  - `serve(config: ProxyConfig) -> None` (entry point; `python http_proxy.py`
    calls `serve(load_config(os.environ))`).
  - `/healthz` returns 200 without calling upstream.

Tests load the module by path with `importlib.util.spec_from_file_location` and
run the handler in a `ThreadingHTTPServer` on port 0, with `session` replaced by
a fake whose `request(method, url, **kw)` records calls and returns a canned
`requests.Response`.

- [ ] **Step 1: Write the failing tests**

```python
def test_header_mode_adds_secret_header(proxy):  # proxy fixture: mode=header,
    # header_name="ApiKey", secret file holds "k-123", upstream https://api.overgrad.com
    status, _, _ = proxy.get("/api/v1/students?page=1")
    call = proxy.fake.calls[0]
    assert status == 200
    assert call.url == "https://api.overgrad.com/api/v1/students?page=1"
    assert call.headers["ApiKey"] == "k-123"
    assert call.allow_redirects is False

def test_upstream_is_fixed_whatever_the_host_header(proxy):
    proxy.get("/x", headers={"Host": "evil.example.com"})
    proxy.get("http://evil.example.com/x")  # absolute-form request line
    assert all(c.url.startswith("https://api.overgrad.com/") for c in proxy.fake.calls)

def test_redirect_is_not_followed_or_passed(proxy):
    proxy.fake.respond(status=302, headers={"Location": "https://x/?k=k-123"})
    status, headers, body = proxy.get("/x")
    assert status == 502
    assert "Location" not in headers
    assert b"k-123" not in body

def test_secret_is_scrubbed_from_error_body_and_headers(proxy):
    proxy.fake.respond(status=500, body=b"bad key k-123 and k%2D123",
                       headers={"X-Echo": "k-123"})
    status, headers, body = proxy.get("/x")
    assert status == 500
    assert b"k-123" not in body and b"k%2D123" not in body
    assert "k-123" not in headers.get("X-Echo", "")

def test_client_supplied_secret_header_is_replaced(proxy):
    proxy.get("/x", headers={"ApiKey": "attacker"})
    assert proxy.fake.calls[0].headers["ApiKey"] == "k-123"

def test_healthz_does_not_call_upstream(proxy):
    assert proxy.get("/healthz")[0] == 200
    assert proxy.fake.calls == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/claude_runner/test_http_proxy.py -v` Expected: FAIL
(module file not found).

- [ ] **Step 3: Implement `http_proxy.py` header mode**

Forward GET, POST, PUT, PATCH, DELETE. Drop hop-by-hop headers and the client's
`Host`. Strip any client header equal (case-insensitive) to `header_name`. On
any upstream 3xx return 502 with a fixed body. Scrub every response header value
and the body with the secret. Read the secret file once at start.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/claude_runner/test_http_proxy.py -v` Expected: all
PASS.

- [ ] **Step 5: Commit**

```bash
git add .k8s/claude-runner/http-proxy/http_proxy.py tests/claude_runner/test_http_proxy.py
git commit -m "feat(claude): add credential-injecting HTTP proxy for the runner"
```

### Task 2: HTTP proxy DeansList and Google modes

**Files:**

- Modify: `.k8s/claude-runner/http-proxy/http_proxy.py`
- Test: `tests/claude_runner/test_http_proxy.py`

**Interfaces:**

- Consumes: Task 1's `ProxyConfig`, `scrub`, `make_handler`.
- Produces:
  - DeansList mode: `secret_path` is a directory in the format
    `load_deanslist_config` reads (one file per school ID holding its key, plus
    a `subdomain` file). Upstream is
    `https://<subdomain>.deanslistsoftware.com`; `PROXY_UPSTREAM` is ignored in
    this mode. The client sends `X-School-Id`; the proxy adds `apikey=<key>` to
    the query and drops `X-School-Id`.
  - Google mode: header `Authorization: Bearer <token>` from
    `google_credentials(scopes: Sequence[str]) -> google.auth.credentials.Credentials`,
    built the same way as the keyless branch of
    `GoogleDirectoryResource.setup_for_execution` (IAM `Signer` over default
    credentials, signing as the pod's own service account). Scopes from
    `PROXY_GOOGLE_SCOPES` (comma-separated). Upstream
    `https://admin.googleapis.com`. Refresh the token when expired.

- [ ] **Step 1: Write the failing tests**

```python
def test_deanslist_maps_school_to_key(dl_proxy):  # dir: 1234 -> "dl-key", subdomain "kippnj"
    dl_proxy.get("/api/v1/students?x=1", headers={"X-School-Id": "1234"})
    call = dl_proxy.fake.calls[0]
    assert call.url.startswith("https://kippnj.deanslistsoftware.com/api/v1/students?")
    assert "apikey=dl-key" in call.url and "x=1" in call.url
    assert "X-School-Id" not in call.headers

@pytest.mark.parametrize("headers", [{}, {"X-School-Id": "9999"}, {"X-School-Id": "abc"}])
def test_deanslist_unknown_school_is_400(dl_proxy, headers):
    status, _, _ = dl_proxy.get("/api/v1/students", headers=headers)
    assert status == 400
    assert dl_proxy.fake.calls == []

def test_deanslist_client_apikey_is_replaced(dl_proxy):
    dl_proxy.get("/x?apikey=attacker", headers={"X-School-Id": "1234"})
    assert "attacker" not in dl_proxy.fake.calls[0].url

def test_google_mode_adds_bearer_and_scrubs_it(g_proxy):  # google_credentials monkeypatched
    g_proxy.fake.respond(status=403, body=b"token tok-abc rejected")
    status, _, body = g_proxy.get("/admin/directory/v1/users?customer=my_customer")
    assert g_proxy.fake.calls[0].headers["Authorization"] == "Bearer tok-abc"
    assert b"tok-abc" not in body
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/claude_runner/test_http_proxy.py -v` Expected: the 4
new tests FAIL; Task 1 tests PASS.

- [ ] **Step 3: Implement both modes**

Reuse `teamster.libraries.deanslist.resources.load_deanslist_config` only if the
proxy image installs `teamster`; it does not, so reimplement the directory read
(numeric filenames, `subdomain` file) in a few lines. Scrub every school key in
DeansList mode and the current token in Google mode.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/claude_runner/test_http_proxy.py -v` Expected: all
PASS.

- [ ] **Step 5: Commit**

```bash
git add .k8s/claude-runner/http-proxy/http_proxy.py tests/claude_runner/test_http_proxy.py
git commit -m "feat(claude): add DeansList and Google modes to the runner HTTP proxy"
```

### Task 3: Overgrad and DeansList resource overrides

**Files:**

- Modify: `src/teamster/libraries/overgrad/resources.py`,
  `src/teamster/libraries/deanslist/resources.py`
- Test: `tests/claude_runner/test_resource_proxy_overrides.py`

**Interfaces:**

- Produces:
  - `OvergradResource.base_url: str = "https://api.overgrad.com/api"` (replaces
    the `_base_url` private attribute) and
    `api_key: str | None = Field(default=None, repr=False)`. The `ApiKey` header
    is set only when `api_key` is set.
  - `DeansListResource.base_url: str | None = None` and
    `api_key_dir: str | None = None`. When `base_url` is set, the resource reads
    no key directory, uses `base_url` in place of
    `https://{subdomain}.deanslistsoftware.com/api`, and sends the school as
    header `X-School-Id: <school_id>` with no `apikey` parameter. When unset,
    behavior is unchanged and `api_key_dir` is required.

- [ ] **Step 1: Write the failing tests**

```python
def test_overgrad_default_is_prod_url_with_key():
    r = OvergradResource(api_key="k")
    assert r.base_url == "https://api.overgrad.com/api"
    # after setup_for_execution: session header ApiKey == "k"

def test_overgrad_proxy_mode_sends_no_key():
    r = OvergradResource(base_url="http://overgrad.claude-proxies.svc:8080/api")
    # after setup_for_execution: "ApiKey" not in session headers
    # _get_url("students") == "http://overgrad.claude-proxies.svc:8080/api/v1/students"

def test_deanslist_proxy_mode_sends_school_header_not_key():
    r = DeansListResource(base_url="http://deanslist.claude-proxies.svc:8080/api")
    # inject a fake session; call r.get(...) for school 1234
    # assert request url starts with base_url, params has no "apikey",
    # headers["X-School-Id"] == "1234"

def test_deanslist_default_still_requires_key_dir():
    with pytest.raises(Exception):
        DeansListResource()  # neither base_url nor api_key_dir
```

Use `build_resources()` or `process_config_and_initialize()` plus
`object.__setattr__` for fakes, per `tests/CLAUDE.md`. Keep the existing
`tests/resources/test_resource_overgrad.py` and `test_resource_deanslist.py`
green.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/claude_runner/test_resource_proxy_overrides.py -v`
Expected: FAIL (unknown fields).

- [ ] **Step 3: Implement the overrides**

Validate in `setup_for_execution` that DeansList has `base_url` or
`api_key_dir`, raising a clear error. Keep `redact_api_keys` paths unchanged.

- [ ] **Step 4: Run new and existing tests**

Run:
`uv run pytest tests/claude_runner/test_resource_proxy_overrides.py tests/resources/test_resource_overgrad.py tests/resources/test_resource_deanslist.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/teamster/libraries/overgrad/resources.py src/teamster/libraries/deanslist/resources.py tests/claude_runner/test_resource_proxy_overrides.py
git commit -m "feat(claude): let Overgrad and DeansList resources target a proxy"
```

### Task 4: LDAP and Google Directory resource overrides

**Files:**

- Modify: `src/teamster/libraries/ldap/resources.py`,
  `src/teamster/libraries/google/directory/resources.py`
- Test: `tests/claude_runner/test_resource_proxy_overrides.py`

**Interfaces:**

- Produces:
  - `LdapResource.use_ssl: bool = True`; `user` and `password` become
    `str | None = None` (password keeps `repr=False`). With no `user`, the
    connection binds anonymously (no `authentication=NTLM`); with a `user`,
    behavior is unchanged.
  - `GoogleDirectoryResource.api_endpoint: str | None = None`. When set,
    `discovery.build` gets `client_options={"api_endpoint": api_endpoint}` and
    `credentials=google.auth.credentials.AnonymousCredentials()`, and no default
    credentials are loaded. The Cloud Identity client is not built in this mode
    (pilot pulls only list users and groups).

- [ ] **Step 1: Write the failing tests**

```python
def test_ldap_default_is_ssl_ntlm(monkeypatch):
    # patch ldap3 Server/Connection in teamster.libraries.ldap.resources
    # LdapResource(host="h", port="636", user="u", password="p") ->
    # Server(use_ssl=True), Connection(authentication=NTLM, user="u")

def test_ldap_proxy_mode_is_plain_anonymous(monkeypatch):
    # LdapResource(host="ldap-proxy", port="389", use_ssl=False) ->
    # Server(use_ssl=False), Connection(user=None, password=None), no NTLM

def test_directory_proxy_mode_uses_endpoint_and_no_credentials(monkeypatch):
    # patch discovery.build and google.auth.default; default must not be called
    # build called with client_options api_endpoint == "http://directory.claude-proxies.svc:8080"
    # and credentials isinstance AnonymousCredentials

def test_directory_default_unchanged(monkeypatch):
    # no api_endpoint, no key file -> google.auth.default() called once
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/claude_runner/test_resource_proxy_overrides.py -v`
Expected: the 4 new tests FAIL.

- [ ] **Step 3: Implement the overrides**

- [ ] **Step 4: Run new and existing mocked tests**

Run: `uv run pytest tests/claude_runner/test_resource_proxy_overrides.py -v` and
`uv run pytest tests/resources/test_resource_google_directory.py -k "batch or retry or list_groups or members or conflict" -v`
(mocked tests only: that file also holds live tests, see `tests/CLAUDE.md`).
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/teamster/libraries/ldap/resources.py src/teamster/libraries/google/directory/resources.py tests/claude_runner/test_resource_proxy_overrides.py
git commit -m "feat(claude): let LDAP and Directory resources target a proxy"
```

### Task 5: Proxy images

**Files:**

- Create: `.k8s/claude-runner/http-proxy/Dockerfile`
- Create: `.k8s/claude-runner/ps-tunnel/Dockerfile`, `entrypoint.sh`
- Create: `.k8s/claude-runner/ldap-proxy/Dockerfile`, `slapd.conf.tpl`,
  `entrypoint.sh`

**Interfaces:**

- Produces images (names used by Task 6): `claude-http-proxy`,
  `claude-ps-tunnel`, `claude-ldap-proxy`. All run as a non-root UID, listen on
  a port above 1024, and pin base images by digest.
  - `claude-http-proxy`: python slim, `pip install requests google-auth` at the
    versions in `uv.lock`, runs `http_proxy.py`. Port 8080.
  - `claude-ps-tunnel`: Debian slim with `openssh-client` and `sshpass`.
    `entrypoint.sh` runs
    `sshpass -f "$SSH_PASSWORD_FILE" ssh -N -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/etc/ps-tunnel/known_hosts -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -L 0.0.0.0:1521:"$REMOTE_BIND_HOST":1521 -p "$SSH_PORT" "$SSH_USER@$SSH_HOST"`.
    Port 1521.
  - `claude-ldap-proxy`: Debian slim with `slapd`. `entrypoint.sh` renders
    `slapd.conf.tpl` from env and secret files, then runs slapd on `ldap:///`
    port 1389. Config: `database ldap`,
    `uri ldaps://<LDAP_HOST_IP>:<LDAP_PORT>`,
    `idassert-bind bindmethod=simple binddn=<bind dn> credentials=<from file> mode=self`,
    `idassert-authzFrom "dn.regex:.*"`, anonymous reads allowed, writes refused
    (`readonly on`).

- [ ] **Step 1: Verify third-party behavior before writing config**

Read `--help` or the man page for each flag used (`ssh -o` options in the
image's OpenSSH version, `sshpass -f`, slapd back-ldap `idassert-bind` and
`readonly`). Record any flag that differs in a ledger ruling.

- [ ] **Step 2: Build each image**

Run: `docker build -t claude-http-proxy .k8s/claude-runner/http-proxy` (and the
other 2) Expected: each build succeeds.

- [ ] **Step 3: Smoke-run the HTTP proxy image**

Run:
`docker run --rm -d -p 18080:8080 -e PROXY_MODE=header -e PROXY_UPSTREAM=https://example.com -e PROXY_HEADER_NAME=X-K -e PROXY_SECRET_PATH=/s -v <scratch secret file>:/s:ro claude-http-proxy`
then `curl -s -o /dev/null -w '%{http_code}' localhost:18080/healthz` Expected:
`200`. Stop the container.

- [ ] **Step 4: Smoke-run the LDAP proxy config check**

Run:
`docker run --rm --entrypoint slaptest claude-ldap-proxy -f /etc/ldap/slapd.conf -u`
after rendering with dummy values. Expected: `config file testing succeeded`.

- [ ] **Step 5: Commit**

```bash
git add .k8s/claude-runner/http-proxy/Dockerfile .k8s/claude-runner/ps-tunnel .k8s/claude-runner/ldap-proxy
git commit -m "feat(claude): add images for the runner credential proxies"
```

### Task 6: Manifests, invariant tests, and folder docs

**Files:**

- Create: `.k8s/claude-runner/proxies/` manifests (one file per proxy plus
  `namespace.yaml` and `onepassword-items.yaml`)
- Create: `.k8s/claude-runner/CLAUDE.md`
- Test: `tests/claude_runner/test_proxy_manifests.py`

**Interfaces:**

- Consumes: Task 5 image names; Task 3 and 4 override field names (documented in
  `CLAUDE.md` as the runner's settings).
- Produces, all in namespace `claude-proxies`, each Deployment labeled
  `app.kubernetes.io/name: <proxy>` and
  `app.kubernetes.io/part-of: claude-proxies`:

| Proxy             | Image                     | Port | Upstream (egress)                                                                            | Secret from 1Password item                        |
| ----------------- | ------------------------- | ---- | -------------------------------------------------------------------------------------------- | ------------------------------------------------- |
| `overgrad-proxy`  | `claude-http-proxy`       | 8080 | `api.overgrad.com:443`                                                                       | Overgrad API key                                  |
| `deanslist-proxy` | `claude-http-proxy`       | 8080 | Newark DeansList subdomain `:443`                                                            | Newark DeansList key map                          |
| `directory-proxy` | `claude-http-proxy`       | 8080 | `admin.googleapis.com:443`, `iamcredentials.googleapis.com:443`, `oauth2.googleapis.com:443` | none (Workload Identity: pilot Directory account) |
| `renlearn-sftp`   | sshpiper (pinned digest)  | 2222 | Renaissance SFTP host `:22`                                                                  | Renaissance SFTP login                            |
| `illuminate-pg`   | PgBouncer (pinned digest) | 6432 | Illuminate DB host and port                                                                  | Illuminate DB login                               |
| `ldap-proxy`      | `claude-ldap-proxy`       | 1389 | `LDAP_HOST_IP:LDAP_PORT` (`ipBlock`)                                                         | AD bind login                                     |
| `ps-tunnel`       | `claude-ps-tunnel`        | 1521 | Newark PowerSchool SSH host and port                                                         | Newark PowerSchool SSH login                      |

Each proxy gets: a Service; a NetworkPolicy allowing ingress only from pods
labeled `app.kubernetes.io/name: claude-runner` in namespace `claude-runner`, on
its port; an `FQDNNetworkPolicy` (or `NetworkPolicy` `ipBlock` for the LDAP IP)
allowing egress only to its upstream, plus kube-dns on 53. The namespace has a
default-deny ingress and egress NetworkPolicy. Pod security: non-root,
`allowPrivilegeEscalation: false`, all capabilities dropped, no service account
token unless Workload Identity needs one (`directory-proxy` only). Hostnames the
repo does not hold (Overgrad's is in code; DeansList subdomain, Renaissance,
Illuminate, PowerSchool hosts are secrets today) are `REPLACE_ME_<NAME>`
placeholders that Charlie fills at apply time; the test allows exactly those
placeholders.

- [ ] **Step 1: Verify the FQDN policy API**

Read
https://docs.cloud.google.com/kubernetes-engine/docs/how-to/fqdn-network-policies
for the exact `apiVersion` and `kind`, and the sshpiper and PgBouncer image docs
for config file names and keys. Record them in `.k8s/claude-runner/CLAUDE.md`.

- [ ] **Step 2: Write the failing invariant tests**

```python
def test_no_secret_reaches_the_runner_namespace(all_docs):
    assert not [d for d in all_docs if d["metadata"].get("namespace") == "claude-runner"
                and d["kind"] in {"Secret", "OnePasswordItem"}]

def test_every_proxy_accepts_only_the_runner(proxies, ingress_policies):
    for p in proxies:  # every Deployment in claude-proxies
        pol = ingress_policies[p.name]
        assert pol.from_selectors == [({"kubernetes.io/metadata.name": "claude-runner"},
                                       {"app.kubernetes.io/name": "claude-runner"})]
        assert pol.ports == [p.port]

def test_every_proxy_has_exactly_one_upstream_egress(proxies, egress_policies):
    for p in proxies:
        assert egress_policies[p.name].destinations == EXPECTED_UPSTREAMS[p.name]

def test_namespace_default_denies(all_docs): ...
def test_pods_are_locked_down(proxies): ...  # non-root, no escalation, caps dropped
def test_only_directory_proxy_mounts_a_service_account_token(proxies): ...
def test_images_are_pinned_by_digest_or_local(proxies): ...
```

`EXPECTED_UPSTREAMS` restates the table above in the test file.

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/claude_runner/test_proxy_manifests.py -v` Expected:
FAIL (no manifests).

- [ ] **Step 4: Write the manifests and `.k8s/claude-runner/CLAUDE.md`**

`CLAUDE.md` names: the two namespaces and why secrets never go in
`claude-runner`; the runner-side settings per source (Task 3 and 4 fields,
Illuminate and Renaissance environment variables pointing at the proxies); that
Claude hands every `kubectl` step to the user; and the accepted password-change
risk with a pointer to the spec.

- [ ] **Step 5: Run tests and lint**

Run: `uv run pytest tests/claude_runner/ -v` Expected: all PASS. Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/claude-runner tests/claude_runner </dev/null`
Expected: no issues.

- [ ] **Step 6: Commit**

```bash
git add .k8s/claude-runner tests/claude_runner/test_proxy_manifests.py
git commit -m "feat(claude): add runner credential proxy manifests"
```

---

## Part B: deploy and accept (hand-off to Charlie)

Precondition: the runner plan's project and cluster tasks are done (pilot
project, Autopilot cluster on the Shared VPC subnet, FQDN network policy enabled
and enforcing). Claude writes each command for Charlie and checks the output
Charlie pastes back; Claude runs none of them.

### Task 7: Identities, secrets, and deploy

- [ ] **Step 1: Charlie creates the 1Password vault** for the pilot and copies
      in the 7 items (Overgrad key, Newark DeansList key map, Renaissance SFTP,
      Illuminate DB, AD bind, Newark PowerSchool SSH, Newark PowerSchool
      Oracle). Creates a Connect token that reads only that vault.
- [ ] **Step 2: Charlie installs 1Password Connect and the operator** in
      `claude-proxies`, using the Connect token.
- [ ] **Step 3: Charlie creates the pilot Directory service account**, grants it
      `roles/iam.serviceAccountTokenCreator` on itself only, binds the
      `directory-proxy` Kubernetes service account to it with Workload Identity,
      and has a Workspace super admin assign it a custom admin role with Read on
      Users and Groups only.
- [ ] **Step 4: Charlie builds and pushes the 3 images** to the pilot project's
      Artifact Registry and fills the image digests and `REPLACE_ME_*` hosts.
- [ ] **Step 5: Charlie applies `.k8s/claude-runner/proxies/`** and pastes
      `kubectl -n claude-proxies get pods` output. Expected: every proxy pod
      `Running`, 0 restarts.

### Task 8: Acceptance

Run from a runner session (runner plan) unless noted. Each check maps to the
spec's _Acceptance_ list.

- [ ] **Step 1: Pulls work.** One pytest per source in a throwaway
      `tests/claude_runner/test_zz_pilot_pulls.py`, pointing each resource at
      its proxy: Overgrad list, DeansList get for one Newark school, Renaissance
      `listdir_attr_r` on the root, Illuminate one `select 1` and one table
      count, LDAP one search, PowerSchool `OracleResource` `select 1 from dual`,
      Directory `list_users` with `maxResults=1`. Expected: 7 PASS.
- [ ] **Step 2: No secret in the runner pod.** Charlie provides each source's
      secret value to a check that runs outside the session (a scratch Job in
      `claude-proxies`) and greps the runner pod's `env`, `/proc/1/environ`, and
      filesystem for it. Expected: no matches except the Oracle login.
- [ ] **Step 3: Isolation checks.** From the session: reading Secrets in
      `claude-proxies` fails; connecting to the Connect service fails; a proxy
      asked for another host still answers only from its upstream; a forced
      upstream redirect returns 502; the session cannot mint a Directory token
      (`gcloud`-free check: request a token for the Directory account through
      the IAM Credentials API with the runner's identity and get 403). From a
      scratch pod in another namespace (Charlie): every proxy refuses the
      connection. From each proxy pod (Charlie, `kubectl exec`): a host other
      than its upstream times out. Expected: every check fails as described.
- [ ] **Step 4: Delete the throwaway test file and record results** in the PR
      body.
