"""A session's notes (docs/agent/03): the tool that a model writes them with, the rules of a write, their index, and
what an answer includes of them.

They lie in memory while a turn runs, since one process alone runs a session's turn. What a call changed is `taken` by
the loop, which keeps it with the call's row."""

import datetime as dt
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from itertools import accumulate, count, islice
from typing import Annotated, Any, Literal, get_args

from ig_common.http import ApiError
from ig_common.scope import REFERENCE, Ref, Strict
from pydantic import (
    AfterValidator,
    BeforeValidator,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    WithJsonSchema,
)

from ig_agent import catalogue
from ig_agent.catalogue import Described, Scoped
from ig_agent.ledger import FORMED, UNKNOWN, Checked, Ledger, bracketed
from ig_agent.profile import NOTE
from ig_agent.results import Result, clipped, failed, fitted, spelt
from ig_agent.transcript import (
    Answer,
    Basis,
    Earlier,
    Generated,
    Inclusion,
    NoteType,
    Source,
    StepRef,
    StoredNote,
    ToolStep,
)

PLAN, INDEX, LOG = "plan.md", "index.md", "log.md"
FOLDERS: dict[str, NoteType] = {"findings": "finding", "entities": "entity", "nodes": "node"}  # the type of its notes
ABOUT = {"entity": ("entity:",), "node": ("concept:", "community:")}  # what such a note's `resource` is
MOST = 200  # notes of a session
SCOPE = 2000  # characters of a note's scope, which every view of it shows
PLANNED = "## Found\n\n## Looked, and found nothing\n\n## Left to look at"
LINE = re.compile(r"^(?!#{1,6}\s).*\S", re.MULTILINE)  # of a plan: more than the headings it was made with
INCLUDED = re.compile(r"^[ \t]*\[\[([^\[\]\n]+\.md)\]\][ \t]*$", re.MULTILINE)  # a line that stands for a note
FOOTNOTE = re.compile(r"\^[A-Za-z0-9_-]+")
DEFINED = re.compile(r"^[ \t]*\[\^[^\]\n]+\]:", re.MULTILINE)
NAMED = re.compile(r"(?:\[\[){1,3}([^\[\]\n]+\.md)(?:\]\]){1,3}")  # a note's mark wherever it stands
MARKED = re.compile(rf"{INCLUDED.pattern}|{NAMED.pattern}", re.MULTILINE)
SOURCES = re.compile(r"\[[^\[\]\n]*\]")
WORDLESS = re.compile(r"(?:\d+[.)]\s)?(?:[^\w|]|_)*")  # a list's sign, emphasis, punctuation; a table's cell is not
NO_NOTE = "no note to include"
TOLD = "an earlier answer is not included, write out what you need of it"
ANSWER = re.compile(r"\[?(answers/\d+\.md)\]?")  # an earlier answer by its path, which no list of the reader's has
READ = "findings/read-"  # the notes that the loop writes, by their numbers
Changed = dict[str, StoredNote | None]  # each path's note now, or None where there is none any more


def plain(text: str) -> str:
    if any(ch < " " for ch in text):
        raise ValueError("it is one line")
    return text


def slugged(path: Any) -> Any:
    """A note's path as it is kept, in small letters of any alphabet, a hyphen for what else stands between words."""
    if not isinstance(path, str) or not path:
        return path
    folder, slash, name = unicodedata.normalize("NFC", path).strip().lower().rpartition("/")
    return f"{folder}{slash}{re.sub(r'[\W_]+', '-', name.removesuffix('.md')).strip('-')}.md"


TEXT = WithJsonSchema({"type": "string"})  # what a model is told of a form that its call is held to
Line = Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(plain)]
Text = Annotated[str, StringConstraints(min_length=1), TEXT]
NEW = r"^(plan|(findings|entities|nodes)/[^\W_]+(-[^\W_]+)*)\.md$"
Path = Annotated[str, BeforeValidator(slugged)]
NewPath = Annotated[str, BeforeValidator(slugged), StringConstraints(max_length=100, pattern=NEW), TEXT]
Passed = Annotated[
    int,
    Field(ge=-1, description="So many lines of the note are passed over: `view` goes on after them, `insert` writes"
          " after them, or at the end where it is left out."),
]  # fmt: skip


