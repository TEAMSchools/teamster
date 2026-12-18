"""Offline invariants for the credential-proxy manifests (no cluster needed)."""

import copy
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
            ("accounts.google.com", 443),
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
    "REPLACE_ME_ILLUMINATE_HOST",
    "REPLACE_ME_ILLUMINATE_PORT",
    "REPLACE_ME_ILLUMINATE_DBNAME",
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


def load_docs(manifest_dir=MANIFEST_DIR):
    docs = []
    for path in sorted(manifest_dir.glob("*.yaml")):
        docs += [d for d in yaml.safe_load_all(path.read_text()) if d]
    return docs


@pytest.fixture(scope="module")
def all_docs():
    return load_docs()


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


RUNNER_FROM = [
    {
        "namespaceSelector": {
            "matchLabels": {"kubernetes.io/metadata.name": "claude-runner"}
        },
        "podSelector": {"matchLabels": {"app.kubernetes.io/name": "claude-runner"}},
    }
]
DNS_TO = [
    {
        "namespaceSelector": {
            "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
        },
        "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
    }
]


def check_services(docs):
    services = {d["metadata"]["name"]: d for d in of_kind(docs, "Service")}
    assert set(services) == set(EXPECTED)
    for name, (port, _) in EXPECTED.items():
        assert services[name]["metadata"]["namespace"] == NS
        spec = services[name]["spec"]
        assert spec["selector"] == {"app.kubernetes.io/name": name}
        assert [p["port"] for p in spec["ports"]] == [SERVICE_PORT.get(name, port)]
        assert [p["targetPort"] for p in spec["ports"]] == [port]
        assert spec.get("type", "ClusterIP") == "ClusterIP"


