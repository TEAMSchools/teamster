"""Offline invariants for the runner namespace and Job template (no cluster needed)."""

import copy
import json
import re
from pathlib import Path

import pytest
from test_proxy_manifests import DNS_PORTS, DNS_TO, load_docs, of_kind, selects

RUNNER_DIR = Path(__file__).parents[2] / ".k8s/claude-runner/runner"
NS = "claude-runner"
ORACLE = "claude-runner-powerschool-oracle"
KNOWN_HOSTS = "claude-runner-known-hosts"
ALLOWED_FQDNS = {
    "api.anthropic.com",
    "pypi.org",
    "files.pythonhosted.org",
    "bigquery.googleapis.com",
    "bigquerystorage.googleapis.com",
    "oauth2.googleapis.com",
    "sts.googleapis.com",
}
PROXY_PORTS = {
    "overgrad-proxy": 8080,
    "deanslist-proxy": 8080,
    "directory-proxy": 8080,
    "renlearn-sftp": 2222,
    "illuminate-pg": 6432,
    "ldap-proxy": 1389,
    "ps-tunnel": 1521,
}
METADATA = {("169.254.169.254/32", 80), ("169.254.169.252/32", 988)}
ALLOWED_PLACEHOLDERS = {
    "REPLACE_ME_RUNNER_IMAGE",
    "REPLACE_ME_ACCOUNT_ID",
    "REPLACE_ME_PILOT_PROJECT",
    "REPLACE_ME_VAULT",
    "REPLACE_ME_ILLUMINATE_DBNAME",
    "REPLACE_ME_ILLUMINATE_USER",
    "REPLACE_ME_WORKSPACE_CUSTOMER_ID",
}
EXPECTED_ARGS = [
    "self-hosted-runner",
    "--capacity",
    "1",
    "--lock-to-account",
    "REPLACE_ME_ACCOUNT_ID",
    "--use-anthropic-git-proxy",
    "--kill-session-after-min",
    "480",
    "--release-idle-session-min",
    "30",
    "--confine-repo-settings",
    "enforce",
    "--base-dir",
    "/var/lib/claude-runner",
    "--repository-folder",
    "TEAMSchools/teamster=/workspaces/teamster",
    "--exec-path",
    "/usr/local/bin/claude-session-wrapper",
    "--environment-secret-file",
    "/etc/claude/work-order/environment-secret",
]


@pytest.fixture(scope="module")
def all_docs():
    return load_docs(RUNNER_DIR)


def job(docs):
    (j,) = of_kind(docs, "Job")
    return j


def pod(docs):
    return job(docs)["spec"]["template"]["spec"]


def container(docs):
    (c,) = pod(docs)["containers"]
    return c


def test_no_secret_rbac_or_deployment_objects(all_docs):
    banned = {
        "Secret",
        "Role",
        "RoleBinding",
        "ClusterRole",
        "ClusterRoleBinding",
        "Deployment",
    }
    assert not [d["kind"] for d in all_docs if d["kind"] in banned]


def test_only_onepassword_items_are_oracle_and_known_hosts(all_docs):
    items = of_kind(all_docs, "OnePasswordItem")
    assert {i["metadata"]["name"] for i in items} == {ORACLE, KNOWN_HOSTS}
    for item in items:
        assert item["metadata"]["namespace"] == NS
        assert item["spec"]["itemPath"].startswith("vaults/REPLACE_ME_VAULT/items/")


def test_nothing_references_the_environment_key():
    for p in RUNNER_DIR.glob("*.yaml"):
        assert "claude-runner-environment-secret" not in p.read_text(), p


def check_pod_secrets(docs):
    p = pod(docs)
    secret_vols = [v for v in p["volumes"] if "secret" in v]
    assert [v["secret"]["secretName"] for v in secret_vols] == ["__NAME__", KNOWN_HOSTS]
    vol, hosts_vol = secret_vols
    assert vol["secret"]["items"] == [
        {"key": "environment-secret", "path": "environment-secret"}
    ]
    assert hosts_vol["secret"]["items"] == [
        {"key": "known_hosts.txt", "path": "known_hosts.txt"}
    ]
    c = container(docs)
    for v, path in ((vol, "/etc/claude/work-order"), (hosts_vol, "/etc/secret-volume")):
        (mount,) = [m for m in c["volumeMounts"] if m["name"] == v["name"]]
        assert mount["mountPath"] == path
        assert mount["readOnly"] is True
    assert "envFrom" not in c
    refs = {
        e["valueFrom"]["secretKeyRef"]["name"] for e in c["env"] if "valueFrom" in e
    }
    assert refs == {ORACLE}


def test_pod_mounts_only_work_order_and_oracle(all_docs):
    check_pod_secrets(all_docs)
    assert not [
        v for v in pod(all_docs)["volumes"] if set(v) - {"name", "secret", "emptyDir"}
    ]