class Named(Strict):
    id: Annotated[str, StringConstraints(pattern=rf"^[A-Za-z0-9_-]{{1,50}}$|{REFERENCE}"), TEXT]
    resource: Annotated[Ref, TEXT]


Sources = Annotated[
    list[Named],
    Field(max_length=200, description="Only what footnotes, [^id], stand for; [chunk:1203] needs none."),
]


class View(Strict):
    command: Literal["view"]
    path: Annotated[
        Path,
        Field(description="`findings/<name>.md`, `entities/<name>.md` or `nodes/<name>.md`, a name of lower-case words"
              " and hyphens; `plan.md`; to view also `index.md`, as without a path, `log.md`, your last calls, and"
              " `answers/3.md`, what you answered to the third question of this conversation."),
    ] = INDEX  # fmt: skip
    line: Passed = 0


class Create(Strict):
    command: Literal["create"]
    path: NewPath
    title: Line
    content: Annotated[
        Text, Field(description=f"The text: Markdown, at most {NOTE} characters. The index shows its first line.")
    ]
    resource: Annotated[
        Annotated[Ref, TEXT] | None,
        Field(
            description="The reference, not the name, of what the note is about: entity:5512, or a topic's in `nodes`."
        ),
    ] = None
    tags: Annotated[list[Line], Field(max_length=20)] = []
    sources: Sources = []
    scope: Annotated[Scoped | None, Field(description="What a finding's count, or its absence, was counted in.")] = None
    continues: Annotated[Path | None, Field(description="The full note that this one goes on from.")] = None


class Replace(Strict):
    command: Literal["str_replace"]
    path: Path
    old: Annotated[Text, Field(description="Text that stands once in the note.")]
    new: str
    sources: Sources = []


class Insert(Strict):
    command: Literal["insert"]
    path: Path
    content: Text
    line: Passed = -1
    title: Line | None = None  # of a note that it begins, as is
    resource: Annotated[Ref, TEXT] | None = None
    sources: Sources = []


class Delete(Strict):
    command: Literal["delete"]
    path: Path


class Rename(Strict):
    command: Literal["rename"]
    path: Path
    to: NewPath


class Search(Strict):
    command: Literal["search"]
    query: Annotated[Text, Field(description="Words, all of which a note holds.")]


class Deprecate(Strict):
    command: Literal["deprecate"]
    path: Path
    reason: Line
    replaced_by: Path | None = None


Asked = View | Create | Replace | Insert | Delete | Rename | Search | Deprecate
ASKED: TypeAdapter[Asked] = TypeAdapter(Annotated[Asked, Field(discriminator="command")])
DONE = {"create": "created", "str_replace": "changed", "insert": "changed", "delete": "deleted", "rename": "renamed"}
DONE |= {"deprecate": "deprecated"}
DOES = (
    "Your notes, which outlive this conversation: a text you read leaves it, a note stays. A finding cites its sources"
    " in its text, as an answer does, or has the scope it was counted in. A table of many rows is one note: add rows"
    " with `insert`, and when it is full go on in a note that `continues` it. A note that was contradicted is"
    " deprecated, not deleted. The commands: "
)


def tool() -> Described:
    """What the tool does, with what each command takes, and the arguments of all of them as one object, the form that
    a provider takes."""
    said, names, properties, defs = list[str](), list[str](), dict[str, Any](), dict[str, Any]()
    for command in get_args(Asked):
        schema = command.model_json_schema()
        own = schema["properties"]
        names.append(own.pop("command")["const"])
        said.append(f"`{names[-1]}`: {', '.join(key if key in schema['required'] else f'{key}?' for key in own)}")
        for key, one in own.items():  # a default is one command's: it would mislead of the others
            properties.setdefault(key, {name: value for name, value in one.items() if name != "default"})
        defs |= schema.get("$defs", {})
    properties = {"command": {"type": "string", "enum": names}} | properties
    properties["sources"]["items"] = defs.pop("Named")  # the others are a scope's, which another tool may hold
    schema = {"type": "object", "additionalProperties": False, "properties": properties, "required": ["command"]}
    return f"{DOES}{'; '.join(said)}.", schema | {"$defs": defs}


