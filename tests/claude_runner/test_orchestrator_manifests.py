"""Offline invariants for the orchestrator, its RBAC, and the runner admission policy.

The tests cannot run CEL in Kubernetes; they pin the policy's structure, and
`test_policy_expressions_evaluate` runs the expressions with cel-python when it
is installed (`uv run --with cel-python pytest ...`).
"""

import copy
import re
from pathlib import Path

import pytest
from test_proxy_manifests import DNS_PORTS, DNS_TO, load_docs, of_kind, selects

ROOT = Path(__file__).parents[2] / ".k8s/claude-runner"
ORCH_DIR = ROOT / "orchestrator"
TEMPLATE_DIR = ROOT / "runner"
NS = "claude-orchestrator"
RUNNER_NS = "claude-runner"
CONTROL_PLANE = "REPLACE_ME_CONTROL_PLANE_IP/32"
EXPECTED_RULES = [
    {"apiGroups": ["batch"], "resources": ["jobs"], "verbs": ["create", "get"]},
    {"apiGroups": [""], "resources": ["secrets"], "verbs": ["create"]},
]
EXPECTED_ARGS = [
    "self-hosted-runner",
    "orchestrator",
    "--environment-secret-file",
    "/etc/claude/environment-secret",
    "--hooks-dir",
    "/etc/claude/hooks",
    "--min-idle",
    "0",
    "--expected-spawn-seconds",
    "600",
]
ALLOWED_PLACEHOLDERS = {
    "REPLACE_ME_ORCHESTRATOR_IMAGE",
    "REPLACE_ME_RUNNER_IMAGE",
    "REPLACE_ME_ACCOUNT_ID",
    "REPLACE_ME_CONTROL_PLANE_IP",
    "REPLACE_ME_VAULT",
}
# one validation per check, found by a substring of its expression
POLICY_CHECKS = {
    "image": "c.image ==",
    "serviceAccountName": "serviceAccountName ==",
    "runtimeClassName": "runtimeClassName ==",
    "automount": "automountServiceAccountToken == false",
    "arch": "kubernetes.io/arch",
    "host namespaces": "hostNetwork",
    "escalation": "allowPrivilegeEscalation == false",
    "privileged": "privileged",
    "capabilities": "capabilities",
    "runAsNonRoot": "runAsNonRoot",
    "volumes": "has(v.secret)",
    "ephemeral": "ephemeralContainers",
    "seccomp": "seccompProfile",
}
SECCOMP_MESSAGE = "the pod and every container must use seccomp RuntimeDefault"


@pytest.fixture(scope="module")
def all_docs():
    return load_docs(ORCH_DIR)


def every_doc():
    return [d for sub in sorted(ROOT.iterdir()) if sub.is_dir() for d in load_docs(sub)]


def template_pod():
    (j,) = of_kind(load_docs(TEMPLATE_DIR), "Job")
    return j


def deployment(docs):
    (d,) = of_kind(docs, "Deployment")
    return d


def pod(docs):
    return deployment(docs)["spec"]["template"]["spec"]


def container(docs):
    (c,) = pod(docs)["containers"]
    return c


def policy(docs):
    (p,) = of_kind(docs, "ValidatingAdmissionPolicy")
    return p


def binding(docs):
    (b,) = of_kind(docs, "ValidatingAdmissionPolicyBinding")
    return b


# RBAC


def check_rbac(docs):
    assert not of_kind(docs, "ClusterRole")
    assert not of_kind(docs, "ClusterRoleBinding")
    roles, rbs = of_kind(docs, "Role"), of_kind(docs, "RoleBinding")
    assert len(roles) == 1 and len(rbs) == 1
    (role,), (rb,) = roles, rbs
    assert role["metadata"]["namespace"] == RUNNER_NS
    assert role["rules"] == EXPECTED_RULES
    assert rb["metadata"]["namespace"] == RUNNER_NS
    assert rb["roleRef"] == {
        "apiGroup": "rbac.authorization.k8s.io",
        "kind": "Role",
        "name": role["metadata"]["name"],
    }
    assert rb["subjects"] == [{"kind": "ServiceAccount", "name": NS, "namespace": NS}]


def test_role_is_exactly_create_jobs_secrets_get_jobs(all_docs):
    (role,) = of_kind(all_docs, "Role")
    assert role["metadata"]["namespace"] == RUNNER_NS
    assert role["rules"] == EXPECTED_RULES


def test_binding_names_only_the_orchestrator_sa(all_docs):
    check_rbac(all_docs)


def test_no_cluster_scoped_rbac_anywhere():
    # the one Role and RoleBinding are the only RBAC under .k8s/claude-runner/
    check_rbac(every_doc())


