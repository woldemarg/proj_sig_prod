"""The deployment's demonstrations (02 §7.7, PL-190): presets over the loader. Each is a folder of
`IG_INGESTION_DEMONSTRATIONS` with a `demo.json`, which says what its corpus is created with and where its documents
come from; it has no code of its own. Nothing outside a demonstration's folder is read, links followed, and one that
cannot be loaded is listed with the reason, beside the others."""

import re
from pathlib import Path
from typing import Annotated, Any, Literal

from ig_common.http import CORPUS
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, TypeAdapter, ValidationError, field_validator

from ig_ingestion import loader

NAME = r"^[a-z][a-z0-9-]*$"
SourceType = Literal["jsonl", "directory", "articles"]


class CardProfile(BaseModel):
    """A profile to register, and to bind over the deployment's default of its kind."""

    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    name: str
    config: dict[str, Any]

    @field_validator("kind")
    @classmethod
    def _is_a_demonstration_s(cls, kind: str) -> str:
        if kind in ("agent", "summary"):
            raise ValueError(f"the `{kind}` profile of a corpus is the deployment's, not a demonstration's")
        return kind


class _Told(BaseModel):
    title: str = Field(min_length=1)
    about: str = Field(min_length=1)
    corpus_id: str = Field(pattern=CORPUS)
    documents: PositiveInt
    profiles: list[CardProfile] = []


class Card(_Told):
    source: SourceType
    entity_types: dict[str, Any] | None
    profiles: list[CardProfile]


class Demonstration(BaseModel):
    name: str
    unavailable: str | None
    card: Card | None


class DemonstrationList(BaseModel):
    items: list[Demonstration]


class _Source(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: SourceType
    path: str  # its file or folder


class _File(_Told):
    """A `demo.json`."""

    model_config = ConfigDict(extra="forbid", strict=True)
    source: _Source
    entity_types: str | None = None  # their file


class _Row(BaseModel):
    """What a load's row holds of a document, within the bounds of its registration (02 §7.1)."""

    external_id: Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[^\x00]*$")] | None
    title: loader.Title


FILE, TYPES = TypeAdapter(_File), TypeAdapter(dict[str, Any])


def _json[T](folder: Path, name: str, shape: TypeAdapter[T]) -> T:
    """The JSON file `name` of `folder`; a `ValueError` that names it when it is not of that shape."""
    file = loader.inside(folder, name)
    try:
        return shape.validate_json(file.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{name}: {loader.told(error)}") from None


def _card(root: Path, name: str) -> tuple[Card, str]:
    """The card of the demonstration `name` of `root`, and the path of its source."""
    folder = loader.inside(root, name)
    read = _json(folder, "demo.json", FILE)
    types = _json(folder, read.entity_types, TYPES) if read.entity_types else None
    fields: dict[str, Any] = read.model_dump() | {"source": read.source.type, "entity_types": types}
    card = Card(**fields)
    # what the answer cannot hold, a config nested too deep for it, is refused here, with the reason
    DemonstrationList(items=[Demonstration(name=name, unavailable=None, card=card)]).model_dump_json()
    return card, read.source.path


def _source(root: Path, name: str, card: Card, path: str) -> Path:
    """The file or folder that the documents of the demonstration `name` come from."""
    source = loader.inside(root / name, path)
    if not (source.is_dir() if card.source == "directory" else source.is_file()):
        raise ValueError(f"its source {path} is not here, or is not what a source of type {card.source} reads")
    return source


def listed(root: Path | None) -> list[Demonstration]:
    """The demonstrations of the folder `root`, by name; none without one."""
    found = []
    for folder in sorted(root.iterdir()) if root and root.is_dir() else ():
        if not (re.fullmatch(NAME, folder.name) and folder.is_dir()):
            continue
        card, reason = None, None
        try:
            card, path = _card(folder.parent, folder.name)
            _source(folder.parent, folder.name, card, path)
        except (OSError, ValueError) as error:
            reason = loader.told(error)
        found.append(Demonstration(name=folder.name, unavailable=reason, card=card))
    return found


def _opened(root: Path | None, name: str) -> tuple[SourceType, Path]:
    """The source of the demonstration `name`, which is one the listing gives as sound. `LookupError` when there is no
    such demonstration, `ValueError` or `OSError` when it cannot be loaded."""
    if root is None or not (root / name).is_dir():
        raise LookupError(f"no demonstration {name}")
    card, path = _card(root, name)
    return card.source, _source(root, name, card, path)


def declared(root: Path | None, name: str) -> list[tuple[str | None, str]]:
    """What the demonstration `name` loads, in order: each document's external id, which an article has none of until
    it is fetched, and its title. The errors are those of `_opened`; a document that no row could hold is one."""
    kind, source = _opened(root, name)
    rows: list[tuple[str | None, str]]
    if kind == "articles":
        rows = [(None, title) for title in loader.titles(source)]
    else:
        rows = [(one.external_id, one.title) for one in _read(kind, source) if isinstance(one, loader.Document)]
    if not rows:
        raise ValueError("its source declares no document")
    for number, (external_id, title) in enumerate(rows, 1):
        try:
            _Row(external_id=external_id, title=title)
        except ValidationError as error:
            raise ValueError(f"document {number}: {loader.told(error)}") from None
    return rows


def records(root: Path | None, name: str) -> list[loader.Record]:
    """The records of the demonstration `name`, their files not yet read; none of a live one, whose titles the load's
    rows hold. The errors are those of `_opened`."""
    return _read(*_opened(root, name))


def _read(kind: SourceType, source: Path) -> list[loader.Record]:
    match kind:
        case "articles":
            return []
        case "jsonl":
            return list(loader.jsonl(source))
        case "directory":  # a link among its files may lead out, which `inside` refuses
            return [one for one in loader.directory(source) if loader.inside(source, one.external_id)]