def refused(message: str, code: str = "invalid_arguments") -> ApiError:
    return ApiError(code, message)


def references(part: Any, but: str = "") -> Iterator[str]:
    """Those in a scope, whichever of its clauses hold them, `but` for one."""
    if isinstance(part, dict):
        yield from (ref for key in ("in", "mentions") for ref in part.get(key, []))
        part = [of for key, of in part.items() if key != but]
    for one in part:
        if isinstance(one, dict | list):
            yield from references(one, but)


def line(note: StoredNote) -> str:
    """The note's line of the index."""
    gone = " (deprecated)" if note.status == "deprecated" else ""
    return f"- [{note.title}]({note.path}): {note.description}{gone}"


def shown(note: StoredNote, body: str) -> dict[str, Any]:
    """A note as its model reads it, with so much of its `body` and what the footnotes there stand for."""
    fields = note.model_dump(exclude_none=True, include={"path", "title", "status", "resource", "scope", "continues"})
    named = {*FOOTNOTE.findall(body)}
    marks = {mark: ref for mark, ref in footnotes(note).items() if mark in named}
    return fields | ({"footnotes": marks} if marks else {}) | {"content": body}


def footnotes(note: StoredNote) -> dict[str, str]:
    """What a footnote's mark in the body may stand for."""
    return {f"^{one.id}": one.resource for one in note.sources}


def cited(note: StoredNote) -> str:
    """The note's body with every source cited by its reference, each of which is among the note's `sources`."""
    own = Ledger(StepRef(ref=one.resource, read=True, title=one.title, document=None) for one in note.sources)
    return own.checked(bracketed(note.body, own.fault), footnotes(note)).text


def whole(text: str, copies: list[Inclusion]) -> str:
    """An answer's text with the copies in the place of the marks that they stand for."""
    bodies = dict.fromkeys((one.under for one in copies), "")
    for one in copies:
        bodies[one.under] += f"\n\n{one.body}\n\n"
    return INCLUDED.sub(lambda mark: bodies.get(mark[1], mark[0]), text)


def entry(step: ToolStep) -> str:
    """A call's line of the log: when, what it asked, less what it wrote, and what it came to. The call is set as code,
    so that a model that tells of it by this line writes none."""
    given = {key: one for key, one in step.input.items() if step.tool != "notes" or key in ("command", "path")}
    came = ", ".join(f"{count} {name}" for name, count in step.counts.items())
    outcome = clipped(f"{step.error.code}, {step.error.message}", 200) if step.error else came or step.outcome
    return f"- {step.at:%Y-%m-%d %H:%M:%S} `{step.tool} {clipped(spelt(given), 400)}`: {outcome}"  # a scope whole


def begun(asked: Insert) -> Create:
    """A row added to a note that is not there begins it, as it would a file."""
    name = asked.path.rpartition("/")[2].removesuffix(".md").replace("-", " ")
    given = asked.model_dump(exclude={"command", "line"}) | {"title": asked.title or name}
    return Create.model_validate({"command": "create"} | given)


def gist(note: StoredNote) -> str:
    """What the index says of a note: its first line of words, less its marks, or its title where the note opens with a
    heading or a table."""
    first = next((row for row in note.body.split("\n") if re.search(r"\w", row)), "").lstrip("-*>• \t")
    return note.title if first[:1] in "#|" else clipped(re.sub(rf"\s*{SOURCES.pattern}", "", first), 200)


def told(answer: Answer) -> str:
    """An answer's text for a later turn: a note that it included as its mark, with the note's title."""
    titles = {one.path: one.title for one in answer.inclusions}
    return INCLUDED.sub(lambda mark: f"{mark[0]} ({titles.get(mark[1], 'a note')})", answer.text)


