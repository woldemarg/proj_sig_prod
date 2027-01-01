"""A turn as the API gives it (13 §6): the rows of its transcript, its answer, its bounds and what it took; and a note
of its session. The loop makes them, the store keeps them and a stream carries them, all in these shapes, so a stored
turn shows what a live one showed."""

import datetime as dt
import math
import uuid
from typing import Annotated, Any, Literal, NamedTuple

from ig_common import http
from ig_common.scope import DocumentRef, Ref
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

State = Literal["running", "answered", "failed", "cancelled"]
SHOWN = 4000  # characters of a reply's words that a row keeps
DEPTH = 32  # levels of a call's arguments, three times what the deepest scope takes


def storable(value: Any, depth: int = DEPTH) -> Any:
    """What a model wrote, less what no JSON of the database holds: a NUL, and half of a surrogate pair. A `ValueError`
    for a number that is not finite, and for a value nested deeper than `depth`."""
    if isinstance(value, dict | list) and not depth:
        raise ValueError("nested too deep")
    if isinstance(value, dict):
        return {storable(key): storable(one, depth - 1) for key, one in value.items()}
    if isinstance(value, list):
        return [storable(one, depth - 1) for one in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("not finite")
    return value.replace("\0", "\ufffd").encode(errors="replace").decode() if isinstance(value, str) else value


Written = Annotated[str, BeforeValidator(storable)]


class Shape(BaseModel):
    # An answer holds every field; an error that reaches the log quotes none of them.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True, hide_input_in_errors=True)


class Row(Shape):
    seq: int = Field(ge=0)
    call: int = Field(ge=0)  # the model call it belongs to, from 1; 0 for what came before the first
    at: dt.datetime = Field(default_factory=lambda: dt.datetime.now(dt.UTC))


class WordsStep(Row):
    kind: Literal["think", "say"]
    text: Annotated[Written, BeforeValidator(lambda text: text[:SHOWN])]


class TurnDelta(Shape):
    """A piece of a reply as it is written, which no store keeps."""

    call: int = Field(ge=1)
    kind: Literal["think", "say"]
    text: Written


class StepError(Shape):
    code: str
    message: Written


class StepRef(Shape):
    ref: Ref
    read: bool
    title: str | None
    document: DocumentRef | None


class ToolStep(Row):
    kind: Literal["tool"] = "tool"
    tool: Written
    input: Annotated[dict[str, Any], BeforeValidator(storable)]
    outcome: Literal["started", "ok", "error"] = "started"
    error: StepError | None = None
    counts: dict[str, int] = {}
    refs: list[StepRef] = []
    result_chars: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)


class MarkStep(Row):
    kind: Literal["mark"] = "mark"
    code: Literal["notice", "budget", "handoff", "again", "repair", "basis"]
    details: dict[str, Any] = {}


class Citation(Shape):
    n: int = Field(ge=1)
    ref: Ref
    title: str | None
    document: DocumentRef | None
    chunk_id: int | None


class Inclusion(Shape):
    path: str
    under: str
    title: str
    body: str


class Covered(Shape):
    ref: Ref
    title: str | None
    listed: int = Field(ge=1)
    read: int = Field(ge=0)


class Answer(Shape):
    text: Written
    citations: list[Citation] = []
    inclusions: list[Inclusion] = []
    notes: list[str] = []
    grounded: bool = True
    removed: int = Field(default=0, ge=0)
    partial: bool = False
    coverage: list[Covered] = []


class Earlier(NamedTuple):
    """A turn of the session before the one that runs."""

    question: str
    state: State
    answer: Answer | None


class Bounds(Shape):
    steps: int = Field(ge=1)
    seconds: int = Field(ge=1)
    tokens: int = Field(ge=1)


class Basis(Shape):
    epoch: int | None
    run_id: uuid.UUID | None


NoteType = Literal["plan", "finding", "entity", "node"]


class Source(Shape):
    id: str
    resource: Ref
    title: str | None = None


class NoteBrief(Shape):
    path: str
    type: NoteType
    title: str
    description: str
    status: Literal["draft", "stable", "deprecated"]
    updated_at: dt.datetime


class Note(NoteBrief):
    resource: Ref | None = None
    tags: list[str] = []
    sources: list[Source] = []
    scope: dict[str, Any] | None = None
    basis: Basis | None = None
    continues: str | None = None
    body: Written


class Generated(Shape):
    by: str
    at: dt.datetime


class StoredNote(Note):
    generated: Generated


class Usage(Shape):
    model: str | None = None
    calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    cached_prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)


class TurnState(Shape):
    turn_id: uuid.UUID
    state: State


class TurnEnd(Shape):
    state: State
    basis: Basis | None
    usage: Usage
    finished_at: dt.datetime


class TurnBrief(TurnState):
    question: str
    started_at: dt.datetime
    finished_at: dt.datetime | None


class Turn(TurnBrief):
    session_id: uuid.UUID
    agent_profile: str
    budget: Bounds
    basis: Basis | None
    steps: list[WordsStep | ToolStep | MarkStep]
    answer: Answer | None
    usage: Usage
    error: http.Error | None
