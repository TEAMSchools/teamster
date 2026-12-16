"""Offline invariants for the credential-proxy manifests (no cluster needed)."""

import re
from pathlib import Path

import pytest
import yaml

MANIFEST_DIR = Path(__file__).parents[2] / ".k8s/claude-runner/proxies"
NS = "claude-proxies"
DNS_PORTS = [("UDP", 53), ("TCP", 53)]
GOOGLE_METADATA = {
    ("ipBlock:169.254.169.252/32", 988),
    ("ipBlock:169.254.169.254/32", 80),
}

# name -> (port, egress destinations as {(host or ipBlock:cidr, port)})
EXPECTED = {
    "overgrad-proxy": (8080, {("api.overgrad.com", 443)}),
    "deanslist-proxy": (8080, {("REPLACE_ME_DEANSLIST_HOST", 443)}),
    "directory-proxy": (
        8080,
        {
            ("admin.googleapis.com", 443),
            ("iamcredentials.googleapis.com", 443),
            ("oauth2.googleapis.com", 443),
        }
        | GOOGLE_METADATA,
    ),
    "renlearn-sftp": (2222, {("REPLACE_ME_RENLEARN_HOST", 22)}),
    "illuminate-pg": (
        6432,
        {("REPLACE_ME_ILLUMINATE_HOST", "REPLACE_ME_ILLUMINATE_PORT")},
    ),
    "ldap-proxy": (
        1389,
        {("ipBlock:REPLACE_ME_LDAP_HOST_IP/32", "REPLACE_ME_LDAP_PORT")},
    ),
    "ps-tunnel": (1521, {("REPLACE_ME_PS_SSH_HOST", "REPLACE_ME_PS_SSH_PORT")}),
}

# the runner's resources hard-code these client-side ports
SERVICE_PORT = {"renlearn-sftp": 22, "illuminate-pg": 5432}

ALLOWED_PLACEHOLDERS = {
    "REPLACE_ME_REGISTRY",
    "REPLACE_ME_TAG",
    "REPLACE_ME_VAULT",
    "REPLACE_ME_DIRECTORY_GSA",
    "REPLACE_ME_DEANSLIST_HOST",
    "REPLACE_ME_RENLEARN_HOST",
    "REPLACE_ME_RENLEARN_KNOWN_HOSTS",
    "REPLACE_ME_ILLUMINATE_HOST",
    "REPLACE_ME_ILLUMINATE_PORT",
    "REPLACE_ME_LDAP_HOST_IP",
    "REPLACE_ME_LDAP_PORT",
    "REPLACE_ME_PS_SSH_HOST",
    "REPLACE_ME_PS_SSH_PORT",
    "REPLACE_ME_PS_ORACLE_HOST",
}

LOCAL_IMAGE = re.compile(
    r"^REPLACE_ME_REGISTRY/claude-(http-proxy|ps-tunnel|ldap-proxy):REPLACE_ME_TAG$"
)
DIGEST_IMAGE = re.compile(r"^[a-z0-9./-]+(:[\w.-]+)?@sha256:[0-9a-f]{64}$")
DIRECTORY_SCOPES = (
    "https://www.googleapis.com/auth/admin.directory.user.readonly,"
    "https://www.googleapis.com/auth/admin.directory.group.readonly"
)


@pytest.fixture(scope="module")
def all_docs():
    docs = []
    for path in sorted(MANIFEST_DIR.glob("*.yaml")):
        docs += [d for d in yaml.safe_load_all(path.read_text()) if d]
    return docs


def of_kind(docs, kind):
    return [d for d in docs if d["kind"] == kind]


@pytest.fixture(scope="module")
def deployments(all_docs):
    return {d["metadata"]["name"]: d for d in of_kind(all_docs, "Deployment")}


def selects(policy, name):
    return policy["spec"]["podSelector"] == {
        "matchLabels": {"app.kubernetes.io/name": name}
    }


def test_manifests_exist(all_docs, deployments):
    assert all_docs
    assert set(deployments) == set(EXPECTED)


def test_no_secret_reaches_the_runner_namespace(all_docs):
    # the 1Password operator syncs a Secret into the OnePasswordItem's namespace
    bad = [
        d
        for d in all_docs
        if d["kind"] in {"Secret", "OnePasswordItem"}
        and d["metadata"].get("namespace") != NS
    ]
    assert not bad
    assert not [
        d for d in all_docs if d["metadata"].get("namespace") == "claude-runner"
    ]
    assert not of_kind(all_docs, "Secret"), "secrets come only from 1Password"