def sound(note: StoredNote, ledger: Ledger) -> StoredNote:
    """The note as it is kept, each reference that its body cites among its sources, or the rule it breaks (03 §6)."""
    body = note.body.rstrip("\n")  # so that a row added at the end is the next line
    if not body:
        raise refused("a note has a text")
    if DEFINED.search(body):
        raise refused("what a footnote stands for is defined in `sources`, not in the text")
    own = [one for one in note.sources if not FORMED.search(one.id)]  # a reference in a mark stands for itself
    names = {f"^{one.id}": one.resource for one in own}
    if len(names) < len(own):
        raise refused("each of a note's sources has an id of its own")
    found = ledger.checked(bracketed(body, ledger.fault), names)
    others = [*names.values(), *filter(None, [note.resource])]
    failed = [*found.failed, *((ref, why) for ref in others if (why := ledger.fault(ref)))]
    failed += [(ref, UNKNOWN) for ref in references(note.scope or {}) if ref not in ledger.given]
    if failed:
        raise refused(f"{replace(found, failed=failed).faults()}. Read a text before you cite it", "unread")
    if note.type == "finding" and not found.cited and not note.scope:
        why = "a finding cites a source in its text, [chunk:1203], or has the `scope` it was counted in"
        raise refused(why, "unsourced")
    if (about := ABOUT.get(note.type)) and not (note.resource or "").startswith(about):
        raise refused(f"a note there is about one thing: its `resource` begins with {' or '.join(about)}")
    if len(body) > NOTE and note.status != "deprecated":
        raise refused(f"a note holds {NOTE} characters: go on in a new note with `continues`: {note.path}", "too_long")
    if note.scope and len(spelt(note.scope)) > SCOPE:
        raise refused(f"a note keeps a scope of {SCOPE} characters: name fewer references", "too_long")
    for ref in found.cited:
        if ref not in names.values():
            names[f"^{ref}"] = ref  # its id is the reference
    sources = [Source(id=name[1:], resource=ref, title=ledger.given[ref].title) for name, ref in names.items()]
    says = {} if note.type == "plan" else {"description": gist(note)}  # the plan's is the question
    return note.model_copy(update={"body": body, "sources": sources, "updated_at": dt.datetime.now(dt.UTC)} | says)


def unrepeated(text: str) -> str:
    """A `text` less the rounds of a model that writes again what it wrote. A title or a line may stand in it twice; a
    block that stood before, after another that did, is of a round."""
    blocks = text.split("\n\n")
    again = [block in blocks[:n] for n, block in enumerate(blocks)]
    return "\n\n".join(
        block for block, one, last in zip(blocks, again, [False, *again], strict=False) if not (one and last)
    )