# the Deployment


def test_orchestrator_args(all_docs):
    c = container(all_docs)
    assert c["args"] == EXPECTED_ARGS
    assert "command" not in c, "the image entrypoint is claude"
    assert c["image"] == "REPLACE_ME_ORCHESTRATOR_IMAGE"


def test_environment_key_mounts_as_one_file(all_docs):
    (vol,) = pod(all_docs)["volumes"]
    assert vol["secret"]["secretName"] == "claude-runner-environment-secret"
    (mount,) = container(all_docs)["volumeMounts"]
    assert mount["name"] == vol["name"]
    assert mount["readOnly"] is True
    # the hook and the template live under /etc/claude in the image
    assert mount["mountPath"] == "/etc/claude/environment-secret"
    assert mount["subPath"] == "environment-secret"
    (item,) = of_kind(all_docs, "OnePasswordItem")
    assert item["metadata"]["name"] == "claude-runner-environment-secret"
    assert item["metadata"]["namespace"] == NS
    assert item["spec"]["itemPath"].startswith("vaults/REPLACE_ME_VAULT/items/")


def test_environment_key_stays_in_the_orchestrator_namespace():
    for d in every_doc():
        if "claude-runner-environment-secret" in str(d):
            assert d["metadata"]["namespace"] == NS, d["metadata"]["name"]


def test_hook_settings(all_docs):
    hook_vars = {e["name"]: e["value"] for e in container(all_docs)["env"]}
    assert hook_vars["ALLOWED_ACCOUNT_ID"] == "REPLACE_ME_ACCOUNT_ID"
    assert hook_vars["RUNNER_NAMESPACE"] == RUNNER_NS


def test_health_probes(all_docs):
    c = container(all_docs)
    assert c["ports"] == [{"name": "health", "containerPort": 8080}]
    for probe in ("livenessProbe", "readinessProbe"):
        assert c[probe]["httpGet"] == {"path": "/healthz", "port": "health"}