def check_fqdn(docs):
    (pol,) = of_kind(docs, "FQDNNetworkPolicy")
    assert pol["metadata"]["namespace"] == NS
    assert selects(pol, "claude-runner")
    names, ports = set(), []
    for rule in pol["spec"]["egress"]:
        for m in rule["matches"]:
            assert set(m) == {"name"}, "no wildcard patterns"
            names.add(m["name"])
        ports += [p["port"] for p in rule["ports"]]
    assert names == ALLOWED_FQDNS
    assert set(ports) == {443}


def proxy_to(name):
    return {
        "namespaceSelector": {
            "matchLabels": {"kubernetes.io/metadata.name": "claude-proxies"}
        },
        "podSelector": {"matchLabels": {"app.kubernetes.io/name": name}},
    }


def check_ip_egress(docs):
    nps = of_kind(docs, "NetworkPolicy")
    for d in nps:
        assert d["metadata"]["namespace"] == NS
    pols = [d for d in nps if d["spec"]["podSelector"] != {}]
    assert len(pols) == 1
    (pol,) = pols
    assert selects(pol, "claude-runner")
    assert set(pol["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert not pol["spec"].get("ingress")
    dns, proxies, metadata = False, {}, set()
    for rule in pol["spec"]["egress"]:
        if rule["to"] == DNS_TO:
            assert [(p["protocol"], p["port"]) for p in rule["ports"]] == DNS_PORTS
            dns = True
            continue
        for t in rule["to"]:
            if "ipBlock" in t:
                assert set(t["ipBlock"]) == {"cidr"}
                assert rule.get("ports"), "an ipBlock rule needs ports"
                metadata |= {(t["ipBlock"]["cidr"], p["port"]) for p in rule["ports"]}
            else:
                (name,) = [n for n in PROXY_PORTS if t == proxy_to(n)]
                proxies[name] = [p["port"] for p in rule["ports"]]
    assert dns
    assert proxies == {n: [p] for n, p in PROXY_PORTS.items()}
    assert metadata == METADATA


def check_default_deny(docs):
    denies = [
        d for d in of_kind(docs, "NetworkPolicy") if d["spec"]["podSelector"] == {}
    ]
    assert len(denies) == 1
    (deny,) = denies
    assert deny["metadata"]["namespace"] == NS
    assert set(deny["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert "ingress" not in deny["spec"]
    assert "egress" not in deny["spec"]
    (ns,) = of_kind(docs, "Namespace")
    assert ns["metadata"]["name"] == NS


def check_all(docs):
    check_fqdn(docs)
    check_ip_egress(docs)
    check_default_deny(docs)


def test_fqdn_egress_is_exactly_the_allowlist(all_docs):
    check_fqdn(all_docs)


def test_ip_egress_is_dns_proxies_and_metadata_only(all_docs):
    check_ip_egress(all_docs)


def test_namespace_default_denies_both_directions(all_docs):
    check_default_deny(all_docs)


def _extra_host(docs):
    of_kind(docs, "FQDNNetworkPolicy")[0]["spec"]["egress"][0]["matches"].append(
        {"name": "example.com"}
    )


def _vendor_host(docs):
    of_kind(docs, "FQDNNetworkPolicy")[0]["spec"]["egress"][0]["matches"].append(
        {"name": "github.com"}
    )


def _extra_policy(docs):
    docs.append(
        {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {"name": "wide", "namespace": NS},
            "spec": {"podSelector": {}, "policyTypes": ["Egress"], "egress": [{}]},
        }
    )


def _open_cidr(docs):
    (pol,) = [
        d for d in of_kind(docs, "NetworkPolicy") if d["spec"]["podSelector"] != {}
    ]
    pol["spec"]["egress"].append({"to": [{"ipBlock": {"cidr": "0.0.0.0/0"}}]})


def _port_80(docs):
    of_kind(docs, "FQDNNetworkPolicy")[0]["spec"]["egress"][0]["ports"].append(
        {"protocol": "TCP", "port": 80}
    )


def _drop_default_deny(docs):
    docs[:] = [
        d
        for d in docs
        if not (d["kind"] == "NetworkPolicy" and d["spec"]["podSelector"] == {})
    ]


@pytest.mark.parametrize(
    "mutate",
    [
        _extra_host,
        _vendor_host,
        _extra_policy,
        _open_cidr,
        _port_80,
        _drop_default_deny,
    ],
)
def test_loosened_policies_are_rejected(all_docs, mutate):
    docs = copy.deepcopy(all_docs)
    mutate(docs)
    with pytest.raises(AssertionError):
        check_all(docs)


def test_extra_secret_volume_is_rejected(all_docs):
    docs = copy.deepcopy(all_docs)
    pod(docs)["volumes"].append({"name": "x", "secret": {"secretName": "other"}})
    with pytest.raises(AssertionError):
        check_pod_secrets(docs)


def test_runner_args(all_docs):
    c = container(all_docs)
    assert c["args"] == EXPECTED_ARGS
    assert not [a for a in c["args"] if "push-outcome" in a]
    assert c["image"] == "REPLACE_ME_RUNNER_IMAGE"


def test_job_never_retries_and_cleans_up(all_docs):
    j = job(all_docs)
    assert j["metadata"]["name"] == "__NAME__"
    assert j["spec"]["backoffLimit"] == 0
    assert pod(all_docs)["restartPolicy"] == "Never"
    assert j["spec"]["ttlSecondsAfterFinished"] == 300
    assert j["spec"]["activeDeadlineSeconds"] > 480 * 60


def test_pod_lockdown(all_docs):
    p = pod(all_docs)
    assert p["automountServiceAccountToken"] is False
    assert p["serviceAccountName"] == "claude-runner"
    assert p["runtimeClassName"] == "gvisor"
    assert p["nodeSelector"] == {"kubernetes.io/arch": "amd64"}
    assert p["terminationGracePeriodSeconds"] >= 110
    assert p["securityContext"]["runAsNonRoot"] is True
    assert p["securityContext"]["runAsUser"] == 1000
    assert p.get("hostNetwork") is not True
    sc = container(all_docs)["securityContext"]
    assert sc["allowPrivilegeEscalation"] is False
    assert sc["capabilities"] == {"drop": ["ALL"]}
    assert sc.get("privileged") is not True
    labels = job(all_docs)["spec"]["template"]["metadata"]["labels"]
    assert labels["app.kubernetes.io/name"] == "claude-runner"


def test_runner_requests_cpu_memory_and_ephemeral_storage(all_docs):
    # Autopilot's defaults (1 GiB of ephemeral storage) are too small for a
    # venv sync and dbt. GKE Warden rejects a pod asking for more than 10Gi of
    # ephemeral storage, and only CPU and memory may burst past their requests.
    resources = container(all_docs)["resources"]
    requests, limits = resources["requests"], resources["limits"]
    assert {"cpu", "memory", "ephemeral-storage"} <= set(requests)
    size = requests["ephemeral-storage"]
    assert size.endswith("Gi") and int(size[:-2]) <= 10
    assert set(limits) == {"cpu", "memory"}


def test_service_account_uses_workload_identity(all_docs):
    (sa,) = of_kind(all_docs, "ServiceAccount")
    assert sa["metadata"]["name"] == "claude-runner"
    assert sa["metadata"]["namespace"] == NS
    assert sa["metadata"]["annotations"] == {
        "iam.gke.io/gcp-service-account": (
            "claude-runner@REPLACE_ME_PILOT_PROJECT.iam.gserviceaccount.com"
        )
    }
    assert sa["automountServiceAccountToken"] is False


def test_runner_settings_point_at_proxies(all_docs):
    # runtime variables of the pod, not a shell
    pod_vars = {e["name"]: e.get("value") for e in container(all_docs)["env"]}
    assert pod_vars["ILLUMINATE_DB_HOST"] == "illuminate-pg.claude-proxies.svc"
    assert pod_vars["ILLUMINATE_DB_PASSWORD"] == ""
    assert pod_vars["ILLUMINATE_DB_DATABASE"] == "REPLACE_ME_ILLUMINATE_DBNAME"
    assert pod_vars["RENLEARN_SFTP_HOST"] == "renlearn-sftp.claude-proxies.svc"
    assert pod_vars["RENLEARN_SFTP_USERNAME"] == "renlearn"
    assert pod_vars["RENLEARN_SFTP_PASSWORD"] == "renlearn-via-proxy"
    assert pod_vars["PS_DB_HOST"] == "ps-tunnel.claude-proxies.svc"
    assert pod_vars["PS_DB_PORT"] == "1521"
    assert pod_vars["GITHUB_USER"] == "claude_runner"
    # GoogleDirectoryResource reads it; the value stays out of this public repo
    assert (
        pod_vars["GOOGLE_WORKSPACE_CUSTOMER_ID"] == "REPLACE_ME_WORKSPACE_CUSTOMER_ID"
    )
    # the image sets these; a second copy in the template could drift
    assert "UV_PROJECT_ENVIRONMENT" not in pod_vars
    assert "DBT_PROFILES_DIR" not in pod_vars


def test_placeholders_are_known():
    text = "\n".join(p.read_text() for p in RUNNER_DIR.glob("*.yaml"))
    assert set(re.findall(r"REPLACE_ME_[A-Z_]+", text)) <= ALLOWED_PLACEHOLDERS
    assert "REPLACE_ME" not in re.sub(r"REPLACE_ME_[A-Z_]+", "", text)


def test_runner_turns_off_every_repo_mcp_server():
    # The runner's egress reaches none of them, so each would wait out its
    # startup timeout in every session. A server added to .mcp.json must be
    # added here too.
    repo = RUNNER_DIR.parents[2]
    servers = json.loads((repo / ".mcp.json").read_text())["mcpServers"]
    seeded = json.loads((RUNNER_DIR / "user-settings.json").read_text())
    assert sorted(seeded["disabledMcpjsonServers"]) == sorted(servers)
