import ast
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from ig_common import model_store

REVISION = "0123456789abcdef0123456789abcdef01234567"
FILES = {"config.json": b'{"size": 4}', "pooling/config.json": b"{}", "weights.bin": bytes(range(256)) * 4}


def model(repository: str, layout: str) -> dict[str, Any]:
    files = {name: [len(data), hashlib.sha256(data).hexdigest()] for name, data in FILES.items()}
    return {"repository": repository, "revision": REVISION, "layout": layout, "files": files}


@pytest.fixture
def manifest() -> dict[str, Any]:
    return {"models": [model("org-a/plain-model", "plain"), model("org-b/hub-model", "hub")]}


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """The user's directory: one plain folder per model repository, named after the repository, plus a stray file."""
    for folder in ("plain-model", "hub-model"):
        for name, data in FILES.items():
            path = tmp_path / "source" / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    (tmp_path / "source" / "plain-model" / "README.md").write_text("not in the manifest")
    return tmp_path / "source"


def test_a_tree_equal_to_the_manifest_is_laid_out_as_each_loader_reads_it(
    manifest: dict[str, Any], source: Path, tmp_path: Path
) -> None:
    store = tmp_path / "store"
    assert model_store.lay_out(manifest, source, store) == 6
    hub = store / "models--org-b--hub-model"  # the store is the hub cache's root: `HF_HUB_CACHE` names it
    assert sorted(p.name for p in store.iterdir()) == [".complete", hub.name, "plain-model"]
    for folder in (store / "plain-model", hub / "snapshots" / REVISION):
        assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == FILES
    assert (hub / "refs" / "main").read_text() == REVISION  # the reference the extractor reads the label encoder by


def test_every_missing_or_short_file_is_named_before_anything_is_copied(
    manifest: dict[str, Any], source: Path, tmp_path: Path
) -> None:
    (source / "plain-model" / "weights.bin").unlink()
    (source / "hub-model" / "pooling" / "config.json").write_bytes(b"{")
    with pytest.raises(SystemExit, match="scripts/stack.py up") as stopped:
        model_store.lay_out(manifest, source, tmp_path / "store")
    assert "plain-model/weights.bin is missing" in str(stopped.value)
    assert "hub-model/pooling/config.json holds 1 bytes, the manifest says 2" in str(stopped.value)
    assert not (tmp_path / "store").exists()


def test_a_changed_file_is_named_and_the_store_gets_no_marker(
    manifest: dict[str, Any], source: Path, tmp_path: Path
) -> None:
    (source / "hub-model" / "config.json").write_bytes(b'{"size": 5}')  # the same size, another content
    with pytest.raises(SystemExit, match="scripts/stack.py up") as stopped:
        model_store.lay_out(manifest, source, tmp_path / "store")
    assert "hub-model/config.json differs from the manifest" in str(stopped.value)
    assert "plain-model" not in str(stopped.value)
    assert not (tmp_path / "store" / ".complete").exists()


def test_a_second_run_copies_nothing(manifest: dict[str, Any], source: Path, tmp_path: Path) -> None:
    store = tmp_path / "store"
    model_store.lay_out(manifest, source, store)
    (source / "plain-model" / "weights.bin").unlink()  # the source is not even read
    assert model_store.lay_out(manifest, source, store) == 0


@pytest.mark.parametrize("marker", [None, "another manifest's digest"])
def test_a_copy_without_this_manifests_marker_is_done_again(
    manifest: dict[str, Any], source: Path, tmp_path: Path, marker: str | None
) -> None:
    store = tmp_path / "store"
    model_store.lay_out(manifest, source, store)
    (store / "plain-model" / "weights.bin").write_bytes(b"cut short")
    if marker is None:
        (store / ".complete").unlink()
    else:
        (store / ".complete").write_text(marker)
    assert model_store.lay_out(manifest, source, store) == 6
    assert (store / "plain-model" / "weights.bin").read_bytes() == FILES["weights.bin"]
    assert model_store.lay_out(manifest, source, store) == 0


def test_a_copy_that_fails_takes_the_previous_manifests_marker_with_it(
    manifest: dict[str, Any], source: Path, tmp_path: Path
) -> None:
    store = tmp_path / "store"
    model_store.lay_out(manifest, source, store)
    another = json.loads(json.dumps(manifest))
    another["models"][1]["files"]["config.json"][1] = "0" * 64  # the copy overwrites the store, then fails
    with pytest.raises(SystemExit, match="hub-model/config.json differs"):
        model_store.lay_out(another, source, store)
    (store / "plain-model" / "weights.bin").write_bytes(b"overwritten")  # what the failed copy may have left
    assert model_store.lay_out(manifest, source, store) == 6


