"""A scope's grammar and the forms of a reference (07 §7.5; docs/agent/01-toolset-ssd.md §4), one definition for
navigation's requests and for the tools of the agent, whose model writes them. What a scope selects is navigation's
(`ig_navigation.scope`)."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

UUID = "[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}"
DAY = "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$"
REFERENCES, WORDS = 200, 20  # at most in a clause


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
IsoDate = Annotated[str, StringConstraints(pattern=DAY)]
Item = Annotated[str, StringConstraints(min_length=3, max_length=100, pattern=r"^\S+$"), AfterValidator(_item)]
Word = Annotated[str, StringConstraints(min_length=1, max_length=32), AfterValidator(sendable)]
Label = Annotated[str, AfterValidator(sendable)]  # an entity type


class Strict(BaseModel):
    """A request's object: an unknown key is refused, since a misspelt clause would widen the scope."""

    model_config = ConfigDict(extra="forbid")


class In(Strict):
    in_: Annotated[list[Member], Field(alias="in", min_length=1, max_length=REFERENCES)]


class Mentions(Strict):
    mentions: Annotated[list[EntityRef], Field(min_length=1, max_length=REFERENCES)]
    link: Literal["mention", "name", "any"] = "mention"
    within: Literal["document"] | None = None


class Text(Strict):
    text: Annotated[list[Item], Field(min_length=1, max_length=WORDS)]
    within: Literal["document"] | None = None


class DateRange(Strict):
    from_: Annotated[IsoDate | None, Field(alias="from")] = None
    to: IsoDate | None = None


class Dated(Strict):
    dated: DateRange


class Kind(Strict):
    kind: Annotated[list[Word], Field(min_length=1, max_length=WORDS)]


Leaf = In | Mentions | Text


class AnyOf(Strict):
    any_: Annotated[list[Leaf], Field(alias="any", min_length=2, max_length=4)]


class Not(Strict):
    not_: Annotated[Leaf | Kind, Field(alias="not")]


class Scope(Strict):
    all: Annotated[list[Leaf | Dated | Kind | AnyOf | Not], Field(max_length=8)] = []
