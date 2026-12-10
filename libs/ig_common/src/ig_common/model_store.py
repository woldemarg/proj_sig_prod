"""The model services' files (11 §2.1, §5.4): `python -m ig_common.model_store`, run once by `model-init` before them.

The user fetches each model repository the manifest names, once, as a plain folder `<source>/<name>`, `name` being
the part of the repository's id after its organisation. The store lays each one out where its loader reads it: a
`plain` model as the folder `<store>/<name>`; a `hub` model as the model hub's cache, under
`<store>/hub/models--<organisation>--<name>/snapshots/<revision>/`, with the `refs/main` reference that names the
revision. Every file is checked against the manifest's size before anything is copied and against its SHA-256 as it
is copied; a copy first clears the store, so no file of an earlier manifest stays. The marker `<store>/.complete`,
the manifest's digest, is written last, after every file is on the disk: a store that holds it is not copied again,
and a copy that was cut short has none and is done again. Nothing here downloads.
"""

import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import IO, Any

from ig_common import logs, settings

HELP = "fetch the model files as the README's section on model files shows"
log = logging.getLogger("ig_common.model_store")


class Settings(settings.Settings):
    model_source: str  # the user's directory of plain model folders, mounted read-only
    model_store: str  # the `models` volume
    model_manifest: str  # deploy/compose/models.json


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
        if m["layout"] == "hub":  # the extractor reads its label encoder at `main`, never at a revision
            (ref := _place(m, store).parents[1] / "refs" / "main").parent.mkdir(exist_ok=True)
            _write(ref, m["revision"])
    _write(marker, digest)
    return len(files)


def _place(model: dict[str, Any], store: Path) -> Path:
    organisation, name = str(model["repository"]).split("/")
    if model["layout"] == "plain":
        return store / name
    return store / "hub" / f"models--{organisation}--{name}" / "snapshots" / str(model["revision"])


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


def _stop(wrong: list[str]) -> None:
    if wrong:
        raise SystemExit("model files: " + "; ".join(wrong) + f"; {HELP}")


def main() -> None:
    config = settings.load(Settings)
    logs.configure("model-init")
    manifest = json.loads(Path(config.model_manifest).read_text(encoding="utf-8"))
    copied = lay_out(manifest, Path(config.model_source), Path(config.model_store))
    log.info("copied %d model files; the store holds the manifest's files", copied)


if __name__ == "__main__":
    main()