def test_a_remote_model_s_files_are_neither_asked_for_nor_laid_out(
    manifest: dict[str, Any], source: Path, tmp_path: Path
) -> None:
    for m, process in zip(manifest["models"], ("embeddings", "entity"), strict=True):
        m["process"] = process
    assert model_store.served(manifest, "local", "local") == manifest
    remote = model_store.served(manifest, "local", "remote")
    assert [m["repository"] for m in remote["models"]] == ["org-a/plain-model"]
    assert [m["repository"] for m in model_store.served(manifest, "remote", "local")["models"]] == ["org-b/hub-model"]
    for name in FILES:  # the extractor's folder is not there at all
        (source / "hub-model" / name).unlink()
    store = tmp_path / "store"
    assert model_store.lay_out(remote, source, store) == 3
    assert sorted(p.name for p in store.iterdir()) == [".complete", "plain-model"]
    with pytest.raises(SystemExit, match="hub-model/config.json is missing"):  # back to local, the files are asked for
        model_store.lay_out(model_store.served(manifest, "local", "local"), source, store)
    shutil.rmtree(source)  # both on servers: no file is asked for, and the store keeps none of the earlier manifest
    assert model_store.lay_out(model_store.served(manifest, "remote", "remote"), source, store) == 0
    assert [p.name for p in store.iterdir()] == [".complete"]


def test_a_new_manifests_copy_leaves_no_file_of_the_earlier_one(
    manifest: dict[str, Any], source: Path, tmp_path: Path
) -> None:
    store = tmp_path / "store"
    model_store.lay_out(manifest, source, store)
    newer = json.loads(json.dumps(manifest))
    del newer["models"][0]["files"]["weights.bin"]  # a plain model's weights dropped, a hub model's revision moved
    newer["models"][1]["revision"] = "f" * 40
    assert model_store.lay_out(newer, source, store) == 5
    hub = store / "models--org-b--hub-model"
    assert not (store / "plain-model" / "weights.bin").exists()
    assert [p.name for p in (hub / "snapshots").iterdir()] == ["f" * 40]
    assert (hub / "refs" / "main").read_text() == "f" * 40


def test_every_file_reference_and_name_is_on_the_disk_before_the_marker(
    manifest: dict[str, Any], source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, synced = tmp_path / "store", []
    monkeypatch.setattr(os, "fsync", lambda fd: synced.append(os.fstat(fd).st_ino))
    model_store.lay_out(manifest, source, store)
    written = {p.stat().st_ino for p in store.rglob("*") if p.is_file()}
    files, marker = [i for i in synced if i in written], (store / ".complete").stat().st_ino
    assert len(files) == len(set(files)) == len(written) == 8  # six files, a reference, the marker
    assert files[-1] == marker
    if os.name == "posix":  # every folder's entries before the marker, then the store's with the marker's (fsync(2))
        folders = {p.stat().st_ino for p in [store, *store.rglob("*")] if p.is_dir()}
        assert folders <= set(synced[: synced.index(marker)])
        assert synced[synced.index(marker) + 1 :] == [store.stat().st_ino]
    else:
        assert synced == files  # a folder cannot be opened on Windows


def test_the_module_imports_no_network_client() -> None:
    tree = ast.parse(Path(model_store.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names} | {
        f"{node.module}.{alias.name}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    roots = {name.split(".")[0] for name in imported}
    assert roots <= set(sys.stdlib_module_names) | {"ig_common"}
    assert not roots & {"socket", "ssl", "http", "urllib", "ftplib"}
    assert {name for name in imported if name.startswith("ig_common")} <= {"ig_common.logs", "ig_common.settings"}


def test_the_committed_manifest_holds_the_extractor_profiles_revisions() -> None:
    root = Path(__file__).parents[3]
    manifest = json.loads((root / "deploy/compose/models.json").read_text(encoding="utf-8"))
    pinned = [
        p["config"]["models"]["default"]
        for p in json.loads((root / "services/entity/src/ig_entity/profiles.json").read_text(encoding="utf-8"))
        if p["kind"] == "extractor" and p["name"] != "stub"
    ]
    revisions = {m["repository"]: (m["layout"], m["revision"]) for m in manifest["models"]}
    assert len(pinned) == 2  # parity's and the multilingual one, each with the encoder its library reads at `main`
    for model in pinned:
        assert revisions.pop(model["name"]) == ("hub", model["revision"])
        encoder = model.get("labels_encoder") or model["encoder"]
        assert revisions.pop(encoder["name"]) == ("hub", encoder["revision"])
    assert [(name, layout, len(revision)) for name, (layout, revision) in revisions.items()] == [
        ("Qwen/Qwen3-Embedding-0.6B", "plain", 40)
    ]
    assert all(len(sha) == 64 and size > 0 for m in manifest["models"] for size, sha in m["files"].values())
