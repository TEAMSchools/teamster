# Verify SFTP host keys with a known_hosts file (#6712)

## Intent

Every `SSHResource` (about 20 SFTP sources plus the PowerSchool tunnel) accepts
any server's host key, because our subclass sets `no_host_key_check = True`. A
machine on the network path could pose as a vendor's server and collect our
credentials. After this change, a connection to a host whose key we have not
recorded fails.

## Goals and non-goals

- Goal: one recorded host key list that every code location's server and run
  pods read, and no `no_host_key_check` default in our subclass.
- Goal: a changed vendor host key is fixed by editing 1Password, not by a code
  deploy.
- Non-goal: per-resource key files or per-resource configuration.
- Anti-goal: publishing SFTP hostnames in this public repo. They reach the code
  only as secret environment variables today, so a known_hosts file in git or in
  the image is out.

## Approaches

- A. One known_hosts file committed and shipped in the image. Least setup, but
  publishes the hostnames and needs a deploy for every key change. Rejected.
- B. One environment variable per resource holding its keys, written to a temp
  file by our subclass. About 20 new 1Password fields and file-writing code.
  Rejected as more moving parts for the same protection.
- C. **Picked.** One 1Password item with a `known_hosts` field, synced by the
  1Password operator and added to the projected secret volume every code
  location already mounts. Our subclass points dagster-ssh's `known_hosts_file`
  at the mounted path.

## Design

- 1Password: a new item in the Data Team vault holding a `known_hosts` field
  with one entry per SFTP host and the PowerSchool tunnel host. Use
  `[host]:port` form when the port is not 22. Hosts with
  `enable_legacy_rsa=True` advertise only `ssh-rsa`, so their entries must use
  that key type.
- `.k8s/1password/items.yaml`: a `OnePasswordItem` for the new item.
- Each `src/teamster/code_locations/*/dagster-cloud.yaml`: one more `secret`
  source in the existing projected volume, key `known_hosts`, path
  `known_hosts`.
- `src/teamster/libraries/ssh/resources.py`: delete the `no_host_key_check`
  override and its `_warn_about_host_key_options` no-op; default
  `known_hosts_file` to the mounted path. dagster-ssh treats a missing
  `known_hosts_file` as an error, so a pod without the mount fails loudly
  instead of skipping the check.
- Tests: `tests/resources/test_resource_ssh_banner_timeout.py` asserts the
  current default and carries the `TODO(#6712)`; update it to assert the new
  default. Live tests under `tests/resources/test_resource_ssh*.py` run in the
  codespace, where the mount does not exist; the test setup must supply the same
  file.

## Rollout order

1. Collect the host keys from inside the cluster (several vendors allowlist our
   egress IPs, and the hostnames live in Kubernetes secrets), and fill the
   1Password field.
2. Merge. The secret mount and the new default ship together; step 1 must be
   done first or every SFTP sensor fails on its next tick.
3. Confirm every SFTP sensor tick connects in a branch deployment before merge.

## Left to the builder

- How the codespace test setup supplies the known_hosts file.
- The exact mounted path and the 1Password item name.
- The key-collection command (a one-off `ssh-keyscan` pod), handed to the user
  to run.
