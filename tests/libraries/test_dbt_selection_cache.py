from types import SimpleNamespace

from dagster_dbt import asset_utils

import teamster.libraries.dbt.selection_cache as selection_cache


def _setup(monkeypatch, tmp_path):
    calls = []

    def fake_select(**kwargs):
        calls.append(kwargs["select"])
        return {f"model.p.{kwargs['select']}"}

    monkeypatch.setattr(selection_cache, "_select_unique_ids", fake_select)
    project = SimpleNamespace(manifest_path=tmp_path / "manifest.json")
    return calls, project


def _select(project, select, invocation_id="run-1"):
    return selection_cache.cached_select_unique_ids(
        select=select,
        exclude="",
        selector="",
        project=project,  # ty: ignore[invalid-argument-type]
        manifest_json={"metadata": {"invocation_id": invocation_id}},
    )


def test_patches_dagster_dbt():
    patched = asset_utils.select_unique_ids  # pyright: ignore[reportPrivateImportUsage]
    assert patched is selection_cache.cached_select_unique_ids


def test_second_load_reads_the_cache(monkeypatch, tmp_path):
    calls, project = _setup(monkeypatch, tmp_path)

    assert _select(project, "tag:a") == {"model.p.tag:a"}
    assert _select(project, "tag:a") == {"model.p.tag:a"}
    assert _select(project, "tag:b") == {"model.p.tag:b"}

    assert calls == ["tag:a", "tag:b"]


def test_new_manifest_misses_the_cache(monkeypatch, tmp_path):
    calls, project = _setup(monkeypatch, tmp_path)

    _select(project, "tag:a", invocation_id="run-1")
    _select(project, "tag:a", invocation_id="run-2")

    assert calls == ["tag:a", "tag:a"]


def test_without_project_never_caches(monkeypatch, tmp_path):
    calls, _ = _setup(monkeypatch, tmp_path)

    _select(None, "fqn:*")
    _select(None, "fqn:*")

    assert calls == ["fqn:*", "fqn:*"]
    assert not list(tmp_path.iterdir())