def check_network_policies(docs):
    """Raise AssertionError unless the policies pin each proxy exactly.

    NetworkPolicies are additive, so every policy that exists must be accounted
    for: one default-deny, then one NetworkPolicy and at most one
    FQDNNetworkPolicy per proxy, each selecting exactly that proxy.
    """
    nps = of_kind(docs, "NetworkPolicy")
    fqdns = of_kind(docs, "FQDNNetworkPolicy")
    for d in nps + fqdns:
        assert d["metadata"].get("namespace") == NS, d["metadata"]["name"]

    deny = [d for d in nps if d["spec"]["podSelector"] == {}]
    assert len(deny) == 1
    assert set(deny[0]["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert "ingress" not in deny[0]["spec"]
    assert "egress" not in deny[0]["spec"]

    by_name = {name: ([], []) for name in EXPECTED}
    for d in nps:
        if d is deny[0]:
            continue
        match = [n for n in EXPECTED if selects(d, n)]
        assert len(match) == 1, f"{d['metadata']['name']} selects no single proxy"
        by_name[match[0]][0].append(d)
    for d in fqdns:
        match = [n for n in EXPECTED if selects(d, n)]
        assert len(match) == 1, f"{d['metadata']['name']} selects no single proxy"
        assert d["apiVersion"] == "networking.gke.io/v1alpha1"
        by_name[match[0]][1].append(d)

    for name, (port, upstreams) in EXPECTED.items():
        proxy_nps, proxy_fqdns = by_name[name]
        assert len(proxy_nps) == 1, name
        assert len(proxy_fqdns) <= 1, name
        (pol,) = proxy_nps
        assert set(pol["spec"]["policyTypes"]) == {"Ingress", "Egress"}
        (rule,) = pol["spec"]["ingress"]
        assert rule["from"] == RUNNER_FROM
        assert [p["port"] for p in rule["ports"]] == [port]

        found = set()
        for rule in pol["spec"]["egress"]:
            if rule["to"] == DNS_TO:
                assert [(p["protocol"], p["port"]) for p in rule["ports"]] == DNS_PORTS
                continue
            for t in rule["to"]:
                assert set(t) == {"ipBlock"}
                assert set(t["ipBlock"]) == {"cidr"}
                found |= {
                    (f"ipBlock:{t['ipBlock']['cidr']}", p["port"])
                    for p in rule["ports"]
                }
        for d in proxy_fqdns:
            for rule in d["spec"]["egress"]:
                for m in rule["matches"]:
                    assert set(m) == {"name"}, "no wildcard patterns"
                    found |= {(m["name"], p["port"]) for p in rule["ports"]}
        assert found == upstreams, name


def test_services_expose_only_the_proxy_port(all_docs):
    check_services(all_docs)


def test_network_policies_pin_every_proxy(all_docs):
    check_network_policies(all_docs)


def test_namespace_exists(all_docs):
    (ns,) = of_kind(all_docs, "Namespace")
    assert ns["metadata"]["name"] == NS


def _extra_np(name, spec):
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": "extra", "namespace": NS},
        "spec": {
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": name}}
            if name
            else {"matchLabels": {"app.kubernetes.io/part-of": NS}},
            **spec,
        },
    }


def _mutate_extra_ingress(docs):
    docs.append(
        _extra_np(
            "overgrad-proxy", {"policyTypes": ["Ingress"], "ingress": [{"from": [{}]}]}
        )
    )


def _mutate_fqdn_open_egress(docs):
    docs.append(
        {
            "apiVersion": "networking.gke.io/v1alpha1",
            "kind": "FQDNNetworkPolicy",
            "metadata": {"name": "wide", "namespace": NS},
            "spec": {
                "podSelector": {"matchLabels": {"app.kubernetes.io/part-of": NS}},
                "egress": [
                    {"matches": [{"name": "example.com"}], "ports": [{"port": 443}]}
                ],
            },
        }
    )


def _mutate_ipblock_all_pods(docs):
    docs.append(
        {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {"name": "wide", "namespace": NS},
            "spec": {
                "podSelector": {},
                "policyTypes": ["Egress"],
                "egress": [{"to": [{"ipBlock": {"cidr": "0.0.0.0/0"}}]}],
            },
        }
    )


def _mutate_policy_moved(docs):
    next(
        d
        for d in of_kind(docs, "NetworkPolicy")
        if d["metadata"]["name"] == "ps-tunnel"
    )["metadata"]["namespace"] = "default"


def _mutate_default_deny_moved(docs):
    next(
        d
        for d in of_kind(docs, "NetworkPolicy")
        if d["metadata"]["name"] == "default-deny"
    )["metadata"]["namespace"] = "default"


def _mutate_second_proxy_policy(docs):
    docs.append(_extra_np("ldap-proxy", {"policyTypes": ["Egress"], "egress": []}))


def _mutate_service_moved(docs):
    next(d for d in of_kind(docs, "Service") if d["metadata"]["name"] == "ps-tunnel")[
        "metadata"
    ]["namespace"] = "default"


@pytest.mark.parametrize(
    "mutate",
    [
        _mutate_extra_ingress,
        _mutate_fqdn_open_egress,
        _mutate_ipblock_all_pods,
        _mutate_policy_moved,
        _mutate_default_deny_moved,
        _mutate_second_proxy_policy,
    ],
)
def test_loosened_network_policies_are_rejected(all_docs, mutate):
    docs = copy.deepcopy(all_docs)
    mutate(docs)
    with pytest.raises(AssertionError):
        check_network_policies(docs)


def test_a_service_moved_out_of_the_namespace_is_rejected(all_docs):
    docs = copy.deepcopy(all_docs)
    _mutate_service_moved(docs)
    with pytest.raises(AssertionError):
        check_services(docs)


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


def test_pgbouncer_exposes_only_the_one_database(all_docs):
    (cm,) = [
        d
        for d in of_kind(all_docs, "ConfigMap")
        if d["metadata"]["name"] == "illuminate-pg"
    ]
    section = re.search(
        r"\[databases\]\n(.*?)(?:\n\s*\[|\Z)", cm["data"]["pgbouncer.ini"], re.S
    )
    assert section
    entries = [ln.strip() for ln in section.group(1).splitlines() if ln.strip()]
    assert len(entries) == 1
    assert not entries[0].startswith("*")
    assert re.match(
        r"REPLACE_ME_ILLUMINATE_DBNAME\s*=.*\bdbname=REPLACE_ME_ILLUMINATE_DBNAME\b",
        entries[0],
    )


def test_sshpiper_script_pins_the_upstream_and_checks_its_host_key(all_docs):
    (cm,) = [
        d
        for d in of_kind(all_docs, "ConfigMap")
        if d["metadata"]["name"] == "renlearn-sftp"
    ]
    lua = cm["data"]["route.lua"]
    assert "REPLACE_ME_RENLEARN_HOST:22" in lua
    # the upstream key comes from prod's known_hosts copy; an empty value would
    # skip upstream host-key verification, so the script refuses one
    assert 'known_hosts_data = whole_file("/etc/known-hosts/known_hosts.txt")' in lua
    assert 'assert(data ~= ""' in lua


# pilot item -> the prod item it copies (title and field names)
PROD_TITLES = {
    "op-claude-overgrad": "Overgrad API - Newark",
    "op-claude-deanslist": "DeansList API - Newark",
    "op-claude-renlearn-sftp": "RenLearning SFTP Exports - Miami",
    "op-claude-illuminate-pg": "Illuminate ODBC",
    "op-claude-ldap": "Active Directory Service Account",
    "op-claude-ps-tunnel": "PowerSchool SSH - Newark",
    "op-claude-ssh-known-hosts": "SSH Known Hosts",
}


def test_items_copy_prod_titles(all_docs):
    items = {
        d["metadata"]["name"]: d["spec"]["itemPath"]
        for d in of_kind(all_docs, "OnePasswordItem")
    }
    assert items == {
        name: f"vaults/REPLACE_ME_VAULT/items/{title}"
        for name, title in PROD_TITLES.items()
    }


def _volume_keys(spec, secret):
    return {
        i["key"]
        for v in spec.get("volumes", [])
        if v.get("secret", {}).get("secretName") == secret
        for i in v["secret"].get("items", [])
    }


def _env_keys(spec, secret):
    return {
        e["valueFrom"]["secretKeyRef"]["key"]
        for c in spec["containers"]
        for e in c.get("env", [])
        if e.get("valueFrom", {}).get("secretKeyRef", {}).get("name") == secret
    }


def test_proxies_read_prod_field_names(deployments):
    # prod's keys: dagster-cloud.yaml secretKeyRefs, plus the pilot-only extras
    # host_key and bind_dn (.k8s/claude-runner/CLAUDE.md, 1Password items).
    # Overgrad and DeansList mount their whole Secret, as prod does.
    by_secret = {}
    for d in deployments.values():
        for secret in PROD_TITLES:
            keys = _volume_keys(pod_spec(d), secret) | _env_keys(pod_spec(d), secret)
            if keys:
                by_secret.setdefault(secret, set()).update(keys)
    assert by_secret == {
        "op-claude-renlearn-sftp": {"username", "password", "host_key"},
        "op-claude-illuminate-pg": {"username", "password"},
        "op-claude-ldap": {"bind_dn", "password"},
        "op-claude-ps-tunnel": {"username", "password"},
        "op-claude-ssh-known-hosts": {"known_hosts.txt"},
    }


def test_overgrad_reads_prods_credential_field(deployments):
    (c,) = pod_spec(deployments["overgrad-proxy"])["containers"]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env["PROXY_SECRET_PATH"] == "/etc/proxy-secret/credential"


def test_ldap_checks_the_public_certificate_by_name(deployments):
    spec = pod_spec(deployments["ldap-proxy"])
    (c,) = spec["containers"]
    env = {e["name"]: e.get("value") for e in c["env"]}
    # the name prod checks (kipptaf/resources.py server_name), pinned to the IP
    assert env["LDAP_HOST"] == "ldap1.kippnj.org"
    assert spec["hostAliases"] == [
        {"ip": "REPLACE_ME_LDAP_HOST_IP", "hostnames": ["ldap1.kippnj.org"]}
    ]
    assert "LDAP_CA_FILE" not in env
    assert not [m for m in c["volumeMounts"] if "ca" in m["name"]]


def test_ldap_image_has_the_public_ca_bundle():
    dockerfile = (MANIFEST_DIR.parent / "ldap-proxy/Dockerfile").read_text()
    assert "ca-certificates" in dockerfile
    entry = (MANIFEST_DIR.parent / "ldap-proxy/entrypoint.sh").read_text()
    assert "/etc/ssl/certs/ca-certificates.crt" in entry
    assert "LDAP_HOST_IP" not in entry


def test_pgbouncer_builds_its_userlist_from_prod_fields(deployments):
    spec = pod_spec(deployments["illuminate-pg"])
    (c,) = spec["containers"]
    script = " ".join(c["command"])
    # the password is read from a file, never passed in argv or the environment
    assert "/etc/illuminate-login/username" in script
    assert "/etc/illuminate-login/password" in script
    assert "exec /usr/bin/pgbouncer" in script
    # a failed read inside printf's arguments would not trip set -e
    assert "u=$(q /etc/illuminate-login/username)" in script
    assert "p=$(q /etc/illuminate-login/password)" in script
    assert not [e for e in c.get("env", []) if "valueFrom" in e]


def test_ps_tunnel_trusts_prods_known_hosts(deployments):
    spec = pod_spec(deployments["ps-tunnel"])
    (vol,) = [v for v in spec["volumes"] if v["name"] == "known-hosts"]
    assert vol["secret"]["secretName"] == "op-claude-ssh-known-hosts"
    assert vol["secret"]["items"] == [{"key": "known_hosts.txt", "path": "known_hosts"}]


def test_sshpiper_uses_a_fixed_read_only_host_key(deployments):
    spec = pod_spec(deployments["renlearn-sftp"])
    (c,) = spec["containers"]
    assert "--server-key=/etc/sshpiper-host-key/host_key" in c["args"]
    assert not [a for a in c["args"] if a.startswith("--server-key-dir")]
    (mount,) = [
        m for m in c["volumeMounts"] if m["mountPath"] == "/etc/sshpiper-host-key"
    ]
    assert mount["readOnly"] is True
    (vol,) = [v for v in spec["volumes"] if v["name"] == mount["name"]]
    assert vol["secret"]["secretName"] == "op-claude-renlearn-sftp"
    assert vol["secret"]["items"] == [{"key": "host_key", "path": "host_key"}]
    # Secret files are root-owned with group fsGroup; uid 1000 reads via the group bit
    assert vol["secret"]["defaultMode"] == 0o440


def test_sshpiper_cannot_tunnel_through_the_vendor_server(deployments):
    (c,) = pod_spec(deployments["renlearn-sftp"])["containers"]
    args = c["args"]
    plugin_at = args.index("/sshpiperd/plugins/lua")
    # daemon flags go before the plugin path
    for flag in (
        "--disable-local-forwarding",
        "--disable-remote-forwarding",
        "--allowed-channel-types=session",
    ):
        assert args.index(flag) < plugin_at


def test_slapd_loads_every_schema_msuser_needs():
    # msuser.schema uses homeDirectory and nisMapName from nis.schema, and
    # nis.schema needs core and cosine; slapd stops on the first unknown type.
    tpl = (MANIFEST_DIR.parent / "ldap-proxy/slapd.conf.tpl").read_text()
    includes = re.findall(r"^include /etc/ldap/schema/(\S+)\.schema$", tpl, re.M)
    assert includes == ["core", "cosine", "inetorgperson", "nis", "msuser"]
