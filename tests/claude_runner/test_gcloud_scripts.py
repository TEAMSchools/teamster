"""Offline invariants for the pilot's GCP setup scripts (script text; nothing runs)."""

import re
from pathlib import Path

import yaml

GCLOUD_DIR = Path(__file__).parents[2] / ".gcloud/claude-runner"
SCRIPTS = sorted(GCLOUD_DIR.glob("0*.sh"))
HOST = "teamster-332318"


def _text(name: str) -> str:
    return (GCLOUD_DIR / name).read_text()


def _commands(name: str) -> list[str]:
    """Script text with continuations (backslash, trailing ||) joined, comments dropped."""
    joined = re.sub(r"\\\n\s*", " ", _text(name))
    joined = re.sub(r"\|\|\n\s*", "|| ", joined)
    return [ln for ln in joined.splitlines() if not ln.lstrip().startswith("#")]


def test_every_script_is_strict_and_set_once():
    assert len(SCRIPTS) == 5
    for path in SCRIPTS:
        text = path.read_text()
        assert "set -euo pipefail" in text, path.name
        assert text.count("REPLACE_ME_PILOT_PROJECT") == 1, path.name
        assert re.search(r"^pilot_project=REPLACE_ME_PILOT_PROJECT$", text, re.M)


def test_pilot_project_enables_the_admin_sdk():
    # directory-proxy's Workspace calls bill to the pilot project, which
    # rejects them with 403 until the Admin SDK API is on there.
    enable = next(c for c in _commands("01-project.sh") if "services enable" in c)
    assert enable.split().count("admin.googleapis.com") == 1


def test_cluster_nodes_are_private():
    create = [c for c in _commands("03-cluster.sh") if "create-auto" in c]
    assert len(create) == 1
    assert "--enable-private-nodes" in create[0]


def test_empty_control_plane_ip_fails_loudly():
    text = "\n".join(_commands("03-cluster.sh"))
    assert re.search(r"endpoint=\"\$\(gcloud container clusters describe ", text)
    guard = text.index("[[ -n ${endpoint} ]] || {")
    assert guard < text.index('echo "${endpoint}"')


def test_fqdn_policy_is_enabled_after_create():
    text = "\n".join(_commands("03-cluster.sh"))
    assert text.index("create-auto") < text.index("--enable-fqdn-network-policy")
    assert re.search(r"clusters update .*--enable-fqdn-network-policy", text)


def test_control_plane_has_no_external_endpoint():
    text = "\n".join(_commands("03-cluster.sh"))
    dns = re.search(r"clusters update [^\n]*--enable-dns-access", text)
    creds = re.search(r"get-credentials [^\n]*--dns-endpoint", text)
    close = re.search(r"clusters update [^\n]*--enable-private-endpoint[^\n]*", text)
    assert dns and creds and close
    # GKE rejects a private-only endpoint unless authorized networks are on.
    assert "--enable-master-authorized-networks" in close.group(0)
    assert not re.search(r"--master-authorized-networks[=\s]", text)
    # kubectl moves to the DNS endpoint before the external IP closes.
    assert text.index("create-auto") < dns.start() < creds.start() < close.start()


def test_cluster_uses_the_shared_vpc_subnet():
    create = next(c for c in _commands("03-cluster.sh") if "create-auto" in c)
    assert "projects/${host_project}/global/networks/" in create
    assert "--subnetwork=" in create
    assert "subnet=claude-runner-pilot" in _text("03-cluster.sh")
    assert f"host_project={HOST}" in _text("03-cluster.sh")


def test_gsa_roles_match_the_spec():
    text = _text("04-identity.sh")
    project_bindings = [
        c for c in _commands("04-identity.sh") if "projects add-iam-policy-binding" in c
    ]
    roles = sorted(r for c in project_bindings for r in re.findall(r"--role=(\S+)", c))
    # readSessionUser: dbt's driver reads results through the Storage Read API
    assert roles == ["roles/bigquery.jobUser", "roles/bigquery.readSessionUser"]
    assert all("${host_project}" in c for c in project_bindings)
    assert f"host_project={HOST}" in text
    assert "storage." not in text
    assert "bigquery.dataEditor" in text and "bigquery.dataViewer" in text


def test_dev_datasets_include_test_failure_schemas():
    # store_failures writes each test to <schema>_dbt_test__audit, a dataset
    # the runner cannot create, so the script must pre-create it.
    text = _text("04-identity.sh")
    assert re.search(r'IN\([^)]*"test"', text)