def test_workloads_are_labeled(deployments):
    for name, d in deployments.items():
        assert d["metadata"]["namespace"] == NS
        labels = d["spec"]["template"]["metadata"]["labels"]
        assert labels["app.kubernetes.io/name"] == name
        assert labels["app.kubernetes.io/part-of"] == "claude-proxies"
        assert d["spec"]["selector"]["matchLabels"] == {"app.kubernetes.io/name": name}


def test_services_expose_only_the_proxy_port(all_docs):
    services = {d["metadata"]["name"]: d for d in of_kind(all_docs, "Service")}
    assert set(services) == set(EXPECTED)
    for name, (port, _) in EXPECTED.items():
        spec = services[name]["spec"]
        assert spec["selector"] == {"app.kubernetes.io/name": name}
        assert [p["port"] for p in spec["ports"]] == [SERVICE_PORT.get(name, port)]
        assert [p["targetPort"] for p in spec["ports"]] == [port]
        assert spec.get("type", "ClusterIP") == "ClusterIP"


def test_every_proxy_accepts_only_the_runner(all_docs):
    policies = {d["metadata"]["name"]: d for d in of_kind(all_docs, "NetworkPolicy")}
    for name, (port, _) in EXPECTED.items():
        pol = policies[name]
        assert selects(pol, name)
        assert set(pol["spec"]["policyTypes"]) == {"Ingress", "Egress"}
        (rule,) = pol["spec"]["ingress"]
        assert rule["from"] == [
            {
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "claude-runner"}
                },
                "podSelector": {
                    "matchLabels": {"app.kubernetes.io/name": "claude-runner"}
                },
            }
        ]
        assert [p["port"] for p in rule["ports"]] == [port]


