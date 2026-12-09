"""Check that every view Tableau or Cube reaches is authorized on the datasets it reads.

The Tableau service account reads BigQuery only through `kipptaf_tableau` and the
models that grant it access by name; Cube reads only `kipptaf_marts`. A view
either reaches that reads another dataset needs that dataset in its
`grant_access_to` config, or BigQuery denies the query. dbt writes those entries
when the view builds in prod.

Usage: uv run scripts/check_view_authorizations.py --project-dir src/dbt/kipptaf
    [--manifest <path>] [--suggest]

The manifest must be parsed with the prod target, since `grant_access_to` is
gated on it. --suggest prints the datasets each dataset's views need, for the
`+grant_access_to` lists in dbt_project.yml.
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT_SCHEMAS = ("kipptaf_tableau", "kipptaf_marts")  # Tableau, Cube
TABLEAU_SA = "serviceAccount:tableau@teamster-332318.iam.gserviceaccount.com"


def _relation(node: dict) -> tuple[str, str]:
    return node["database"], node["schema"]


def _materialized(node: dict) -> str | None:
    return node.get("config", {}).get("materialized")


def _is_root(node: dict) -> bool:
    if node["resource_type"] != "model":
        return False
    grants = node["config"].get("grants") or {}
    return node["schema"] in ROOT_SCHEMAS or any(
        TABLEAU_SA in grantees for grantees in grants.values()
    )


def required_datasets(manifest: dict) -> dict[str, set[tuple[str, str]]]:
    """Map each view Tableau or Cube reaches to the datasets outside its own that it reads."""
    nodes = {**manifest["nodes"], **manifest["sources"]}

    def parents(unique_id: str) -> set[str]:
        # An ephemeral model compiles into its child, so its parents are the child's.
        out = set[str]()
        for parent_id in nodes[unique_id].get("depends_on", {}).get("nodes", []):
            if parent_id not in nodes:
                continue
            if _materialized(nodes[parent_id]) == "ephemeral":
                out |= parents(parent_id)
            else:
                out.add(parent_id)
        return out

    required = defaultdict[str, set[tuple[str, str]]](set)
    stack = [uid for uid, node in nodes.items() if _is_root(node)]
    seen = {*stack}
    while stack:
        uid = stack.pop()
        node = nodes[uid]
        if _materialized(node) != "view":
            continue  # a table or source holds its own data; the chain stops here
        for parent_id in parents(uid):
            parent = nodes[parent_id]
            if _relation(parent) != _relation(node):
                required[uid].add(_relation(parent))
            if parent_id not in seen:
                seen.add(parent_id)
                stack.append(parent_id)
    return required


def granted(node: dict) -> set[tuple[str, str]]:
    return {
        (g["project"], g["dataset"])
        for g in node["config"].get("grant_access_to") or []
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", required=True)
    parser.add_argument(
        "--manifest", help="default: <project-dir>/target/manifest.json"
    )
    parser.add_argument("--suggest", action="store_true")
    args = parser.parse_args(argv)

    manifest = json.loads(
        Path(
            args.manifest or Path(args.project_dir) / "target/manifest.json"
        ).read_text()
    )
    nodes = manifest["nodes"]
    required = required_datasets(manifest)

    if args.suggest:
        by_dataset = defaultdict[str, set[str]](set)
        for uid, datasets in required.items():
            by_dataset[nodes[uid]["schema"]] |= {d for _, d in datasets}
        for dataset, needs in sorted(by_dataset.items()):
            print(f"{dataset}: {', '.join(sorted(needs))}")
        return 0

    errors = [
        f"{nodes[uid]['original_file_path']}: grant_access_to lacks "
        f"{', '.join(sorted(f'{p}.{d}' for p, d in missing))}"
        for uid, datasets in sorted(required.items())
        if (missing := datasets - granted(nodes[uid]))
    ]
    for error in errors:
        print(error)
    if errors:
        print(
            f"\n{len(errors)} view(s) Tableau or Cube reaches would fail with Access Denied. "
            "Add the datasets to the folder's +grant_access_to in dbt_project.yml "
            "(run with --suggest for the full lists). A model that sets its own "
            "schema needs its own grant_access_to in its properties yml. After "
            "merge, rematerialize each listed view: a config change alone does "
            "not rebuild it, and dbt writes the entry only on a build."
        )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