def test_prod_viewer_grants_are_an_allowlist():
    # A denylist let CI schemas, personal datasets, and logs through.
    loop = _text("04-identity.sh").split("bq ls", 1)[1]
    assert "[[ ${dataset} == kipp* || ${dataset} == dagster_* ]] || continue" in loop
    assert "zz_*" not in loop
    # The project holds well over 1,000 datasets; a lower cap drops prod ones.
    assert "--max_results=10000" in loop


def test_identity_skips_powerschool():
    # powerschool disables its contact models unless a district enables them,
    # so a standalone parse fails; the districts' parses cover its schemas.
    listed = re.search(r'^dbt_projects="([^"]*)"', _text("04-identity.sh"), re.M)
    assert listed and "powerschool" not in listed.group(1).split()


def test_dataset_grants_use_dcl_not_bq_iam():
    for name in ("04-identity.sh", "05-images.sh"):
        assert "bq add-iam-policy-binding" not in _text(name)
    text = _text("04-identity.sh")
    assert "ON SCHEMA" in text and "GRANT" in text
    assert "--nouse_legacy_sql" in text and "--location=" in text
    assert "bq show" in text  # prod datasets use their own location


def test_dev_datasets_come_from_the_dbt_manifest():
    text = _text("04-identity.sh")
    assert "GITHUB_USER=claude_runner" in text
    assert "dbt parse" in text and "manifest.json" in text
    assert "zz_claude_runner_" in text and ".schema" in text
    # a failed parse must stop the script, not leave a stale or missing manifest
    parse = next(c for c in _commands("04-identity.sh") if "dbt parse" in c)
    assert ">&2 || exit 1" in parse
    # external sources resolve to dev datasets too
    assert ".sources[]" in text


def test_images_script_refuses_an_empty_digest():
    text = _text("05-images.sh")
    assert "[[ -n ${digest} ]]" in text
    assert text.index("[[ -n ${digest} ]]") < text.index('echo "${registry}/${name}@')


def test_creates_are_guarded_so_reruns_work():
    for name in ("04-identity.sh", "05-images.sh"):
        creates = [
            c
            for c in _commands(name)
            if re.search(r"gcloud .* create ", c) and "builds" not in c
        ]
        assert creates, name
        for cmd in creates:
            assert "describe" in cmd and "||" in cmd, (name, cmd)


def test_claude_code_version_is_not_passed():
    for name in ("05-images.sh", "cloudbuild.yaml"):
        assert "CLAUDE_CODE_VERSION" not in _text(name), name


def test_workload_identity_binds_only_the_runner_ksa():
    text = _text("04-identity.sh")
    assert "[claude-runner/claude-runner]" in text
    assert "claude-orchestrator" not in text
    assert text.count("roles/iam.workloadIdentityUser") == 1


def test_builds_all_five_images():
    text = _text("05-images.sh")
    for image in ("runner", "orchestrator", "http-proxy", "ldap-proxy", "ps-tunnel"):
        assert f".k8s/claude-runner/{image}" in text, image
    assert "artifacts docker images describe" in text  # prints digests


def test_builds_use_the_dedicated_account():
    text = _text("05-images.sh")
    submits = [c for c in _commands("05-images.sh") if "builds submit" in c]
    assert submits
    for cmd in submits:
        assert "--service-account=" in cmd and "${build_sa}" in cmd
        assert "${src_dir}" in cmd  # clean copy, never the working tree
        assert not re.search(r"\s\.(\s|$)", cmd)
    assert "build_sa_name=claude-runner-build" in text
    assert "git archive" in text
    assert not re.search(r"roles/(editor|owner)\b", text)
    cb = yaml.safe_load(_text("cloudbuild.yaml"))
    assert cb["options"]["logging"] == "CLOUD_LOGGING_ONLY"
    assert any("DOCKER_BUILDKIT=1" in s.get("env", []) for s in cb["steps"])


def test_vpc_sc_rule_is_bigquery_only():
    rules = yaml.safe_load((GCLOUD_DIR.parent / "vpc-sc/ingress.yaml").read_text())
    [rule] = [r for r in rules if r["title"] == "claude-runner-bigquery"]
    gsa = "serviceAccount:claude-runner@teamster-claude-runner.iam.gserviceaccount.com"
    assert rule["ingressFrom"]["identities"] == [gsa]
    ops = rule["ingressTo"]["operations"]
    assert [o["serviceName"] for o in ops] == ["bigquery.googleapis.com"]


