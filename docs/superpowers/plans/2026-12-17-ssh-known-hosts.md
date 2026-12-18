# Verify SFTP host keys Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Every `SSHResource` rejects a host whose key is not in one known_hosts
file that 1Password supplies.

**Architecture:** A 1Password item `SSH Known Hosts` (field `known_hosts`) syncs
to Kubernetes secret `op-ssh-known-hosts` and is projected into every code
location at `/etc/secret-volume/known_hosts`. Our `SSHResource` subclass
defaults dagster-ssh's `known_hosts_file` to that path and stops overriding
`no_host_key_check`. The codespace test bootstrap writes the same file to the
same path.

**Tech Stack:** dagster-ssh, paramiko, Dagster+ `dagster-cloud.yaml` k8s
container context, 1Password operator.

**Spec:** `docs/superpowers/specs/2026-12-17-ssh-known-hosts-design.md`

Correction to the spec: only kipptaf mounts a projected secret volume at
`/etc/secret-volume`. The districts mount `deanslist-keys` at `/etc/deanslist`
and kippmiami mounts none, so Task 2 adds a `secret-volume` mount to each. The
approach (one 1Password item, one mounted file) is unchanged.

## Global Constraints

- Mounted path, in prod and the codespace: `/etc/secret-volume/known_hosts`.
- 1Password: vault `Data Team`, item `SSH Known Hosts`, field `known_hosts`.
  Kubernetes secret name `op-ssh-known-hosts`.
- Entries use `[host]:port` when the port is not 22. Hosts with
  `enable_legacy_rsa=True` need an `ssh-rsa` entry.
- No SFTP hostname, IP, or host key goes into git, a PR, or an issue.
- Do not merge before the 1Password field is filled (Task 3); every SFTP sensor
  fails on its next tick otherwise.

## Review Focus

- A pod without the mount: dagster-ssh raises on the missing required
  `known_hosts_file`, so the connect fails loudly. Task 1 pins that the default
  is set; nothing may fall back to `no_host_key_check=True`.
- Offline tests that build `SSHResource` without connecting
  (`test_resource_ssh_listdir.py`, `test_resource_repr.py`) must still pass;
  they never read known_hosts.
- Loopback tests that pass `no_host_key_check=True` explicitly
  (`test_resource_ssh_rekey.py`, `test_resource_ssh_banner_timeout.py`) keep it;
  their servers use throwaway keys.
- The codespace bootstrap must not break when the 1Password item is missing:
  `_fetch_file_secrets` calls `op read` with `check=True`, so the item must
  exist before Task 1's conftest line lands on `main`.
- Claude runner pilot: its pods reach Renaissance through the `renlearn-sftp`
  proxy (`.k8s/claude-runner/runner/job-template.yaml`), whose host key is the
  proxy's own. Out of this plan; see Handoff.

---

### Task 1: Default `known_hosts_file` and drop the override

**Files:**

- Modify: `src/teamster/libraries/ssh/resources.py`
- Modify: `tests/resources/test_resource_ssh_banner_timeout.py`
- Modify: `tests/conftest.py`

**Interfaces:**

- Produces: `SSHResource.known_hosts_file` defaults to
  `"/etc/secret-volume/known_hosts"`; `SSHResource.no_host_key_check` is the
  inherited dagster-ssh field (default `False`).

- [ ] **Step 1: Replace `test_unknown_host_keys_accepted_by_default`** with
      `test_host_keys_checked_against_mounted_known_hosts`:

```python
def test_host_keys_checked_against_mounted_known_hosts():
    resource = SSHResource(remote_host="127.0.0.1")
    assert resource.known_hosts_file == "/etc/secret-volume/known_hosts"
    assert resource.no_host_key_check is False
```

- [ ] **Step 2: Run it and see it fail**

Run:
`uv run pytest tests/resources/test_resource_ssh_banner_timeout.py::test_host_keys_checked_against_mounted_known_hosts -v`
Expected: FAIL (`known_hosts_file` is `None`).

