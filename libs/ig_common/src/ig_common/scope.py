"""A scope's grammar and the forms of a reference (07 §7.5; docs/agent/01-toolset-ssd.md §4), one definition for
navigation's requests and for the tools of the agent, whose model writes them: what stands under a form's class is its
meaning, as the model reads it in the schema. What a scope selects is navigation's (`ig_navigation.scope`)."""

from collections.abc import Callable
from itertools import chain
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StringConstraints,
    Tag,
    WrapValidator,
)
from pydantic_core import PydanticCustomError

UUID = "[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}"
DAY = "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$"
CLAUSES = 8  # at most in a scope
REFERENCES, WORDS = 200, 20  # at most in a clause
FORMS = ("in", "mentions", "text", "dated", "kind", "any", "not")  # a clause's, by the key that makes it one
BESIDE = {"link": ("mentions",), "within": ("mentions", "text")}  # a key that stands beside a form's own: whose


def sendable(text: str) -> str:
    if "\0" in text:  # no text of the database holds one
        raise ValueError("a text holds no NUL character")
    text.encode()  # nor half of a surrogate pair, which raises a ValueError too
    return text


def _item(text: str) -> str:
    if sum(ch.isalpha() or ch.isdecimal() for ch in text) < 3:  # what the index keeps: not `²`, nor `½`
        raise ValueError("an item has three letters or digits at least")
    return sendable(text)


Member = Annotated[
    str, StringConstraints(pattern=f"^((chunk|concept|community):[1-9][0-9]*|document:{UUID})$")
]  # what a chunk may belong to
EntityRef = Annotated[str, StringConstraints(pattern="^entity:[1-9][0-9]*$")]
ChunkRef = Annotated[str, StringConstraints(pattern="^chunk:[1-9][0-9]*$")]
DocumentRef = Annotated[str, StringConstraints(pattern=f"^document:{UUID}$")]  # not a node of the graph
ReadRef = Annotated[str, StringConstraints(pattern=f"^(chunk:[1-9][0-9]*|document:{UUID})$")]  # what holds text
CommunityRef = Annotated[str, StringConstraints(pattern="^community:[1-9][0-9]*$")]
NODE_REF = r"^(chunk|entity|concept|community):[1-9][0-9]*$"
NodeRef = Annotated[str, StringConstraints(pattern=NODE_REF)]
REFERENCE = f"^((chunk|entity|concept|community):[1-9][0-9]*|document:{UUID})$"
Ref = Annotated[str, StringConstraints(pattern=REFERENCE)]
IsoDate = Annotated[str, StringConstraints(pattern=DAY)]
Item = Annotated[str, StringConstraints(min_length=3, max_length=100, pattern=r"^\S+$"), AfterValidator(_item)]
Word = Annotated[str, StringConstraints(min_length=1, max_length=32), AfterValidator(sendable)]
Label = Annotated[str, AfterValidator(sendable)]  # an entity type


class Strict(BaseModel):
    """A request's object: an unknown key is refused, since a misspelt clause would widen the scope."""

    model_config = ConfigDict(extra="forbid")


def _held(clause: Any) -> list[str]:
    """The forms whose keys a clause holds."""
    return [key for key in FORMS if key in clause] if isinstance(clause, dict) else []


def _form(clause: Any) -> str | None:
    """A clause's tag: the key of the one form it holds, in brackets, which tell it from that key in an error's
    place."""
    held = _held(clause.model_dump(by_alias=True) if isinstance(clause, BaseModel) else clause)  # or one read already
    return f"<{held[0]}>" if len(held) == 1 else None


def _by_key(*keys: str) -> Discriminator:
    """A clause is read as the form whose key it holds, so an error is that form's alone, or says which keys it may."""
    says = f"takes one of the keys {', '.join(keys)}, each in a clause of its own"
    return Discriminator(_form, custom_error_type="clause", custom_error_message=says)


class In(Strict):
    """The chunk is one of these, or lies in one of these documents, topics (concepts) or communities."""

    in_: Annotated[list[Member], Field(alias="in", min_length=1, max_length=REFERENCES)]


