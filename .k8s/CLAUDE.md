# CLAUDE.md — `.k8s/`

Helm overrides and deploy scripts for Dagster Cloud agent and 1Password Connect
on GKE Autopilot. Agent lifecycle, eviction and priority, troubleshooting, and
agent error observability are incident runbooks: invoke the `dagster-k8s-ops`
skill.

## Cluster

- GKE Autopilot: `autopilot-cluster-dagster-hybrid-1` in `us-central1`
  (`kubectl config current-context`).
- **`kubectl` from the Claude Bash tool is classifier-blocked regardless of
  in-conversation consent** — even read-only `kubectl config current-context`.
  Hand cluster ops (`kubectl apply` of 1Password items, secret-key verification)
  to the user, like `git push origin main`; don't retry.
- `kubectl cordon` is ineffective on Autopilot — Google manages node lifecycle
  and may ignore cordon or replace the node entirely.

## Helm

- **`.k8s/setup.sh` is the prerequisite bootstrap for
  `.k8s/dagster/install.sh`** — it installs the
  helm/kubectl/gke-gcloud-auth-plugin toolchain to `~/.local/bin` (no root;
  checksum-verified), runs `gcloud auth login`, fetches cluster credentials, and
  creates the `dagster-cloud` namespace. install.sh is deploy-only;
  `helm: command not found` or `cluster unreachable` means setup.sh wasn't run —
  don't add bootstrap logic to install.sh.
- `values.yaml` is auto-downloaded from Helm — never edit. All customizations go
  in `values-override.yaml`.
- **Helm deploy is manual** — editing `values-override.yaml` is fine, but
  changes only take effect after `helm upgrade`. `git push` builds code location
  images, not Helm agent config.
- `deploymentStartupTimeout` (Helm `workspace` key, chart default 300s) — time
  the agent waits for the code server Deployment to become ready, i.e. for the
  pod to be SCHEDULED (value in `values-override.yaml`). This is the timeout
  that fires during a NAP `FailedScheduling` wait. Raising it also raises the
  agent's worst-case first reconcile, so the `readinessProbe` `failureThreshold`
  and `DAGSTER_CLOUD_CLEANUP_SERVER_GRACE_PERIOD_SECONDS` must move with it,
  along with `install.sh`'s `rollout status --timeout`.
- `serverProcessStartupTimeout` (Helm `workspace` key, default 180s) — time the
  agent waits for a code server gRPC ping after the Deployment exists. Fires on
  slow definitions import, not on failed placement. Value in
  `values-override.yaml`.

## Scheduling

- **Hard multi-key `nodeSelector`** — Autopilot NAP only provisions matching
  nodes for `required` / `nodeSelector` constraints. `preferred*` is scheduler
  scoring against existing nodes and does NOT drive provisioning. With only
  `preferred`, NAP falls back to default N4 amd64 and every weighted preference
  scores 0 — same trap for `preferred kubernetes.io/arch: arm64`.
- **Multi-key allowed; multi-value not** — Warden
  (`autopilot-compute-class-limitation`) rejects multiple values for the same
  key but accepts multiple keys. Use `cloud.google.com/compute-class` +
  `kubernetes.io/arch` together to hard-pin both class and CPU architecture.
- **Custom ComputeClasses (CCCs): `podFamily` rules only.** A CCC whose
  priorities use `podFamily` keeps per-pod billing and honors
  `safe-to-evict: "false"` against autoscaler scale-down. A CCC with
  machine-family or machine-type rules bills per VM plus a management fee, and
  our pods don't fill a node, so do not use those.
- **Pod placement** — code server and run/step pods use the `dagster-arm-first`
  CCC (`extraManifests`): `general-purpose-arm` first, `general-purpose` amd64
  when GKE cannot provision arm64. Their `nodeSelector` names only the class (an
  arch key would disable the fallback), and they carry an explicit
  `kubernetes.io/arch=arm64:NoSchedule` toleration, since Autopilot adds it only
  to pods that select arm64. A code server that fell back stays on amd64 (the
  pricier tier) until its next redeploy. The agent pins to built-in Scale-Out
  amd64 (image is amd64-only). Asserted in `tests/test_k8s_config.py`.