def test_orchestrator_pod_lockdown(all_docs):
    d = deployment(all_docs)
    assert d["metadata"]["namespace"] == NS
    assert d["spec"]["replicas"] == 1
    p = pod(all_docs)
    assert p["serviceAccountName"] == NS
    assert p["automountServiceAccountToken"] is True, "the hook calls the API"
    assert p["nodeSelector"] == {"kubernetes.io/arch": "amd64"}
    assert p["securityContext"]["runAsNonRoot"] is True
    assert p["securityContext"]["runAsUser"] == 1000
    assert p["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
    for key in ("hostNetwork", "hostPID", "hostIPC"):
        assert p.get(key) is not True
    sc = container(all_docs)["securityContext"]
    assert sc["allowPrivilegeEscalation"] is False
    assert sc["capabilities"] == {"drop": ["ALL"]}
    assert sc.get("privileged") is not True
    (sa,) = of_kind(all_docs, "ServiceAccount")
    assert sa["metadata"] == {"name": NS, "namespace": NS}, "no Workload Identity"
    labels = d["spec"]["template"]["metadata"]["labels"]
    assert labels["app.kubernetes.io/name"] == NS


# network


def check_fqdn(docs):
    (pol,) = of_kind(docs, "FQDNNetworkPolicy")
    assert pol["metadata"]["namespace"] == NS
    assert selects(pol, NS)
    assert pol["spec"]["egress"] == [
        {
            "matches": [{"name": "api.anthropic.com"}],
            "ports": [{"protocol": "TCP", "port": 443}],
        }
    ]
    assert "ingress" not in pol["spec"]


def check_ip_egress(docs):
    nps = of_kind(docs, "NetworkPolicy")
    for d in nps:
        assert d["metadata"]["namespace"] == NS
    denies = [d for d in nps if d["spec"]["podSelector"] == {}]
    assert len(denies) == 1
    assert set(denies[0]["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert set(denies[0]["spec"]) == {"podSelector", "policyTypes"}
    pols = [d for d in nps if d["spec"]["podSelector"] != {}]
    assert len(pols) == 1
    (pol,) = pols
    assert selects(pol, NS)
    assert set(pol["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert not pol["spec"].get("ingress")
    dns, api = False, False
    for rule in pol["spec"]["egress"]:
        if rule["to"] == DNS_TO:
            assert [(p["protocol"], p["port"]) for p in rule["ports"]] == DNS_PORTS
            dns = True
        else:
            assert rule == {
                "to": [{"ipBlock": {"cidr": CONTROL_PLANE}}],
                "ports": [{"protocol": "TCP", "port": 443}],
            }
            api = True
    assert dns and api
    (ns,) = of_kind(docs, "Namespace")
    assert ns["metadata"]["name"] == NS


def check_network(docs):
    check_fqdn(docs)
    check_ip_egress(docs)


def test_orchestrator_egress(all_docs):
    check_network(all_docs)


def test_no_ingress_to_orchestrator(all_docs):
    for d in of_kind(all_docs, "NetworkPolicy") + of_kind(
        all_docs, "FQDNNetworkPolicy"
    ):
        assert not d["spec"].get("ingress")
    assert not of_kind(all_docs, "Service")


def _extra_verb(docs):
    of_kind(docs, "Role")[0]["rules"][0]["verbs"].append("delete")


def _extra_resource(docs):
    of_kind(docs, "Role")[0]["rules"][1]["resources"].append("pods")


def _cluster_role(docs):
    docs.append({"kind": "ClusterRole", "metadata": {"name": "x"}, "rules": []})


def _second_role(docs):
    docs.append(copy.deepcopy(of_kind(docs, "Role")[0]))


def _extra_subject(docs):
    of_kind(docs, "RoleBinding")[0]["subjects"].append(
        {"kind": "ServiceAccount", "name": "default", "namespace": RUNNER_NS}
    )


def _extra_fqdn(docs):
    of_kind(docs, "FQDNNetworkPolicy")[0]["spec"]["egress"][0]["matches"].append(
        {"name": "github.com"}
    )


def _open_cidr(docs):
    (pol,) = [
        d for d in of_kind(docs, "NetworkPolicy") if d["spec"]["podSelector"] != {}
    ]
    pol["spec"]["egress"].append({"to": [{"ipBlock": {"cidr": "0.0.0.0/0"}}]})


def _ingress(docs):
    (pol,) = [
        d for d in of_kind(docs, "NetworkPolicy") if d["spec"]["podSelector"] != {}
    ]
    pol["spec"]["ingress"] = [{}]


def _drop_default_deny(docs):
    docs[:] = [
        d
        for d in docs
        if not (d["kind"] == "NetworkPolicy" and d["spec"]["podSelector"] == {})
    ]


@pytest.mark.parametrize(
    "mutate",
    [
        _extra_verb,
        _extra_resource,
        _cluster_role,
        _second_role,
        _extra_subject,
        _extra_fqdn,
        _open_cidr,
        _ingress,
        _drop_default_deny,
    ],
)
def test_loosened_orchestrator_rejected(all_docs, mutate):
    docs = copy.deepcopy(all_docs)
    mutate(docs)
    with pytest.raises(AssertionError):
        check_rbac(docs)
        check_network(docs)


# admission policy


def check_policy(docs):
    p = policy(docs)
    assert p["apiVersion"] == "admissionregistration.k8s.io/v1"
    assert p["spec"]["failurePolicy"] == "Fail"
    assert p["spec"]["matchConstraints"] == {
        "resourceRules": [
            {
                "apiGroups": ["batch"],
                "apiVersions": ["v1"],
                "resources": ["jobs"],
                "operations": ["CREATE", "UPDATE"],
            }
        ]
    }
    b = binding(docs)
    assert b["apiVersion"] == "admissionregistration.k8s.io/v1"
    assert b["spec"]["policyName"] == p["metadata"]["name"]
    assert b["spec"]["validationActions"] == ["Deny"]
    assert b["spec"]["matchResources"] == {
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": RUNNER_NS}}
    }
    vals = p["spec"]["validations"]
    assert all(v.get("message") for v in vals)
    for check, needle in POLICY_CHECKS.items():
        hits = [v for v in vals if needle in v["expression"]]
        assert len(hits) == 1, check
    assert len(vals) == len(POLICY_CHECKS)


def test_admission_policy_denies_and_binds_runner_ns(all_docs):
    check_policy(all_docs)


def test_admission_policy_checks_every_field(all_docs):
    text = str(policy(all_docs)["spec"])
    for field in ("hostNetwork", "hostPID", "hostIPC", "initContainers"):
        assert field in text, field


def test_admission_policy_agrees_with_template(all_docs):
    text = str(policy(all_docs)["spec"])
    p = template_pod()["spec"]["template"]["spec"]
    (c,) = p["containers"]
    assert f"'{c['image']}'" in text
    assert f"'{p['serviceAccountName']}'" in text
    assert f"'{p['runtimeClassName']}'" in text
    assert p["nodeSelector"] == {"kubernetes.io/arch": "amd64"}


def _drop_validation(docs):
    policy(docs)["spec"]["validations"].pop(0)


def _audit(docs):
    binding(docs)["spec"]["validationActions"] = ["Audit"]


def _warn(docs):
    binding(docs)["spec"]["validationActions"] = ["Warn"]


def _wide_binding(docs):
    binding(docs)["spec"]["matchResources"] = {}


def _ignore(docs):
    policy(docs)["spec"]["failurePolicy"] = "Ignore"


def _create_only(docs):
    policy(docs)["spec"]["matchConstraints"]["resourceRules"][0]["operations"] = [
        "CREATE"
    ]


@pytest.mark.parametrize(
    "mutate",
    [_drop_validation, _audit, _warn, _wide_binding, _ignore, _create_only],
)
def test_loosened_policy_rejected(all_docs, mutate):
    docs = copy.deepcopy(all_docs)
    mutate(docs)
    with pytest.raises(AssertionError):
        check_policy(docs)


def test_placeholders_are_known():
    text = "\n".join(p.read_text() for p in ORCH_DIR.glob("*.yaml"))
    assert set(re.findall(r"REPLACE_ME_[A-Z_]+", text)) <= ALLOWED_PLACEHOLDERS
    assert "REPLACE_ME" not in re.sub(r"REPLACE_ME_[A-Z_]+", "", text)


# CEL, when cel-python is installed


def _evaluate(docs, job):
    celpy = pytest.importorskip("celpy")
    env = celpy.Environment()
    p = policy(docs)["spec"]
    variables = celpy.celtypes.MapType()
    activation = {"object": celpy.json_to_cel(job), "variables": variables}

    def run(expression):
        return env.program(env.compile(expression)).evaluate(activation)

    for v in p["variables"]:
        variables[celpy.celtypes.StringType(v["name"])] = run(v["expression"])
    failed = []
    for v in p["validations"]:
        result = run(v["expression"])
        assert isinstance(result, celpy.celtypes.BoolType), (v["message"], result)
        if not result:
            failed.append(v["message"])
    return failed


def _tpl(**pod_changes):
    j = copy.deepcopy(template_pod())
    j["spec"]["template"]["spec"].update(pod_changes)
    return j


def _with_container(**changes):
    j = _tpl()
    j["spec"]["template"]["spec"]["containers"][0].update(changes)
    return j


def _with_init():
    j = _tpl()
    p = j["spec"]["template"]["spec"]
    p["initContainers"] = [{"name": "x", "image": "busybox"}]
    return j


def _without(*keys):
    j = _tpl()
    for k in keys:
        del j["spec"]["template"]["spec"][k]
    return j


def test_policy_expressions_evaluate(all_docs):
    assert _evaluate(all_docs, template_pod()) == []
    bad = [
        _with_container(image="evil:latest"),
        _tpl(serviceAccountName="default"),
        _tpl(runtimeClassName="runc"),
        _without("runtimeClassName"),
        _tpl(automountServiceAccountToken=True),
        _without("automountServiceAccountToken"),
        _tpl(nodeSelector={"kubernetes.io/arch": "arm64"}),
        _without("nodeSelector"),
        _tpl(hostNetwork=True),
        _tpl(hostPID=True),
        _tpl(hostIPC=True),
        _with_container(securityContext={"capabilities": {"drop": ["ALL"]}}),
        _with_container(
            securityContext={
                "allowPrivilegeEscalation": False,
                "privileged": True,
                "capabilities": {"drop": ["ALL"]},
            }
        ),
        _with_container(
            securityContext={
                "allowPrivilegeEscalation": False,
                "capabilities": {"drop": ["ALL"], "add": ["NET_ADMIN"]},
            }
        ),
        _with_container(
            securityContext={
                "allowPrivilegeEscalation": False,
                "runAsNonRoot": False,
                "capabilities": {"drop": ["ALL"]},
            }
        ),
        _without("securityContext"),
        _tpl(volumes=[{"name": "h", "hostPath": {"path": "/"}}]),
        _with_init(),
        _tpl(ephemeralContainers=[{"name": "x", "image": "REPLACE_ME_RUNNER_IMAGE"}]),
    ]
    for job in bad:
        assert _evaluate(all_docs, job), job["spec"]["template"]["spec"]
    pod_sc = {"runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000}
    unconfined = {"type": "Unconfined"}
    seccomp_bad = [
        _tpl(securityContext={**pod_sc, "seccompProfile": unconfined}),
        _tpl(securityContext=pod_sc),
        _with_container(
            securityContext={
                "allowPrivilegeEscalation": False,
                "capabilities": {"drop": ["ALL"]},
                "seccompProfile": unconfined,
            }
        ),
    ]
    for job in seccomp_bad:
        assert _evaluate(all_docs, job) == [SECCOMP_MESSAGE]
    # absent optional fields that the template leaves out are allowed
    assert _evaluate(all_docs, _tpl(hostNetwork=False)) == []