Within = Annotated[
    Literal["document"] | None,
    Field(description="Widens the clause to every chunk of a document that has such a chunk."),
]


class Mentions(Strict):
    """The chunk is linked to at least one of these entities."""

    mentions: Annotated[list[EntityRef], Field(min_length=1, max_length=REFERENCES)]
    link: Annotated[
        Literal["mention", "name", "any"],
        Field(description="By a mention extracted from the chunk, by a known name that stands in it, or by either."),
    ] = "mention"
    within: Within = None


class Text(Strict):
    """The chunk holds a word that begins with one of these, so a stem finds its forms, or a designation, such as
    AB-14.02/C, that is one of these or begins so."""

    text: Annotated[list[Item], Field(min_length=1, max_length=WORDS)]
    within: Within = None


class DateRange(Strict):
    from_: Annotated[IsoDate | None, Field(alias="from")] = None
    to: IsoDate | None = None


class Dated(Strict):
    """The chunk's document carries a date in this range, both days included; a bound left out is open."""

    dated: DateRange


class Kind(Strict):
    """The chunk's document is of one of these kinds."""

    kind: Annotated[list[Word], Field(min_length=1, max_length=WORDS)]


_In = Annotated[In, Tag("<in>")]
_Mentions = Annotated[Mentions, Tag("<mentions>")]
_Text = Annotated[Text, Tag("<text>")]
_Dated = Annotated[Dated, Tag("<dated>")]
_Kind = Annotated[Kind, Tag("<kind>")]
Leaf = Annotated[_In | _Mentions | _Text, _by_key(*FORMS[:3])]


class AnyOf(Strict):
    """At least one of these clauses holds."""

    any_: Annotated[list[Leaf], Field(alias="any", min_length=2, max_length=4)]


class Not(Strict):
    """The clause does not hold."""

    not_: Annotated[_In | _Mentions | _Text | _Kind, _by_key(*FORMS[:3], "kind"), Field(alias="not")]


_AnyOf = Annotated[AnyOf, Tag("<any>")]
_Not = Annotated[Not, Tag("<not>")]
Clause = Annotated[_In | _Mentions | _Text | _Dated | _Kind | _AnyOf | _Not, _by_key(*FORMS)]


def parts(clause: Any) -> list[Any]:
    """What a clause of `all` says: where it holds several forms, a clause for each, since every clause of `all` is to
    hold, and a model that writes it so is not sent back for it. A key that stands beside a form's own goes with the
    one form there that takes it; where none or two do, or the key is unknown, the clause is left as it was written,
    and is refused when it is read. Under `any` and `not` several forms stay refused: either of them or both, there,
    is not said."""
    held = {form: {form: clause[form]} for form in _held(clause)}
    if len(held) < 2:
        return [clause]
    for key in clause.keys() - held.keys():
        whose = [form for form in BESIDE.get(key, ()) if form in held]
        if len(whose) != 1:
            return [clause]
        held[whose[0]][key] = clause[key]
    return [*held.values()]


def _each(clause: Any, read: Callable[[Any], Any]) -> list[Any]:
    """The `parts` of a clause, each read in the clause's own place, where its error then lies."""
    return [read(part) for part in parts(clause)]


def _flat(clauses: list[list[Any]]) -> list[Any]:
    """The clauses that each one of `all` was read as, in its place, no more than a scope holds."""
    flat = [*chain.from_iterable(clauses)]
    if len(flat) > CLAUSES:
        says = "List should have at most {max_length} items after validation, not {actual_length}"  # as pydantic's
        raise PydanticCustomError("too_long", says, {"max_length": CLAUSES, "actual_length": len(flat)})
    return flat


class Scope(Strict):
    """The chunks that satisfy every clause of `all`; with none, the whole corpus. The items of one clause's list are
    alternatives."""

    all: Annotated[list[Annotated[Clause, WrapValidator(_each)]], Field(max_length=CLAUSES), AfterValidator(_flat)] = []