- **Class priorities steer only new nodes.** kube-scheduler packs pods onto any
  existing node of the class, so after a stockout a busy amd64 node keeps taking
  every new run/step pod. The class sets `activeMigration.optimizeRulePriority`
  to move work back to arm64 once it has capacity. Migration never evicts a
  `safe-to-evict: "false"` pod, so a running step is never killed. Unverified
  (#6077): whether GKE's own migration cordon (not `kubectl cordon`) applies to
  an amd64 node it cannot fully drain. If amd64 nodes still outlive a stockout,
  that is why.
- **Keep the amd64 fallback, even though most new nodes come up amd64.**
  `general-purpose-arm` provisions `e4a`, which often stocks out in our zones,
  and GKE critical-pod preemptions hit run/step pods only on amd64 nodes. Run
  retries absorb those preemptions. Do not pin back to built-in Scale-Out arm64
  (`t2a`): its stockouts trip Dagster's start timeout, which fails runs for
  good. Do not add a `machineFamily: t2a` rule either (per-VM billing, see
  above). `general-purpose` and `general-purpose-arm` are the only `podFamily`
  values, so no per-pod rule reaches another arm series.
- **No node affinity on CCC pods carrying `safe-to-evict`.** Autopilot treats
  the annotation as an extended-duration request and adds a
  `cloud.google.com/extended-duration-pods` key, which Warden
  (`autogke-node-affinity-selector-limitation`) rejects next to node affinity.
  Pod anti-affinity is fine.
- **CCC pods get no extended run time.** `safe-to-evict` still blocks autoscaler
  scale-down, but node upgrades and maintenance can drain them (the cluster's
  maintenance window is weekends). A drained code server is recreated by its
  Deployment; a drain during the agent's metadata upload can still leave the
  location in a terminal `ERROR` (see `dagster-k8s-ops`).
- **Do NOT use `Balanced` or `Performance`** — Balanced minimum requests (1 vCPU
  / 4 GiB) exceed ours (`values-override.yaml`). Performance bills per node.
- **Request floors**: `dagster-arm-first` pods have a 0.5 vCPU / 0.5 GiB
  minimum; the agent (Scale-Out with anti-affinity) has 0.5 vCPU / 2 GiB.
  Leaving the CCC does not lower CPU: `safe-to-evict` sets the same 0.5 vCPU
  floor on the default class. The 50m bursting minimum applies only to plain
  default-class pods (the 1Password pods).
- **`safe-to-evict: "false"` (extended-duration) is on agent, run, and code
  server pods.** It blocks cluster autoscaler eviction on both built-in
  Scale-Out and the `dagster-arm-first` CCC. Mutually exclusive with spot; do
  not move any of them to a spot tier. Run pods also have `podFailurePolicy`
  (`DisruptionTarget` → `Ignore`) as a secondary guard for non-autoscaler
  disruptions; the agent does not. The code-server annotation depends on run
  pods and code servers sharing priority 0: reintroducing a priority gap turns
  it back into a preemption storm. Asserted in `tests/test_k8s_config.py`.
- **Spot + built-in Scale-Out + arch is supported under pod-priced billing** —
  set `cloud.google.com/gke-spot: "true"` alongside the compute-class + arch
  nodeSelector; Autopilot auto-injects the toleration. Mutually exclusive with
  `safe-to-evict: "false"`. Code-server spot reclaim triggers full agent
  reconciliation cascade (cold start + ClusterIP churn) — factor into cost
  analysis.
- **Run/step pods and code servers both run at priority 0.** Do not add a
  `priorityClassName` to either. A run pod that fits nowhere therefore waits for
  NAP instead of preempting. A higher run-pod priority preempts code servers
  mid-upload and leaves the location in terminal `ERROR`. Only the agent carries
  a PriorityClass (`dagster-agent`, 1000), and it lives on amd64 nodes where it
  competes with nothing. Asserted in `tests/test_k8s_config.py`.
- **Code server topology spread** uses `ScheduleAnyway` across
  `topology.kubernetes.io/zone` via `serverK8sConfig.podSpecConfig` — prefers
  cross-zone but allows same-zone during capacity exhaustion (do not switch to
  `DoNotSchedule`, which would block code-server rollouts when one zone is
  full).

## 1Password Connect secret keys

k8s Secret keys come from the 1Password field's internal name, not the UI label.
Known re-mappings on SFTP items: `password` → `newPassword`, `host` → `url`.
Verify before writing `secretKeyRef.key`:
`kubectl -n dagster-cloud get secret <op-name> -o jsonpath='{.data}' | jq keys`.
Custom (user-added) text fields sync under their label verbatim; the remaps
above only hit built-in login/SFTP-template fields.

## Security

- **Security contexts** on workspace (`serverK8sConfig`) and run
  (`runK8sConfig`) pods: `runAsNonRoot`, UID/GID 1234 (matches Dockerfile
  `teamster` user), `allowPrivilegeEscalation: false`, all capabilities dropped.
  `readOnlyRootFilesystem` intentionally omitted (dbt/Dagster write to `/tmp`).
- **`onlyAllowUserDefinedK8sConfigFields`** restricts what `dagster-cloud.yaml`
  and `dagster-k8s/config` tags can set: `resources`, `env`, `volumeMounts`,
  `nodeSelector`, `affinity`, `volumes`, `annotations`, and
  `ttlSecondsAfterFinished`. Everything else is locked to Helm chart values.

## gRPC Worker Threads

`DAGSTER_GRPC_MAX_WORKERS` (env var on code server pods via
`serverK8sConfig.containerConfig.env`) sets the gRPC thread pool size. Each
sensor eval, schedule eval, and health check holds one thread for its duration.
Unset default is `min(32, cpu_count + 4)` — ~5 on 0.5 vCPU pods, too low for
locations with many sensors. The global value is in `values-override.yaml`.

Sizing: sensors + (peak concurrent schedules / 3) + 3 headroom. Idle threads
cost ~1MB each, zero CPU (GIL). Changes require `helm upgrade` (see Helm
section) and only take effect on **new** code server pods — existing pods must
be recycled.

## Resource Config Inheritance

Three pod types, three config sources:

| Pod type        | Name pattern        | Base config                                                                        | Override                                           |
| --------------- | ------------------- | ---------------------------------------------------------------------------------- | -------------------------------------------------- |
| Code server     | `<location>-prod-*` | `serverK8sConfig` (Helm) + per-location `server_k8s_config` (`dagster-cloud.yaml`) | —                                                  |
| Run coordinator | `dagster-run-*`     | `runK8sConfig` (Helm) + per-location `run_k8s_config` (`dagster-cloud.yaml`)       | —                                                  |
| Step worker     | `dagster-step-*`    | same as run coordinator                                                            | `op_tags["dagster-k8s/config"]` deep-merges on top |

"Same as run coordinator" includes annotations, priorityClassName, and affinity
— `K8sStepHandler` inherits the full `run_k8s_config` from `K8sRunLauncher`.

Per-location `server_k8s_config` in `dagster-cloud.yaml` deep-merges with global
`serverK8sConfig` (Dagster default `K8sConfigMergeBehavior.DEEP`) —
`podAntiAffinity` from per-location and `nodeAffinity` from global coexist.

`op_tags` at or below the `runK8sConfig` limit are redundant — remove them when
bumping the base. CPU limits live in three places: Python `op_tags` dicts, YAML
config files (`config/*.yaml`), and Helm values. Scan all three when changing
defaults.

**`jobSpecConfig` accepts any K8s Job spec field** via Dagster's `Permissive()`
schema in `UserDefinedDagsterK8sConfig`. snake_case/camelCase handled
automatically by `k8s_snake_case_dict` → `k8s_model_from_dict`. Including newer
fields like `podFailurePolicy` (K8s 1.31+ GA) that aren't in Dagster's typed
schema. Dagster default `backoffLimit` is **0** (not K8s default 6) —
`DEFAULT_K8S_JOB_BACKOFF_LIMIT` in `dagster_k8s/job.py`.

## Pod Labels (for selectors / PDBs / anti-affinity)

Code server pods (`<location>-prod-*`) carry `managed_by: K8sUserCodeLauncher`,
`deployment_name: prod`, `location_name: <loc>` — already used by the
per-location PDB selectors in `extraManifests`.

Agent pods (`user-cloud-dagster-cloud-agent-*`) carry
`app.kubernetes.io/name: dagster-cloud-agent`.

**Self-exclusion pitfall on run/step anti-affinity**: do NOT use
`app.kubernetes.io/name: dagster` as an anti-affinity `labelSelector` ON a
run/step pod — that label is on the pod itself, so the selector would self-match
and block scheduling everywhere. Use code-server-specific labels
(`managed_by: K8sUserCodeLauncher`) or agent-specific labels
(`app.kubernetes.io/name: dagster-cloud-agent`) when the anti-affinity target is
a different pod type.

## Dagster+ Deployment Settings

`dagster-cloud deployment settings get/set-from-file` — requires
`DAGSTER_CLOUD_API_TOKEN` (not in codespace; user must run or supply token).
Full settings list: `run_monitoring`, `run_retries`, `concurrency`,
`sso_default_role`, `default_sensor_timeout`, `default_schedule_timeout`,
`non_isolated_runs`, `auto_materialize`, `branch_deployments`. The
sensor/schedule timeouts (default 300s) ARE configurable.

`run_monitoring.start_timeout_seconds` only fires for runs in `STARTING` /
`NOT_STARTED` status — does NOT catch dispatch-to-pod-confirmed stalls (run is
already `STARTED` at LAUNCH_RUN dispatch, before pod confirmation).

`run_monitoring.max_runtime_seconds` (the run-level ceiling) is a
deployment-wide default — NOT set per-job in `src/teamster`. Override one job
via a `dagster/max_runtime` run tag.