def test_vpc_sc_lets_pilot_nodes_pull_only_their_own_images():
    # Pilot nodes sit on the Shared VPC inside the perimeter, so pulls from the
    # pilot's registry are egress; without this rule, enforcing blocks them.
    rules = yaml.safe_load((GCLOUD_DIR.parent / "vpc-sc/egress.yaml").read_text())
    [rule] = [r for r in rules if r["title"] == "claude-runner-nodes-pull-own-images"]
    pilot = "512433820385"
    # A pull's first registry request carries no identity, which only
    # ANY_IDENTITY matches; operations and resources keep the rule narrow.
    assert rule["egressFrom"] == {"identityType": "ANY_IDENTITY"}
    assert rule["egressTo"]["operations"] == [
        {
            "serviceName": "artifactregistry.googleapis.com",
            "methodSelectors": [
                {"method": "artifactregistry.googleapis.com/DockerRead"}
            ],
        }
    ]
    assert rule["egressTo"]["resources"] == [f"projects/{pilot}"]


def _builds() -> dict[str, tuple[str, str]]:
    block = re.search(r'^builds="\n(.*?)^"', _text("05-images.sh"), re.M | re.S)
    assert block
    rows = [ln.split(":") for ln in block.group(1).split()]
    return {name: (upload, dockerfile) for name, upload, dockerfile in rows}


def test_image_names_match_the_manifests():
    manifests = (GCLOUD_DIR.parents[1] / ".k8s/claude-runner/proxies").glob("*.yaml")
    used = {
        m
        for p in manifests
        for m in re.findall(r"REPLACE_ME_REGISTRY/([a-z-]+):", p.read_text())
    }
    assert used == {"claude-http-proxy", "claude-ldap-proxy", "claude-ps-tunnel"}
    assert set(_builds()) == used | {"runner", "orchestrator"}
    digests = re.search(r"^for name in (.*); do$", _text("05-images.sh"), re.M)
    assert digests and set(digests.group(1).split()) == set(_builds())


def test_proxy_builds_upload_only_their_own_folder():
    for name, (upload, dockerfile) in _builds().items():
        if name.startswith("claude-"):
            folder = name.removeprefix("claude-")
            assert (upload, dockerfile) == (
                f".k8s/claude-runner/{folder}",
                "Dockerfile",
            )
        else:  # runner and orchestrator copy files from across the repo
            assert (upload, dockerfile) == (
                ".",
                f".k8s/claude-runner/{name}/Dockerfile",
            )
    [submit] = [c for c in _commands("05-images.sh") if "builds submit" in c]
    assert 'gcloud builds submit "${src_dir}/${upload}"' in submit


def test_builds_bill_the_pilot_project():
    # Billed to prod, the source upload to the pilot's bucket crosses the
    # VPC-SC perimeter.
    [submit] = [c for c in _commands("05-images.sh") if "builds submit" in c]
    assert '--billing-project="${pilot_project}"' in submit


def test_builds_use_a_larger_machine():
    cb = yaml.safe_load(_text("cloudbuild.yaml"))
    assert cb["options"]["machineType"] == "E2_HIGHCPU_8"


def test_pilot_project_enables_logging_and_hides_the_folder():
    # CLOUD_LOGGING_ONLY builds keep no logs without the Logging API.
    enable = next(c for c in _commands("01-project.sh") if "services enable" in c)
    assert enable.split().count("logging.googleapis.com") == 1
    # the repo is public: the folder ID is filled in at run time
    assert re.search(r"^folder=REPLACE_ME_FOLDER_ID$", _text("01-project.sh"), re.M)


def test_node_account_drops_editor_only_after_its_grants():
    text = "\n".join(_commands("03-cluster.sh"))
    assert "-compute@developer.gserviceaccount.com" in text
    grants = [
        text.index(f"--role={role}")
        for role in (
            "roles/container.defaultNodeServiceAccount",
            "roles/artifactregistry.reader",
        )
    ]
    remove = text.index("remove-iam-policy-binding")
    assert max(grants) < remove
    assert text[remove:].split("\n", 1)[0].endswith("--role=roles/editor")
    # removal runs only when the binding exists, so an org that withholds
    # editor, or a re-run, does not stop the script before create-auto
    check = text.index("get-iam-policy")
    assert check < text.index("if [[ -n ${editor} ]]; then") < remove
    assert "bindings.role=roles/editor" in text[check:remove]