def egress_destinations(all_docs, name):
    found = set()
    for d in of_kind(all_docs, "FQDNNetworkPolicy"):
        if selects(d, name):
            assert d["apiVersion"] == "networking.gke.io/v1alpha1"
            for rule in d["spec"]["egress"]:
                for m in rule["matches"]:
                    assert set(m) == {"name"}, "no wildcard patterns"
                    found |= {(m["name"], p["port"]) for p in rule["ports"]}
    for d in of_kind(all_docs, "NetworkPolicy"):
        if not selects(d, name):
            continue
        for rule in d["spec"]["egress"]:
            to = rule["to"]
            if to == [
                {
                    "namespaceSelector": {
                        "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                    },
                    "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
                }
            ]:
                assert [(p["protocol"], p["port"]) for p in rule["ports"]] == DNS_PORTS
                continue
            for t in to:
                assert set(t) == {"ipBlock"}
                assert set(t["ipBlock"]) == {"cidr"}
                found |= {
                    (f"ipBlock:{t['ipBlock']['cidr']}", p["port"])
                    for p in rule["ports"]
                }
    return found


def test_every_proxy_has_only_its_upstream_egress(all_docs):
    for name, (_, upstreams) in EXPECTED.items():
        assert egress_destinations(all_docs, name) == upstreams, name


def test_namespace_default_denies(all_docs):
    (ns,) = [d for d in of_kind(all_docs, "Namespace")]
    assert ns["metadata"]["name"] == NS
    deny = [
        d for d in of_kind(all_docs, "NetworkPolicy") if d["spec"]["podSelector"] == {}
    ]
    assert len(deny) == 1
    spec = deny[0]["spec"]
    assert set(spec["policyTypes"]) == {"Ingress", "Egress"}
    assert "ingress" not in spec
    assert "egress" not in spec


def pod_spec(d):
    return d["spec"]["template"]["spec"]


def test_pods_are_locked_down(deployments):
    for name, d in deployments.items():
        spec = pod_spec(d)
        pod_sc = spec["securityContext"]
        assert pod_sc["runAsNonRoot"] is True, name
        assert pod_sc["runAsUser"] > 0
        assert pod_sc["seccompProfile"] == {"type": "RuntimeDefault"}
        assert spec.get("hostNetwork") is not True
        for c in spec["containers"] + spec.get("initContainers", []):
            sc = c["securityContext"]
            assert sc["allowPrivilegeEscalation"] is False, name
            assert sc["capabilities"] == {"drop": ["ALL"]}, name
            assert sc["readOnlyRootFilesystem"] is True, name
            assert sc.get("privileged") is not True


def test_images_run_as_the_uid_they_were_built_for(deployments):
    uids = {
        "overgrad-proxy": 10001,
        "deanslist-proxy": 10001,
        "directory-proxy": 10001,
        "ps-tunnel": 10001,
        "ldap-proxy": 10001,
        "renlearn-sftp": 1000,
        "illuminate-pg": 70,
    }
    for name, d in deployments.items():
        assert pod_spec(d)["securityContext"]["runAsUser"] == uids[name]


def test_only_directory_proxy_mounts_a_service_account_token(deployments):
    for name, d in deployments.items():
        spec = pod_spec(d)
        if name == "directory-proxy":
            assert spec["automountServiceAccountToken"] is True
            assert spec["serviceAccountName"] == "directory-proxy"
        else:
            assert spec["automountServiceAccountToken"] is False, name
            assert "serviceAccountName" not in spec, name


def test_directory_proxy_holds_no_secret_and_asks_for_read_only_scopes(
    all_docs, deployments
):
    spec = pod_spec(deployments["directory-proxy"])
    assert not [v for v in spec.get("volumes", []) if "secret" in v]
    (c,) = spec["containers"]
    assert all("valueFrom" not in e for e in c["env"])
    env = {e["name"]: e["value"] for e in c["env"]}
    assert env["PROXY_MODE"] == "google"
    assert env["PROXY_GOOGLE_SCOPES"] == DIRECTORY_SCOPES
    (sa,) = [d for d in of_kind(all_docs, "ServiceAccount")]
    assert sa["metadata"]["name"] == "directory-proxy"
    assert "iam.gke.io/gcp-service-account" in sa["metadata"]["annotations"]


def test_images_are_pinned_by_digest_or_local(deployments):
    for name, d in deployments.items():
        for c in pod_spec(d)["containers"]:
            img = c["image"]
            assert LOCAL_IMAGE.match(img) or DIGEST_IMAGE.match(img), (name, img)
            assert c.get("imagePullPolicy", "IfNotPresent") != "Never"


def test_only_listed_placeholders_remain(all_docs):
    text = "\n".join(p.read_text() for p in MANIFEST_DIR.glob("*.yaml"))
    assert set(re.findall(r"REPLACE_ME_[A-Z_]+", text)) <= ALLOWED_PLACEHOLDERS
    assert "REPLACE_ME" not in re.sub(r"REPLACE_ME_[A-Z_]+", "", text)


def test_secrets_come_only_from_the_operators_secrets(all_docs, deployments):
    item_names = {d["metadata"]["name"] for d in of_kind(all_docs, "OnePasswordItem")}
    for d in of_kind(all_docs, "OnePasswordItem"):
        assert d["spec"]["itemPath"].startswith("vaults/REPLACE_ME_VAULT/items/")
    refs = set()
    for d in deployments.values():
        spec = pod_spec(d)
        refs |= {
            v["secret"]["secretName"] for v in spec.get("volumes", []) if "secret" in v
        }
        for c in spec["containers"]:
            refs |= {
                e["valueFrom"]["secretKeyRef"]["name"]
                for e in c.get("env", [])
                if "valueFrom" in e
            }
    assert refs
    assert refs <= item_names


def test_pgbouncer_trusts_the_network_and_has_no_console(all_docs):
    (cm,) = [
        d
        for d in of_kind(all_docs, "ConfigMap")
        if d["metadata"]["name"] == "illuminate-pg"
    ]
    ini = cm["data"]["pgbouncer.ini"]
    assert re.search(r"^auth_type\s*=\s*trust$", ini, re.M)
    assert not re.search(r"^(admin_users|stats_users)\b", ini, re.M)
    assert re.search(r"^unix_socket_dir\s*=\s*$", ini, re.M)
    assert re.search(
        r"^server_tls_sslmode\s*=\s*(require|verify-ca|verify-full)$", ini, re.M
    )


def test_sshpiper_script_pins_the_upstream_and_checks_its_host_key(all_docs):
    (cm,) = [
        d
        for d in of_kind(all_docs, "ConfigMap")
        if d["metadata"]["name"] == "renlearn-sftp"
    ]
    lua = cm["data"]["route.lua"]
    assert "REPLACE_ME_RENLEARN_HOST:22" in lua
    assert "known_hosts_data" in lua
