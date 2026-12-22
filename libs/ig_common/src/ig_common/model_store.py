"""The model services' files (11 §2.1, §5.4): `python -m ig_common.model_store`, run once by `model-init` before them.

Each model repository the manifest names is a plain folder `<source>/<name>`, fetched once by `scripts/stack.py up` or
copied, `name` being the part of the repository's id after its organisation. The store lays each one out where its
loader reads it: a `plain` model as the folder `<store>/<name>`; a `hub` model as a repository of the model hub's
cache, which is the store itself (`HF_HUB_CACHE` names it), under
`<store>/models--<organisation>--<name>/snapshots/<revision>/`, with the `refs/main` reference that names the
revision. Every file is checked against the manifest's size before anything is copied and against its SHA-256 as it is
copied; a copy first clears the store, so no file of an earlier manifest stays. The marker `<store>/.complete`, the
manifest's digest, is written last, after every file and every name is on the disk: a store that holds it is not
copied again, and a copy that was cut short has none and is done again. Each model names the process that reads it,
`embeddings` or `entity`; where that process's model runs on a remote server (`IG_MODEL_EMBEDDER=remote`,
`IG_MODEL_EXTRACTOR=remote`; PL-122), its models are neither asked for nor laid out. Nothing here downloads.
"""

import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import IO, Any, Literal

from ig_common import logs, settings

HELP = "delete a file that differs and run `scripts/stack.py up`, which fetches the missing ones"
log = logging.getLogger("ig_common.model_store")


class Settings(settings.Settings):
    model_source: str  # the user's directory of plain model folders, mounted read-only
    model_store: str  # the `models` volume
    model_manifest: str  # deploy/compose/models.json
    model_embedder: Literal["local", "remote"] = "local"  # where each model runs: `remote` reads no model file here
    model_extractor: Literal["local", "remote"] = "local"


def served(manifest: dict[str, Any], embedder: str, extractor: str) -> dict[str, Any]:
    """The manifest of the models this deployment reads: without those of a model that runs on a remote server."""
    where = {"embeddings": embedder, "entity": extractor}
    return manifest | {"models": [m for m in manifest["models"] if where[m["process"]] == "local"]}


def lay_out(manifest: dict[str, Any], source: Path, store: Path) -> int:
    """The number of files copied: none when the store holds this manifest's marker, else every file, into a cleared
    store. A missing or different file stops it with the file's name, and no marker is written."""
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    marker = store / ".complete"
    if marker.is_file() and marker.read_text() == digest:
        return 0
    files = [
        (Path(m["repository"].split("/")[1], name), _place(m, store) / name, size, sha)
        for m in manifest["models"]
        for name, (size, sha) in m["files"].items()
    ]
    wrong = []
    for name, _, size, _ in files:
        if not (source / name).is_file():
            wrong.append(f"{name.as_posix()} is missing")
        elif (held := (source / name).stat().st_size) != size:
            wrong.append(f"{name.as_posix()} holds {held} bytes, the manifest says {size}")
    _stop(wrong)
    for child in store.iterdir() if store.is_dir() else ():  # an earlier manifest's files, its marker among them
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    _stop(
        [
            f"{name.as_posix()} differs from the manifest"
            for name, to, _, sha in files
            if _copy(source / name, to) != sha
        ]
    )
    for m in manifest["models"]:
        if m["layout"] == "hub":  # the extractor's library reads an encoder at `main`, never at a revision
            (ref := _folder(m, store) / "refs" / "main").parent.mkdir(exist_ok=True)
            _write(ref, m["revision"])
    _sync_names(*(folder for folder, _, _ in os.walk(store, topdown=False)))  # every file's name before the marker's
    _write(marker, digest)
    _sync_names(str(store))
    return len(files)


def _folder(model: dict[str, Any], store: Path) -> Path:
    """A model's folder: its name, or for a `hub` model its repository in the model hub's cache."""
    organisation, name = str(model["repository"]).split("/")
    return store / (f"models--{organisation}--{name}" if model["layout"] == "hub" else name)


def _place(model: dict[str, Any], store: Path) -> Path:
    """Where a model's files go: its folder, or a `hub` model's snapshot of its revision."""
    folder = _folder(model, store)
    return folder / "snapshots" / str(model["revision"]) if model["layout"] == "hub" else folder


def _copy(source: Path, to: Path) -> str:
    """Copies `source` to `to`, and returns the SHA-256 of what it copied."""
    to.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with source.open("rb") as reader, to.open("wb") as writer:
        while block := reader.read(1 << 20):
            digest.update(block)
            writer.write(block)
        _sync(writer)
    return digest.hexdigest()


def _write(path: Path, text: str) -> None:
    with path.open("w") as file:
        file.write(text)
        _sync(file)


def _sync(file: IO[Any]) -> None:
    """On the disk before the marker: a power cut must not keep the marker and lose a file's end."""
    file.flush()
    os.fsync(file.fileno())


def _sync_names(*folders: str) -> None:
    """The folders' entries on the disk: `fsync` of a file keeps its bytes, not its name (fsync(2)). Only where a
    folder can be opened, as on Linux, the image's system; Windows, where the unit tests also run, cannot."""
    if os.name != "posix":
        return
    for folder in folders:
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _stop(wrong: list[str]) -> None:
    if wrong:
        raise SystemExit("model files: " + "; ".join(wrong) + f"; {HELP}")


def main() -> None:
    config = settings.load(Settings)
    logs.configure("model-init")
    manifest = json.loads(Path(config.model_manifest).read_text(encoding="utf-8"))
    manifest = served(manifest, config.model_embedder, config.model_extractor)
    copied = lay_out(manifest, Path(config.model_source), Path(config.model_store))
    log.info("copied %d model files; the store holds the manifest's files", copied)


if __name__ == "__main__":
    main()
