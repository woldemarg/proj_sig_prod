"""The agent's loop (docs/agent/04 §7) as a graph of LangGraph, a node per state of it (docs/agent/07 §1): the model is
asked, its calls are run, their results go back, until it answers or a budget ends.

What the model is sent grows and is never edited: a node returns what it appends, and only `opened` begins a history
anew. Each row of the transcript goes to the turn's store, which refuses it once the turn no longer runs, and then into
the graph's stream. ponytail: no saver of the library, so a turn does not outlive its process (RQ-8)."""

import json
import operator
import re
import time
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from difflib import get_close_matches
from functools import cached_property
from itertools import count
from typing import Annotated, Any, Literal, NamedTuple, Protocol, TypedDict

from ig_common.http import ApiError
from ig_common.worker import JobFailed
from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite

from ig_agent import catalogue, prompt, workspace
from ig_agent.ledger import Checked, Ledger, bracketed
from ig_agent.navigation import Navigation, Reader
from ig_agent.opening import LAST, TITLED, Earlier, closing, first, opening
from ig_agent.profile import QUESTION, REPAIR, Limits, Profile
from ig_agent.results import LEAST, Result, clipped, failed
from ig_agent.transcript import (
    Answer,
    Basis,
    Inclusion,
    MarkStep,
    StepRef,
    StoredNote,
    ToolStep,
    TurnDelta,
    Usage,
    WordsStep,
)

Message = dict[str, Any]
Step = WordsStep | ToolStep | MarkStep
KEPT = 2  # of `budget.steps`, the calls that a turn keeps for its end: the reply that writes the notes, and the answer
BETWEEN = re.compile(r"[][(),;]")  # what stands around references where one text names several, or is a citation
ALIKE = 0.95  # of a document's reference: one or two digits of its id may be copied wrong
LATE = 60.0  # seconds in which a call after the turn's time, as an answer's is, may be tried again
OWN = 600  # of the characters of a step's results, those kept for the loop's own lines
WORDS = 200  # characters of a context's first message beside its parts: what is said around the question, and last
FRAME = 120  # characters around a result's content: its role, the id of its call
LISTED = 6  # passages that a call made twice is told to read
NEAREST = 20  # passages that a turn opens with, as many as fit: what the plain retrieval that it is held against reads
LOGGED = 200  # calls that `log.md` shows
NOT_RUN = Result('{"error":{"code":"not_run"}}', error={"code": "not_run", "message": "the call was not run"})
clock = time.monotonic


class Chat(Protocol):
    """The gateway: its answer to a request, tried until a `clock`, whose text `piece` has as it comes."""

    def __call__(
        self, body: dict[str, Any], until: float, piece: Callable[[dict[str, Any]], None]
    ) -> dict[str, Any]: ...


class Store(Protocol):
    """Where a running turn and its session's notes are kept, and what the session holds so far. A write raises, and
    keeps nothing, once the turn no longer runs."""

    def look(self) -> None: ...  # raises too: asked before a call begins

    def put(self, steps: list[Step], usage: Usage, basis: Basis | None, notes: workspace.Changed) -> None: ...

    def answered(self, answer: Answer, notes: workspace.Changed) -> None: ...

    def refs(self) -> list[StepRef]: ...  # what the tools gave, in order

    def notes(self) -> list[StoredNote]: ...

    def log(self, most: int) -> list[ToolStep]: ...  # the last calls, the last one first

    def earlier(self) -> list[Earlier]: ...  # the turns before this one, the last one first


class Had(NamedTuple):
    """What a context holds of a tool over the graph: the call as the model wrote it, or none of the loop's own."""

    call: tuple[str, str] | None
    result: Result


class State(TypedDict):
    history: Annotated[list[Message], operator.add]
    had: Annotated[list[Had], operator.add]  # what stands in the history of the graph's tools
    size: int  # tokens of the next request, estimated: the last as the gateway counted, and what was appended since
    cap: int  # `max_tokens` of the next request
    reply: Message  # the last one, with its `finish_reason`
    missed: bool  # the reply before the last was no answer
    last: Literal["", "handoff", "budget"]  # why the next reply is to write the notes
    card: Result  # the top of the map, which each context opens with
    failed: tuple[Checked, list[Inclusion]] | None  # the answer whose marks failed, while it is repaired
    noticed: frozenset[str]  # the budgets whose coming end the model was told of
    usage: Usage
    basis: Basis | None