- [ ] **Step 3: Change `SSHResource`.** Delete the `no_host_key_check` override
      with its comment and the `_warn_about_host_key_options` no-op with its
      comment. Add
      `known_hosts_file: str | None = "/etc/secret-volume/known_hosts"` with a
      one-line comment naming the 1Password item it is mounted from.

- [ ] **Step 4: Add the file secret to the codespace bootstrap.** Append
      `("Data Team", "SSH Known Hosts", "known_hosts")` to `_FILE_SECRETS` in
      `tests/conftest.py`.

- [ ] **Step 5: Run the offline SSH tests**

Run (background; the loopback suites take 2-3 min):
`uv run pytest tests/resources/test_resource_ssh_banner_timeout.py tests/resources/test_resource_ssh_listdir.py tests/resources/test_resource_repr.py tests/resources/test_resource_ssh_rekey.py -v`
Expected: all pass. If the session bootstrap fails on `op read` for
`SSH Known Hosts`, the item does not exist yet: stop and report.

- [ ] **Step 6: Commit** the three files with
      `feat(ssh): check host keys against the mounted known_hosts file`, body
      `Refs #6712`.

### Task 2: Mount `op-ssh-known-hosts` in every code location

**Files:**

- Modify: `.k8s/1password/items.yaml`
- Modify:
  `src/teamster/code_locations/{kipptaf,kippcamden,kippnewark,kipppaterson,kippmiami}/dagster-cloud.yaml`

**Interfaces:**

- Consumes: the path from Task 1.

- [ ] **Step 1: Add the `OnePasswordItem`** `op-ssh-known-hosts`, namespace
      `dagster-cloud`, `itemPath: vaults/Data Team/items/SSH Known Hosts`,
      matching the neighbouring entries.

- [ ] **Step 2: kipptaf.** Add a `secret` source to the existing `secret-volume`
      projected volume: name `op-ssh-known-hosts`, item key `known_hosts`, path
      `known_hosts`.

- [ ] **Step 3: kippcamden, kippnewark, kipppaterson, kippmiami.** Add a
      `secret-volume` volume (projected, the one source above) and a read-only
      mount at `/etc/secret-volume`, next to any existing volume. kippmiami
      gains its first `volume_mounts`/`volumes` keys under
      `container_context.k8s`.

- [ ] **Step 4: Verify**

Run: `uv run pytest tests/test_k8s_config.py -v` and
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .k8s/1password/items.yaml src/teamster/code_locations/*/dagster-cloud.yaml </dev/null`
Expected: pass, no lint findings.

- [ ] **Step 5: Commit** with
      `feat(k8s): mount SSH known_hosts in every code     location`, body
      `Refs #6712`.

### Task 3: Collect host keys (the user runs it)

**Files:** none in git. A script in the session scratchpad.

- [ ] **Step 1: Write the collection script** in the scratchpad. It runs with
      the code server's own Python and environment (paramiko is in the image),
      reads each location's `*_SFTP_HOST`/`*_SFTP_HOST_IP`/`*_SFTP_PORT` and
      `PS_SSH_HOST`/`PS_SSH_PORT` variables, opens a paramiko `Transport`, and
      prints one known_hosts line per host via `known_hosts_name` from
      `dagster_ssh.host_keys`. For hosts whose resource sets
      `enable_legacy_rsa=True`, request `ssh-rsa`.
- [ ] **Step 2: Hand the user the command** to run it with `kubectl exec` in
      each code location's code server pod, and the instruction to paste the
      combined, de-duplicated output into the `known_hosts` field.
- [ ] **Step 3: User confirms** the item exists; rerun Task 1 Step 5.

### Task 4: Branch deployment check and PR

- [ ] **Step 1:** Push, open the PR (`Closes #6712`), and confirm in the branch
      deployment that every SFTP sensor tick connects (Dagster+ sensor ticks for
      each location). A tick failing on an unknown or changed key means a
      missing or wrong known_hosts line: fix it in 1Password, not in code.

## Handoff

The Claude runner pilot's SFTP path needs the `renlearn-sftp` proxy's host key
in the runner pod. That is a separate change to `.k8s/claude-runner/`; the user
decides whether it joins this PR or a follow-up.