class Workspace:
    def __init__(
        self, kept: Iterable[StoredNote], by: str, earlier: Iterable[Earlier] = (), keeps_plan: bool = True
    ) -> None:
        self.notes = {note.path: note for note in kept}
        self.keeps_plan = keeps_plan  # whether the model is asked to, and so is shown one without a line
        self.by = by  # who writes them now: `agent:` and its profile
        self.answers = dict[str, StoredNote]()  # what the session's turns answered, by their numbers: only read
        for n, turn in enumerate(earlier, 1):
            if turn.answer:
                asked, path = clipped(" ".join(turn.question.split()), 200), f"answers/{n}.md"
                of = [Source(id=one.ref, resource=one.ref, title=one.title) for one in turn.answer.citations]
                body = whole(turn.answer.text, turn.answer.inclusions)
                note = self._new(path, "finding", title=asked, description="", body=body, sources=of)
                self.answers[path] = note.model_copy(update={"description": gist(note), "status": "stable"})
        self.wrote, self.opened = dict[str, None](), dict[str, None]()  # in this turn, the last one last
        self.read = dict[str, None]()  # the chunks that this turn's contexts read before they were left, noted down
        self.changed: Changed = {}

    def at(self, path: str) -> StoredNote | None:
        """The note or the earlier answer of that path."""
        return self.notes.get(path) or self.answers.get(path)

    def taken(self) -> Changed:
        """What changed since the last call."""
        changed, self.changed = self.changed, {}
        return changed

    def planned(self, question: str) -> None:
        """The session's plan, made with its first question."""
        if PLAN not in self.notes:
            title, asked = "Plan", clipped(" ".join(question.split()), 200)
            self._put(None, self._new(PLAN, "plan", title=title, description=asked, body=PLANNED))

    def plan(self) -> str:
        """The plan as a context and the index show it: one without a line only where the model is asked to keep it."""
        body = self.notes[PLAN].body
        return body if self.keeps_plan or LINE.search(body) else ""

    def basis(self) -> Basis | None:
        """The newest that a note was written on."""
        written = [note.basis for note in self.notes.values() if note.basis]
        return max(written, key=lambda one: one.epoch or 0, default=None)

    def in_order(self) -> list[StoredNote]:
        return sorted(self.notes.values(), key=lambda note: (note.path != PLAN, note.generated.at, note.path))

    def listed(self) -> list[StoredNote]:
        """The notes that the model is told of."""
        return [note for note in self.in_order() if note.path != PLAN or self.plan()]

    def index(self, most: int | None = None) -> str:
        """A line for each note under its folder, the newest last, and for each earlier answer. Within `most` characters
        the newest notes that fit, and the number of the older ones by folder; a context lists the answers apart."""
        notes = self.listed()
        ends = accumulate(len(line(note)) + 1 for note in reversed(notes))
        fit = len(notes) if most is None else sum(end <= most - 120 for end in ends)  # 120 for the lines around them
        old, new = notes[: len(notes) - fit], notes[len(notes) - fit :]
        rows = [line(note) for note in new if note.path == PLAN]
        for folder, kind in FOLDERS.items():
            if of := [line(note) for note in new if note.type == kind]:
                rows += [f"## {folder}", *of]
        if older := [f"{n} in {folder}" for folder, kind in FOLDERS.items() if (n := sum(o.type == kind for o in old))]:
            rows.append(f"Older: {', '.join(older)}.")
        if most is None and self.answers:
            rows += ["## answers", *map(line, self.answers.values())]
        return "\n".join(rows)

    def at_hand(self, most: int, oldest: bool = False) -> str:
        """The notes that the turn wrote, the last one first or the `oldest`, and after them those it opened: whole, as
        many as `most` characters hold, and then the names of the others."""
        rows, left, room = list[str](), list[str](), most - 500
        for path in dict.fromkeys([*(self.wrote if oldest else reversed(self.wrote)), *reversed(self.opened)]):
            if path == PLAN or not (note := self.at(path)):
                continue
            text = spelt(shown(note, note.body))
            if len(text) < room:
                room -= len(text) + 1
                rows.append(text)
            else:
                left.append(path)
        return clipped("\n".join([*rows, *([f"Not shown: {', '.join(left)}"] if left else [])]), most)

    def gathered(
        self, question: str, text: str, read: list[str], ledger: Ledger, most: int
    ) -> Iterator[dict[str, Any]]:
        """The calls that keep a `text` of findings, written from the chunks `read`: without the marks that do not hold,
        which a line that has no other says, less the rounds of a model that repeats what it wrote, and in as many
        notes of `most` characters as it takes, each going on from the one before. One that cites nothing says what
        those chunks do not hold, and has them as its scope. Where the session has no room for all of them, as many such
        notes that no answer used give way, the oldest first; where there are not so many, nothing is kept or lost."""
        parts, most = [""], min(max(most, 1000), NOTE)
        for line_of in bracketed(unrepeated(text), ledger.fault).split("\n"):
            found = ledger.checked(line_of)
            lost = " (no source holds)" if found.failed and not found.cited else ""
            row = f"{clipped(found.text, most - 1 - len(lost))}{lost}"
            if len(parts[-1]) + len(row) >= most:
                parts.append("")
            parts[-1] += f"{row}\n"
        parts = [*filter(str.strip, parts)]
        own = [one for one in self.notes.values() if one.path.startswith(READ) and one.path not in self.wrote]
        spare = sorted((one for one in own if one.status == "draft"), key=lambda one: one.updated_at)
        lack = max(0, len(self.notes) + len(parts) - MOST)
        if lack > len(spare):
            return
        free = (path for n in count(1) if (path := f"{READ}{n}.md") not in self.notes)
        paths = [*islice(free, len(parts))]
        for one in spare[:lack]:
            yield {"command": "delete", "path": one.path}
        asked = re.sub(r"[\x00-\x20]+", " ", question).strip()
        given = {"command": "create", "title": clipped(f"Read for: {asked}", 100)}
        before = dict[str, Any]()
        for part, path in zip(parts, paths, strict=True):
            within = {} if ledger.checked(part).cited or not read else {"scope": {"all": [{"in": read[:100]}]}}
            yield given | {"path": path, "content": part.strip("\n")} | within | before
            before = {"continues": path}

    # What an answer has of them.

    def _included(self, path: str) -> list[StoredNote]:
        """The note that a mark stands for, and after it those that continue it; none where the mark fails."""
        note = self.notes.get(path)
        after = {one.continues: one for one in self.notes.values() if one.continues}
        if note is None or note.type == "plan":
            return []
        chain = [note]
        while note := after.get(chain[-1].path):
            chain.append(note)
        return [one for one in chain if one.status != "deprecated"]

    def _apart(self, line: str) -> str:
        """A line that says nothing beside its marks of notes: each on a line of its own, its sources on the next."""
        paths, rest = NAMED.findall(line), NAMED.sub("", line).lstrip()
        if not (paths and all(map(self._included, paths)) and WORDLESS.fullmatch(SOURCES.sub("", rest))):
            return line
        sources = " ".join(SOURCES.findall(rest))
        return "\n".join([*(f"[[{path}]]" for path in paths), *([sources] if sources else [])])

    def checked(self, text: str, ledger: Ledger) -> tuple[Checked, list[Inclusion]]:
        """An answer's `text` by the ledger's rule, and what its marks of notes stand for now. That of a note that
        cannot be included fails; one that shares its line with words names a note there, by its path, and does not
        include it. Each note is copied once, under the first mark that reaches it, and a mark left with none goes. An
        earlier answer is named by its question, and never included: it would hold all of those that it included."""
        found, copies, missing = ledger.checked(text), dict[str, Inclusion](), list[tuple[str, str]]()

        def kept(mark: re.Match[str]) -> str:
            if path := mark[2]:
                return path if self.at(path) else mark[0]
            notes = self._included(path := mark[1])
            if not notes:
                missing.append((path, TOLD if path in self.answers else NO_NOTE))
                return ""
            new = [note for note in notes if note.path not in copies]
            for note in new:
                copies[note.path] = Inclusion(path=note.path, under=path, title=note.title, body=cited(note))
            return mark[0] if new else ""

        def asked(name: re.Match[str]) -> str:
            return f'"{one.title}"' if (one := self.answers.get(name[1])) else name[0]

        said = ANSWER.sub(asked, MARKED.sub(kept, "\n".join(map(self._apart, found.text.split("\n")))))
        return replace(found, text=said, failed=[*found.failed, *missing]), [*copies.values()]

    def used(self, refs: set[str], copies: list[Inclusion]) -> list[str]:
        """The notes that an answer used: those it included, and those written or opened in its turn that rest on a
        source it cites. A draft among them becomes stable."""
        near = [path for path in {**self.wrote, **self.opened} if path in self.notes and path != PLAN]
        near = [path for path in near if self.notes[path].status != "deprecated"]
        near = [path for path in near if refs & {one.resource for one in self.notes[path].sources}]
        used = [*dict.fromkeys([*(copy.path for copy in copies), *near])]
        for path in used:
            if (note := self.notes[path]).status == "draft":
                self.notes[path] = self.changed[path] = note.model_copy(update={"status": "stable"})
        return used

    # The tool.

    def run(
        self,
        arguments: dict[str, Any],
        ledger: Ledger,
        basis: Basis | None,
        log: Callable[[], Iterable[ToolStep]],
        bound: int,
    ) -> Result:
        """A call of the tool: its result, or its refusal as one, within `bound` characters. The plan is there from the
        first question, so one that is created with nothing in it is shown."""
        said = {key: value for key, value in arguments.items() if value is not None and key != "title"}
        if said == {"command": "create", "path": PLAN}:
            arguments = {"command": "view", "path": PLAN}
        try:
            asked = ASKED.validate_python(catalogue.mended(ASKED.validate_python, arguments))
            if isinstance(asked, Search):
                return self._search(asked.query, bound)
            if isinstance(asked, View):
                return self._view(asked, log, bound)
            if asked.path in self.answers:
                raise refused("an earlier answer is only read: write what changes in a note")
            if isinstance(asked, Insert) and asked.path not in self.notes:
                asked = begun(asked)
            was = None if isinstance(asked, Create) else self._note(asked.path)
            now = self._after(asked, was, basis)
            now = now and sound(now, ledger)
        except ValidationError as error:
            return failed("invalid_arguments", catalogue.told(error), bound)
        except ApiError as error:
            return failed(error.code, error.message, bound)
        self._put(was, now)
        done = {"path": asked.path, "done": DONE[asked.command]}
        if now is None:
            return Result(spelt(done))
        counts = {"chars": len(now.body), "sources": len(now.sources)}
        return Result(spelt(done | {"path": now.path, "index": clipped(line(now), bound // 2 - 150)}), counts)

    def _note(self, path: str) -> StoredNote:
        if (note := self.notes.get(path)) is None:
            raise refused(f"no note {clipped(path, 100)}", "not_found")
        return note

    def _new(self, path: str, kind: NoteType, **fields: Any) -> StoredNote:
        now = dt.datetime.now(dt.UTC)
        made = Generated(by=self.by, at=now)
        return StoredNote(path=path, type=kind, status="draft", updated_at=now, generated=made, **fields)

    def _put(self, was: StoredNote | None, now: StoredNote | None) -> None:
        """`now` in the place of `was`. A note that continued one which is gone from its path continues what is in its
        place, or what that one continued."""
        if was and (now is None or now.path != was.path):
            for of in (self.notes, self.wrote, self.opened):
                of.pop(was.path, None)
            self.changed[was.path] = None
            for after in [one for one in self.notes.values() if one.continues == was.path]:
                moved = after.model_copy(update={"continues": now.path if now else was.continues})
                self.notes[after.path] = self.changed[after.path] = moved
        if now:
            self.notes[now.path] = self.changed[now.path] = now
            self.wrote.pop(now.path, None)
            self.wrote[now.path] = None

    def _after(self, asked: Asked, was: StoredNote | None, basis: Basis | None) -> StoredNote | None:
        """The note as a command that writes leaves it, before it is held to the rules; None where it is deleted."""
        if isinstance(asked, Create):
            if asked.path == PLAN:  # it is there from the first question, and a model writes it as any other
                return self._changed(self._note(PLAN), asked.content, asked.sources, basis)
            return self._created(asked, basis)
        assert was
        if was.status == "deprecated" and not isinstance(asked, Rename | Delete):
            raise refused(f"{was.path} is deprecated: write into another note", "conflict")
        if isinstance(asked, Replace):
            if (times := was.body.count(asked.old)) != 1:
                raise refused(f"`old` stands {times} times in the note, and it is to stand there once")
            return self._changed(was, was.body.replace(asked.old, asked.new), asked.sources, basis)
        if isinstance(asked, Insert):
            if f"\n{asked.content.strip()}\n" in f"\n{was.body}\n":
                raise refused("this text is in the note already: write what is not, or go on", "conflict")
            rows = was.body.split("\n")
            if asked.line > len(rows):
                raise refused(f"the note has {len(rows)} lines")
            at = len(rows) if asked.line < 0 else asked.line
            text = "\n".join([*rows[:at], asked.content.removesuffix("\n"), *rows[at:]])
            return self._changed(was, text, asked.sources, basis)
        if was.path == PLAN:
            raise refused(f"{PLAN} stays: change its text")
        if isinstance(asked, Rename):
            self._free(asked.to)
            if asked.to.partition("/")[0] != was.path.partition("/")[0]:
                raise refused("a note stays in its folder")
            return was.model_copy(update={"path": asked.to})
        if isinstance(asked, Deprecate):
            if asked.replaced_by == was.path:
                raise refused("a note is replaced by another")
            by = f" Replaced by {self._note(asked.replaced_by).path}." if asked.replaced_by else ""
            body = f"{was.body}\n\nDeprecated: {asked.reason}{by}"
            return was.model_copy(update={"body": body, "status": "deprecated"})
        return None

    def _free(self, path: str) -> None:
        if path in self.notes:
            raise refused(f"{path} is there already: `insert` adds to it, `str_replace` changes it", "conflict")

    def _created(self, asked: Create, basis: Basis | None) -> StoredNote:
        self._free(asked.path)
        if len(self.notes) >= MOST:
            raise refused(f"a session has {MOST} notes at the most", "conflict")
        folder = asked.path.partition("/")[0]
        if asked.continues:
            if self._note(asked.continues).path.partition("/")[0] != folder:
                raise refused("a note continues one of its own folder")
            if other := next((one.path for one in self.notes.values() if one.continues == asked.continues), None):
                raise refused(f"{other} continues it already: continue that one", "conflict")
        fields = asked.model_dump(by_alias=True, exclude_none=True, exclude={"command", "path", "content", "continues"})
        fields |= {"body": asked.content, "description": asked.title, "continues": asked.continues or None}
        return self._new(asked.path, FOLDERS[folder], basis=basis, **fields)

    def _changed(self, was: StoredNote, body: str, more: list[Named], basis: Basis | None) -> StoredNote:
        added = [Source(id=one.id, resource=one.resource) for one in more]
        known = {(one.id, one.resource): one for one in [*was.sources, *added]}
        return was.model_copy(update={"body": body, "sources": [*known.values()], "basis": basis or was.basis})

    def _search(self, query: str, bound: int) -> Result:
        words, found = query.casefold().split(), list[dict[str, Any]]()
        for note in [*self.listed(), *self.answers.values()]:
            rows = [note.title, note.description, *note.tags, *note.body.split("\n")]
            if all(word in "\n".join(rows).casefold() for word in words):
                first = next((row for row in rows if any(word in row.casefold() for word in words)), note.title)
                found.append({"path": note.path, "title": note.title, "line": clipped(first, 200)})
        content, fit = fitted({}, "notes", found, bound)
        return Result(content, {"notes": fit})

    def _view(self, asked: View, log: Callable[[], Iterable[ToolStep]], bound: int) -> Result:
        """A file after so many of its lines, as many whole ones as fit; one that alone is too long is cut."""
        if note := None if asked.path in (INDEX, LOG) else self.at(asked.path) or self._note(asked.path):
            text = note.body
        else:
            text = self.index() if asked.path == INDEX else "\n".join(map(entry, log()))
        lines, start = text.split("\n"), max(0, asked.line)
        if start >= len(lines):
            raise refused(f"it has {len(lines)} lines")

        def told(body: str, end: int) -> str:
            head = shown(note, body) if note else {"path": asked.path, "content": body}
            return spelt(({"next": end} if end < len(lines) else {}) | head)

        whole = (told("\n".join(lines[start:end]), end) for end in range(len(lines), start, -1))
        if (content := next((one for one in whole if len(one) <= bound), None)) is None:
            widths = [len(spelt(char)) - 2 for char in lines[start]]  # as JSON writes them
            room = sum(widths) + bound - len(told(lines[start], start + 1))
            if not (kept := sum(end < room for end in accumulate(widths))):
                raise refused("what stands around the note's text passes this call's room: call it alone", "too_large")
            content = told(f"{lines[start][:kept]}…", start + 1)
        if note:
            self.opened.pop(note.path, None)
            self.opened[note.path] = None
        return Result(content, {"lines": len(lines)})