def shared(limits: Limits, calls: int) -> tuple[int, int]:
    """Of so many calls of a reply, how many the step's bound holds, and the characters of each one's result: `LEAST` at
    the least, while one that is not run takes its refusal. No call is held, and fewer than none, where there is no room
    for as many refusals (§7.6)."""
    room, refusal = limits.step_chars - OWN - calls * FRAME, len(NOT_RUN.content)
    held = min(calls, (room - calls * refusal) // (LEAST - refusal))
    return held, (room - (calls - held) * refusal) // max(1, held)


@dataclass
class Turn:
    """What a turn runs with, the same for each of its nodes."""

    question: str
    corpus: str
    reader: Reader
    name: str  # the profile's id
    profile: Profile
    window: int  # tokens that the route's model holds
    most: int  # tokens of a reply that the route allows
    ask: Chat
    navigation: Navigation
    store: Store
    began: float = field(default_factory=lambda: clock())
    seq: Iterator[int] = field(default_factory=count)

    def __post_init__(self) -> None:
        self.system, self.tools = system(self.profile), offered(self.profile)

    @cached_property
    def notes(self) -> workspace.Workspace:
        """The session's, read once: no other turn of the session runs, and nobody else writes them."""
        return workspace.Workspace(self.store.notes(), f"agent:{self.name}")

    def tokens(self, characters: int) -> int:
        """What so many characters are estimated at: not fewer than they take (§7.4)."""
        return round(characters / self.profile.context.chars_per_token)

    def held(self, calls: int) -> int:
        return shared(self.profile.limits, calls)[0]

    @property
    def ends(self) -> float:
        return self.began + self.profile.budget.seconds

    def left(self, usage: Usage) -> dict[str, int]:
        budget = self.profile.budget
        return {
            "steps": budget.steps - usage.calls,
            "seconds": round(self.ends - clock()),
            "tokens": budget.tokens - usage.prompt_tokens - usage.completion_tokens,
        }

    def over(self, usage: Usage) -> str | None:
        """The budget that has ended, if one has: of the steps, two are kept for the turn's end (§7.3)."""
        kept = {"steps": KEPT}
        return next((name for name, left in self.left(usage).items() if left <= kept.get(name, 0)), None)

    def near(self, usage: Usage) -> set[str]:
        """The budgets of which the share that the model is told at is spent."""
        budget = self.profile.budget
        all_of = {name: getattr(budget, name) for name in ("steps", "seconds", "tokens")}
        return {n for n, left in self.left(usage).items() if all_of[n] - left >= all_of[n] * budget.notice}

    def mark(self, usage: Usage, code: str, details: dict[str, Any]) -> MarkStep:
        return MarkStep.model_validate({"seq": next(self.seq), "call": usage.calls, "code": code, "details": details})


def offered(profile: Profile) -> list[dict[str, Any]]:
    return catalogue.definitions(profile.tools, {"notes": workspace.tool()})


def system(profile: Profile) -> str:
    return prompt.system(profile.prompt.version, profile.tools)


def fixed(profile: Profile) -> int:
    """The characters of the tools and the system text, the same first bytes of every request, and of the loop's own
    words in the first message of a context."""
    tools = json.dumps(offered(profile), ensure_ascii=False)
    return len(system(profile)) + len(tools) + WORDS


def answers(reply: Message) -> bool:
    return bool(reply["finish_reason"] == "stop" and reply["content"].strip())


def nothing(reply: Message) -> bool:
    """Whether the reply neither answers nor calls."""
    return not answers(reply) and not reply.get("tool_calls")


def why(reply: Message) -> str:
    """Why a reply is nothing: the cap cut it, it calls for more than a step can answer, or it is empty."""
    return {"length": "cut", "crowded": "crowded"}.get(reply["finish_reason"], "empty")


def counted(usage: Usage, told: dict[str, Any]) -> Usage:
    """`usage` with a call of the model, as the gateway answered it."""
    took = told["usage"]
    return Usage(
        model=told["model"],
        calls=usage.calls + 1,
        prompt_tokens=usage.prompt_tokens + took["prompt_tokens"],
        cached_prompt_tokens=usage.cached_prompt_tokens + (took.get("cached_prompt_tokens") or 0),
        completion_tokens=usage.completion_tokens + took["completion_tokens"],
    )


def keep(runtime: Runtime[Turn], usage: Usage, basis: Basis | None, *steps: Step) -> None:
    turn = runtime.context
    turn.store.put([*steps], usage, basis, turn.notes.taken())
    for step in steps:
        runtime.stream_writer(step)


def shown(runtime: Runtime[Turn], state: State, body: dict[str, Any], until: float) -> dict[str, Any]:
    """The gateway's answer to `body`, its text streamed as it comes. The gateway's client tries again, before `until`,
    until some of it was shown. One that breaks off after that is taken back and asked for once more, which is no other
    call."""
    turn, usage, began = runtime.context, state["usage"], False
    call = usage.model_copy(update={"calls": usage.calls + 1})

    def piece(delta: dict[str, Any]) -> None:
        nonlocal began
        began = True
        for kind, text in (("think", delta.get("reasoning")), ("say", delta.get("content"))):
            if text:
                runtime.stream_writer(TurnDelta.model_validate({"call": call.calls, "kind": kind, "text": text}))

    try:
        return turn.ask(body, until, piece)
    except JobFailed as failure:
        if not began or not failure.retryable:
            raise
    keep(runtime, usage, state["basis"], turn.mark(call, "again", {"reason": "broken"}))
    return turn.ask(body, until, piece)


def asked(
    runtime: Runtime[Turn], state: State, history: list[Message], choice: str, cap: int, until: float | None = None
) -> dict[str, Any]:
    """The model's reply to `history`, as a change of the state. Its words are kept as rows, its reasoning and what
    stands beside its calls. Those of a reply that is nothing are not, and one whose calls cannot each have a result is
    nothing. What may pass is tried again while the turn has time, or before `until`."""
    turn, usage = runtime.context, state["usage"]
    messages = [{"role": "system", "content": turn.system}, *history]
    body = {"model": turn.profile.route, "messages": messages, "max_tokens": cap}
    if choice == "auto" or any(one.get("tool_calls") for one in history):  # a history of calls needs its tools
        body |= {"tools": turn.tools, "tool_choice": choice}
    told = shown(runtime, state, body, until or max(turn.ends, clock() + LATE))
    [first], took = told["choices"], told["usage"]
    if not took["prompt_tokens"]:  # a turn is bounded by what the gateway counts
        raise ApiError("upstream_error", "the server of the route's model counts no tokens", retryable=False)
    reply = first["message"] | {"finish_reason": first["finish_reason"]}
    if turn.held(len(reply.get("tool_calls") or [])) < 0:
        reply = {"role": "assistant", "content": "", "finish_reason": "crowded"}
    usage = counted(usage, told)
    words = {"think": reply.get("reasoning"), "say": reply["content"] if reply.get("tool_calls") else None}
    rows = [
        WordsStep.model_validate({"seq": next(turn.seq), "call": usage.calls, "kind": kind, "text": text})
        for kind, text in words.items()
        if text and text.strip() and not nothing(reply)
    ]
    keep(runtime, usage, state["basis"], *rows)
    grown = 0 if nothing(reply) else took["completion_tokens"]  # a reply that is nothing is not in the next request
    return {"reply": reply, "usage": usage, "size": took["prompt_tokens"] + grown}


def longer(turn: Turn, size: int, kept: int) -> int:
    """`max_tokens` for the repeat of a reply that the cap cut: what the route allows, as far as `size` tokens of a
    request and `kept` for what comes after it leave room in the window (§6.3)."""
    return max(turn.profile.limits.output_tokens, min(turn.most, turn.window - size - kept))


def back(reply: Message) -> Message:
    """A reply as it goes back: as it came, but for the reasoning, which is a reader's."""
    return {key: reply[key] for key in ("role", "content", "tool_calls", "replay") if reply.get(key) is not None}


def final(runtime: Runtime[Turn], state: State, history: list[Message], cap: int, kept: int) -> dict[str, Any]:
    """The change after a request in which no tool can be called, as `history` says at its end. Where its reply is no
    answer it goes once more, after a cut one with a higher `cap`, which leaves `kept` tokens of the window. Without
    tools the gateway refuses a reply that holds no text, as it does one that the model declined: the second such ends
    the turn."""
    turn, usage, reason = runtime.context, state["usage"], "empty"
    try:
        change = asked(runtime, state, history, "none", cap)
        if answers(change["reply"]):
            return change
        usage, reason = change["usage"], why(change["reply"])
        cap = longer(turn, change["size"], kept) if reason == "cut" else cap
    except JobFailed as failure:
        if failure.code != "content_rejected":
            raise
    keep(runtime, usage, state["basis"], turn.mark(usage, "again", {"reason": reason}))
    return asked(runtime, state | {"usage": usage}, history, "none", cap)


def parsed(call: Message) -> dict[str, Any] | None:
    """A call's arguments as they are kept, or None where they are no JSON object that can be."""
    given = catalogue.meaning(call["function"]["arguments"])
    return given if isinstance(given, dict) else None


def begun(turn: Turn, reply: Message, number: int) -> list[ToolStep]:
    return [
        ToolStep(seq=next(turn.seq), call=number, tool=call["function"]["name"], input=parsed(call) or {})
        for call in reply.get("tool_calls") or []
    ]


def ended(step: ToolStep, result: Result, took: int = 0) -> ToolStep:
    told = {"error": result.error, "counts": result.counts, "refs": result.refs, "result_chars": len(result.content)}
    outcome = "error" if result.error else "ok"
    return ToolStep.model_validate(step.model_dump() | told | {"outcome": outcome, "duration_ms": took})


def of_notes(call: Message) -> bool:
    return bool(call["function"]["name"] == "notes")


def meant(ref: Any, known: Collection[str]) -> Any:
    """The reference that a document's is, where its id was copied with a digit or two wrong: no other is so near. One
    with a number is too short to be told so."""
    if not isinstance(ref, str) or ref in known:
        return ref
    return next(iter(get_close_matches(ref, known, 1, ALIKE)), ref)


def grounded(turn: Turn, given: dict[str, Any], had: Collection[str]) -> tuple[dict[str, Any], list[str]]:
    """What a reading asks for, less the references that no result of the session gave and the question does not name,
    and those. A model may make them up, and in one corpus they stand for nothing, in another for any passage. Beside a
    scope those that the context `had` go too: the scope is what is left to read. One without a clause holds the whole
    corpus, which nobody means who names what to read."""
    given = catalogue.mended(catalogue.Read.model_validate, given)  # so that each reference is seen as one
    if not isinstance(refs := given.get("refs"), list):
        return given, []
    if refs and given.get("scope") == {"all": []}:
        given = {key: value for key, value in given.items() if key != "scope"}
    refs = [ref for one in refs for ref in (BETWEEN.sub(" ", one).split() if isinstance(one, str) else []) or [one]]
    known = {*Ledger(turn.store.refs()).given, *re.findall(r"\w+:[\w-]+", turn.question)}
    known -= {*had} if given.get("scope") else set()
    refs = [meant(ref, known) for ref in refs]
    lost = [ref for ref in refs if isinstance(ref, str) and ref not in known]
    kept = [ref for ref in refs if ref not in lost]
    return {key: value for key, value in given.items() if key != "refs"} | ({"refs": kept} if kept else {}), lost


def read(turn: Turn, given: dict[str, Any], bound: int, had: Collection[str]) -> Result:
    """A reading of what the session was given, which says of what it leaves out. One of a scope goes on from what the
    context `had`."""
    given, lost = grounded(turn, given, had)
    names = clipped(", ".join(lost), 100)
    if lost and not (given.get("refs") or given.get("scope")):
        return failed("not_found", prompt.MADE_UP.format(refs=names), bound)
    said = f"\n\n{prompt.LEFT_OUT.format(refs=names)}" if lost else ""
    room = bound - len(said)
    found = catalogue.run(turn.navigation, "read", given, turn.corpus, turn.reader, room, had=[*had])
    result, end, then = found.content.partition("\n\n")
    return replace(found, content=result + said + end + then)  # what to do next stays the last


def looked(history: list[Message]) -> bool:
    """Whether the model has looked for anything itself, beyond what the turn opened with."""
    return any(not of_notes(call) for one in history for call in one.get("tool_calls") or [])


def answered(had: list[Had], call: tuple[str, str], bound: int) -> Result | None:
    """The result that a context holds of this very `call`, where it would give no more within `bound` characters.
    `describe` may have a text by now that it had not, and a call that was refused may hold. ponytail: a graph that
    moved on in the middle of a context may answer another thing too; the model asks in other words then."""
    before = [one.result for one in had if one.call == call and not one.result.error]
    if not before or call[0] == "describe":
        return None
    last = before[-1]
    return last if last.more_from is None or bound < last.more_from else None


def repeated(before: Result, had: Collection[str], bound: int) -> Result:
    """What is said of a call whose result stands `before`: which of the passages it named are still to be read. A small
    model that is only told to do another thing asks for the same on and on."""
    unread = [ref for ref in before.chunks() if ref not in had][:LISTED]
    onward = prompt.UNREAD.format(refs=", ".join(unread)) if unread else prompt.OTHERWISE
    return failed("repeated", f"{prompt.REPEATED} {onward}", bound)


def texts(had: list[Had]) -> dict[str, None]:
    """The chunks whose text a context was given whole, in their order."""
    extracts = [extract for one in had for extract in one.result.extracts if "cut" not in extract]
    return dict.fromkeys(ref for extract in extracts for ref in extract["text"])


def ran(turn: Turn, call: Message, bound: int, basis: Basis | None, had: list[Had]) -> tuple[Result, int]:
    """What a call came to, within `bound` characters, and its milliseconds. One of the graph whose turn is out of time
    is not begun, so that a step ends soon after it; the notes are written then. Nor is one that the context `had` the
    answer of: a small model that is given it again asks for it on and on."""
    began, limits, given = clock(), turn.profile.limits, parsed(call)
    name, written = call["function"]["name"], call["function"]["arguments"]
    turn.store.look()
    if began > turn.ends and not of_notes(call):
        return NOT_RUN, 0
    bound = min(bound, limits.read_chars if name in ("read", "notes") else limits.result_chars)
    if name not in turn.profile.tools:
        result = failed("unknown_tool", f"the tools are {', '.join(turn.profile.tools)}", bound)
    elif given is None:
        result = failed("invalid_arguments", "the arguments are not a JSON object", bound)
    elif before := answered(had, (name, written), bound):
        result = repeated(before, texts(had), bound)
    elif of_notes(call):
        result = turn.notes.run(given, Ledger(turn.store.refs()), basis, lambda: turn.store.log(LOGGED), bound)
    elif name == "read":
        result = read(turn, given, bound, texts(had))
    else:
        wait = min(limits.describe_seconds, turn.ends - began)
        result = catalogue.run(turn.navigation, name, given, turn.corpus, turn.reader, bound, wait, turn.store.look)
    return result, round((clock() - began) * 1000)


def newest(found: list[Result], before: Basis | None) -> Basis | None:
    read = [Basis.model_validate(result.basis) for result in found if result.basis]
    return max(read, key=lambda one: one.epoch or 0, default=before)


def results(runtime: Runtime[Turn], state: State) -> list[Result]:
    """What the last reply's calls came to, in their order, a few run at once and those of the notes after the others,
    one by one. They share the step's bound in equal parts, and where there are more than it holds of the smallest, the
    last are not run (§7.6)."""
    turn, usage, basis = runtime.context, state["usage"], state["basis"]
    calls, steps = state["reply"]["tool_calls"], begun(turn, state["reply"], usage.calls)
    held, share = shared(turn.profile.limits, len(calls))
    found = [NOT_RUN] * len(calls)
    for step in steps[:held]:
        runtime.stream_writer(step)
    with ThreadPoolExecutor(turn.profile.limits.parallel) as pool:
        of_graph = [n for n in range(held) if not of_notes(calls[n])]
        waited = {pool.submit(ran, turn, calls[n], share, basis, state["had"]): n for n in of_graph}
        try:
            for done in as_completed(waited):
                n, (result, took) = waited[done], done.result()
                keep(runtime, usage, basis, ended(steps[n], result, took))
                found[n] = result
        except BaseException:  # the turn is over: a call that still waits is not begun
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    for n in range(held):
        if of_notes(calls[n]):
            found[n], took = ran(turn, calls[n], share, newest(found, basis), [])
            keep(runtime, usage, basis, ended(steps[n], found[n], took))
    keep(runtime, usage, basis, *(ended(step, NOT_RUN) for step in steps[held:]))
    return found


def unkept(turn: Turn, history: list[Message]) -> bool:
    """Whether the last reply of a context is the second that reads, while the turn has written no note but its plan."""
    reads = ["read" in [call["function"]["name"] for call in said.get("tool_calls") or []] for said in history]
    return reads[-1] and sum(reads) == 2 and not {*turn.notes.wrote} - {workspace.PLAN}


def told(call: Message, result: Result) -> Message:
    failed = result.error is not None
    return {"role": "tool", "tool_call_id": call["id"], "content": result.content, "is_error": failed}


def ending(messages: list[Message], said: str) -> list[Message]:
    """`said` after the last of the `messages`: a message of its own after the results would teach the model to end its
    turn there (§6.3)."""
    if messages and messages[-1]["role"] == "tool":
        return [*messages[:-1], messages[-1] | {"content": f"{messages[-1]['content']}\n\n{said}"}]
    return [*messages, {"role": "user", "content": said}]


def onward(state: State, runtime: Runtime[Turn], more: list[Message], lines: list[str]) -> dict[str, Any]:
    """The next request: `more` appended, and the loop's own `lines` after it. Where a budget ended, or a fresh context
    is due, they say that the next reply is to write the notes."""
    turn, usage, change = runtime.context, state["usage"], dict[str, Any]()
    size = state["size"] + turn.tokens(sum(len(message["content"]) + FRAME for message in more))
    marks = []
    if over := turn.over(usage):
        change["last"] = "budget"
        marks.append(turn.mark(usage, "budget", {"budget": over}))
        lines = [*lines, prompt.BUDGET]
    elif size > turn.profile.context.handoff_tokens:
        change["last"] = "handoff"
        lines = [*lines, prompt.HANDOFF]
    else:
        if (near := turn.near(usage)) - state["noticed"]:
            change["noticed"] = state["noticed"] | near
            marks.append(turn.mark(usage, "notice", {f"{name}_left": left for name, left in turn.left(usage).items()}))
            lines = [*lines, prompt.LEFT.format(**turn.left(usage))]
        if unkept(turn, state["history"]):
            lines = [*lines, prompt.KEEP]
        elif state["had"] and not looked(state["history"]):  # what it had is the opening's
            lines = [*lines, prompt.BEYOND]
    keep(runtime, usage, state["basis"], *marks)
    said = "\n".join(lines)
    more = ending(more, said) if said else more
    return change | {"history": more, "size": size + turn.tokens(len(said))}


def moved(runtime: Runtime[Turn], usage: Usage, before: Basis | None, basis: Basis | None) -> list[str]:
    """What the model is told of a graph that is not the one it read before, which is marked too."""
    if not before or not basis or basis == before:
        return []
    details = {"before": before.epoch, "epoch": basis.epoch}
    keep(runtime, usage, basis, runtime.context.mark(usage, "basis", details))
    return [prompt.MOVED]


def of_itself(runtime: Runtime[Turn], usage: Usage, tool: str, given: dict[str, Any], bound: int) -> Result:
    """A call that the loop makes before the model is asked, kept as any other: an answer may cite what it gave."""
    turn, began = runtime.context, clock()
    step = ToolStep(seq=next(turn.seq), call=usage.calls, tool=tool, input=given)
    runtime.stream_writer(step)
    result = catalogue.run(turn.navigation, tool, given, turn.corpus, turn.reader, bound)
    keep(runtime, usage, newest([result], None), ended(step, result, round((clock() - began) * 1000)))
    return result


def nearest(runtime: Runtime[Turn], usage: Usage) -> Result | None:
    """The passages nearest to the question, whole: what plain retrieval would answer from is where a turn begins, so
    that no model does worse for having tools (docs/agent/04 §7.4). A question that follows another is asked with it.
    None where the profile has no room for them, or navigation gives none."""
    turn = runtime.context
    room = turn.profile.context.nearest_chars - TITLED - len(prompt.BEYOND)
    if room < LEAST:
        return None
    before = [one.question for one in turn.store.earlier()[:1]]
    query = catalogue.one_thing("\n".join([*before, turn.question])[-QUESTION:])
    found = of_itself(runtime, usage, "search", {"query": query, "k": NEAREST}, turn.profile.limits.result_chars)
    if not (refs := found.chunks()):
        return None
    result = of_itself(runtime, usage, "read", {"refs": refs, "around": 0}, room)
    return result if result.extracts else None


# The nodes.


def opened(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """A context of its own: the turn's first, or the one after the notes of a hand-off."""
    turn, usage, basis = runtime.context, state["usage"], state["basis"]
    turn.notes.planned(turn.question)
    card, read, log, lines = state["card"], None, list[ToolStep](), list[str]()
    if state["last"]:
        keep(runtime, usage, basis, turn.mark(usage, "handoff", {"tokens": state["size"]}))
        log = turn.store.log(LAST)
        lines = [prompt.MOVED] if newest([card], basis) != basis else []
    else:
        card = of_itself(runtime, usage, "map", {}, turn.profile.context.card_chars - TITLED)  # docs/agent/01 §5.1
        basis = newest([card], None)
        read = nearest(runtime, usage)
        lines = moved(runtime, usage, turn.notes.basis(), basis) + ([prompt.BEYOND] if read else [])
    passages = read.content.partition("\n\n")[0] if read else ""  # what to do next is said once, at the end
    said = opening(turn.question, card.content, passages, turn.notes, turn.store.earlier(), log, turn.profile.context)
    history = [{"role": "user", "content": "\n\n".join([said, *lines])}]
    had = [Had(None, read)] if read else []
    return {"history": Overwrite(history), "had": Overwrite(had), "last": "", "card": card, "basis": basis}


def model(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """One call of the model. A reply that is nothing is left out, as if it had not been asked for."""
    change = asked(runtime, state, state["history"], "auto", state["cap"])
    if nothing(change["reply"]):
        return change
    output = runtime.context.profile.limits.output_tokens
    return change | {"history": [back(change["reply"])], "missed": False, "cap": output}


def again(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """A reply that was nothing is asked for once more, as a step like any other: a cut one with a higher cap, that
    leaves room for the results of its calls, an answer and its repair; each after a line of the loop's own."""
    turn, limits, reason = runtime.context, runtime.context.profile.limits, why(state["reply"])
    if state["missed"]:
        raise no_answer()
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "again", {"reason": reason}))
    lines = {"cut": [prompt.CUT], "empty": [prompt.EMPTY], "crowded": [prompt.CROWDED]}[reason]
    change = onward(state, runtime, [], lines)
    kept = turn.tokens(limits.step_chars + REPAIR) + 2 * limits.output_tokens
    cap = longer(turn, change["size"], kept) if reason == "cut" else limits.output_tokens
    return change | {"missed": True, "cap": cap}


def tools(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The results of the last reply's calls, each naming its call, and whether the graph moved on meanwhile, or since
    an earlier turn wrote its notes."""
    turn, usage, before = runtime.context, state["usage"], state["basis"] or runtime.context.notes.basis()
    found, calls = results(runtime, state), state["reply"]["tool_calls"]
    lines = [prompt.CROWDED] if turn.held(len(calls)) < len(calls) else []
    basis = newest(found, state["basis"])
    lines += moved(runtime, usage, before, basis)
    more = [told(call, result) for call, result in zip(calls, found, strict=True)]
    had = [
        Had((call["function"]["name"], call["function"]["arguments"]), result)
        for call, result in zip(calls, found, strict=True)
        if not of_notes(call)
    ]
    return onward(state | {"basis": basis}, runtime, more, lines) | {"basis": basis, "had": had}


def notes(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The reply that writes the notes. A graph's call in it is not run: what it read would be left behind at once."""
    turn, usage, basis, more = runtime.context, state["usage"], state["basis"], list[Message]()
    for step, call in zip(
        begun(turn, state["reply"], usage.calls), state["reply"].get("tool_calls") or [], strict=True
    ):
        result, took = ran(turn, call, LEAST, basis, []) if of_notes(call) else (NOT_RUN, 0)
        keep(runtime, usage, basis, ended(step, result, took))
        more.append(told(call, result))
    over = turn.over(usage) if state["last"] == "handoff" else None  # a fresh context would have no step left
    if over:
        keep(runtime, usage, basis, turn.mark(usage, "budget", {"budget": over}))
    return {"history": more} | ({"last": "budget"} if over else {})


def apart(turn: Turn, read: list[str], draft: str = "") -> tuple[list[Message], bool]:
    """The context of its own that an answer is written in, with as many of the passages `read` as leave room for the
    answer and its repair, and whether that is all of them."""
    told = turn.question, turn.notes, [*turn.store.earlier()], turn.store.log(LAST), turn.profile.context
    left = turn.window - 2 * turn.profile.limits.output_tokens - turn.tokens(REPAIR)
    around = fixed(turn.profile) + len(closing(*told, " ", draft))
    room = int(left * turn.profile.context.chars_per_token) - around
    said = closing(*told, first([f"{one}\n" for one in read], room), draft)
    return [{"role": "user", "content": said}], sum(len(one) + 2 for one in read) <= room


def sources(turn: Turn, text: str) -> set[str]:
    """What an answer cites, by itself and by the notes that it includes."""
    ledger = Ledger(turn.store.refs())
    found, copies = turn.notes.checked(bracketed(text), ledger)
    return {*ledger.checked(workspace.whole(found.text, copies)).cited}


def rewrite(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer, written from every passage that the context held and the draft that the model ended its look with: at
    the end of a long context a model leaves out much of what stands far above. The draft stays where the passages have
    no room beside it, and where nothing better comes: no answer, or one that cites nothing or less than half of what
    the draft does, as where a model writes what it will look for next. So this is asked once, and tried again for so
    long only as an answer after the turn's time is: a model that thinks in silence past the client's wait would do so
    again."""
    turn, draft = runtime.context, state["reply"]["content"]
    read = catalogue.passages(one.result for one in state["had"])
    history, whole = apart(turn, read, draft)
    if not whole:
        return {}
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "again", {"reason": "draft"}))
    try:
        change = asked(runtime, state, history, "none", turn.profile.limits.output_tokens, clock() + LATE)
    except ApiError, JobFailed:  # of the gateway: the draft is an answer
        return {}
    had, has = sources(turn, draft), sources(turn, change["reply"]["content"])
    if not answers(change["reply"]) or not has or 2 * len(had & has) < len(had):
        return {"usage": change["usage"]}
    return change | {"history": Overwrite([*history, back(change["reply"])])}


def answer(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer at a budget's end, written in a context of its own from the notes and as many of the passages that the
    context held as fit. A turn that has neither answers from the context that holds what else it found, where the
    window has room for it."""
    turn, output = runtime.context, runtime.context.profile.limits.output_tokens
    kept, read = turn.tokens(REPAIR) + output, catalogue.passages(one.result for one in state["had"])
    history, _ = apart(turn, read)
    size = state["size"] + turn.tokens(len(prompt.ANSWER) + LEAST * len(state["reply"].get("tool_calls") or []))
    if not read and not {*turn.notes.wrote} - {workspace.PLAN} and size + output + kept <= turn.window:
        history = ending(state["history"], prompt.ANSWER)
    change = final(runtime, state, history, output, kept)
    if not answers(change["reply"]):
        raise no_answer()
    return change | {"history": Overwrite([*history, back(change["reply"])])}


def check(state: State, runtime: Runtime[Turn]) -> Command[Literal["repair", "__end__"]]:
    """The turn's answer, kept once each of its marks names what the session's tools gave, or a note of it (§7.5). One
    that does not is repaired once; what fails after that is taken out, and the answer says so."""
    turn, ledger = runtime.context, Ledger(runtime.context.store.refs())
    found, copies = turn.notes.checked(bracketed(state["reply"]["content"]), ledger)
    if found.failed and not state["failed"]:
        return Command(goto="repair", update={"failed": (found, copies)})
    if state["failed"] and found.bare:  # the marks came back without their answer
        found, copies = state["failed"]
    citations = ledger.citations(workspace.whole(found.text, copies))
    given = Answer(
        text=found.text,
        citations=citations,
        inclusions=copies,
        notes=turn.notes.used({one.ref for one in citations}, copies),
        grounded=not found.failed,
        removed=len(found.failed),
        partial=state["last"] == "budget",
    )
    turn.store.answered(given, turn.notes.taken())
    runtime.stream_writer(given)
    return Command(goto="__end__")


def repair(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer written once more by a model that is told which of its marks failed. Where that gives none, or the
    gateway fails, the first one stays."""
    assert state["failed"]
    turn, (failed, _) = runtime.context, state["failed"]
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "repair", {"failed": len(failed.failed)}))
    faults = clipped(failed.faults(), REPAIR - FRAME - len(prompt.REPAIR))
    history = [*state["history"], {"role": "user", "content": prompt.REPAIR.format(faults=faults)}]
    cap = longer(turn, state["size"] + turn.tokens(REPAIR), 0)  # the answer may have needed as much
    try:
        change = final(runtime, state, history, cap, 0)
    except ApiError, JobFailed:  # of the gateway: an answer is not lost for its marks
        return {}
    return change if answers(change["reply"]) else {}


def after_model(state: State) -> str:
    if answers(state["reply"]):
        return "rewrite" if texts(state["had"]) else "check"
    if state["last"]:
        return "notes"
    return "again" if nothing(state["reply"]) else "tools"


def after_notes(state: State) -> str:
    return "opened" if state["last"] == "handoff" else "answer"


def no_answer() -> ApiError:
    return ApiError("upstream_error", "the model gave no answer twice in a row", {"reason": "no_answer"})


def graph() -> Any:
    built = StateGraph(State, context_schema=Turn)
    for node in (opened, model, again, tools, notes, rewrite, answer, check, repair):
        built.add_node(node.__name__, node)
    built.add_edge(START, "opened")
    follows = {"opened": "model", "again": "model", "tools": "model"} | dict.fromkeys(
        ("rewrite", "answer", "repair"), "check"
    )
    for before, after in follows.items():
        built.add_edge(before, after)
    built.add_conditional_edges("model", after_model, ["check", "rewrite", "notes", "again", "tools"])
    built.add_conditional_edges("notes", after_notes, ["opened", "answer"])
    return built.compile()


GRAPH = graph()


def run(turn: Turn) -> Iterator[Step | TurnDelta | Answer]:
    """The rows of the turn's transcript as they are made, a call's also as it begins, the pieces of a reply before what
    came of it, and the answer last. A turn that fails raises: `ApiError` or the gateway's `JobFailed`, or what the
    store raises of a turn that runs no longer."""
    start = {
        "history": [],
        "had": [],
        "size": 0,
        "cap": turn.profile.limits.output_tokens,
        "reply": {},
        "missed": False,
    }
    start |= {"last": "", "card": Result(""), "failed": None, "noticed": frozenset(), "usage": Usage(), "basis": None}
    backstop = {"recursion_limit": 3 * turn.profile.budget.steps + 10}  # above what the budget allows, never the bound
    yield from GRAPH.stream(start, context=turn, stream_mode="custom", config=backstop)
