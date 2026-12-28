"""The agent's loop (docs/agent/04 §7) as a graph of LangGraph, a node per state of it (docs/agent/07 §1): the model is
asked, its calls are run, their results go back, until it answers or a budget ends.

What the model is sent grows and is never edited: a node returns what it appends, and only `opened` begins a history
anew, or a node that writes the answer, after which no tool is called. Each row of the transcript goes to the turn's
store, which refuses it once the turn no longer runs, and then into the graph's stream. ponytail: no saver of the
library, so a turn does not outlive its process (RQ-8)."""

import json
import logging
import operator
import re
import time
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import count
from typing import Annotated, Any, Literal, Protocol, TypedDict

from ig_common.http import ApiError
from ig_common.worker import JobFailed
from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite

from ig_agent import catalogue, planning, prompt, workspace
from ig_agent.held import Had, answered, glimpsed, grounded, material, repeated, texts
from ig_agent.ledger import Checked, Ledger, Sources, bracketed, stands
from ig_agent.navigation import Navigation, Reader
from ig_agent.opening import LAST, TITLED, closing, first, noting, opening, reopening
from ig_agent.profile import QUESTION, REPAIR, Limits, Profile
from ig_agent.results import LEAST, Result, clipped, failed
from ig_agent.transcript import (
    Answer,
    Basis,
    Earlier,
    Inclusion,
    MarkStep,
    StepRef,
    StoredNote,
    ToolStep,
    TurnDelta,
    Usage,
    WordsStep,
)
from ig_agent.unread import COUNTED, ENTITY, Left, Place, follows, parts_in, sought, telling, unread, untouched

Message = dict[str, Any]
Step = WordsStep | ToolStep | MarkStep
KEPT = 2  # of `budget.steps`, the calls that a turn keeps for its end: what it read written down, and the answer
log = logging.getLogger("ig_agent.loop")
RUN = re.compile(r"(?m)^(.*+)(?:\n\1$){2,}+")  # a line that a model at a loss writes again and again
NAMES = 1000  # tokens in which the parts of a question are named that a draft leaves out
LATE = 60.0  # seconds in which a call after the turn's time, as an answer's is, may be tried again
OWN = 600  # of the characters of a step's results, those kept for the loop's own lines
WORDS = 200  # characters of a context's first message beside its parts: what is said around the question, and last
FRAME = 120  # characters around a result's content: its role, the id of its call
NEAREST = 20  # passages that a turn opens with, as many as fit: what the plain retrieval that it is held against reads
LOGGED = 200  # calls that `log.md` shows
NOTES = {"notes": workspace.tool()}  # the one tool that is not over the graph
CALL = catalogue.written(catalogue.definitions([*catalogue.TOOLS, *NOTES], NOTES))
QUOTED = re.compile(r"(?<!`)`{1,2}[^`\n]+`{1,2}(?!`)")  # code inside a line, and no block of it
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

    def earlier(self) -> list[Earlier]: ...  # the turns before this one, in the order they were asked


class State(TypedDict):
    history: Annotated[list[Message], operator.add]
    had: Annotated[list[Had], operator.add]  # what stands in the history of the graph's tools
    size: int  # tokens of the next request, estimated: the last as the gateway counted, and what was appended since
    cap: int  # `max_tokens` of the next request
    reply: Message  # the last one, with its `finish_reason`
    missed: bool  # the reply before the last was no answer
    sought: Annotated[dict[str, None], operator.or_]  # what the turn looked for, by its names or their entities
    offered: bool  # the last answer was sent back, and no tool is called after it
    told: dict[str, int]  # by its scope each thing at the last telling, its passages unread; 0: not told of again
    followed: frozenset[str]  # of those the ones that a `read` has asked for since
    lacking: int  # the parts of the question that it was last told are without an answer; none where it was not told
    last: Literal["", "handoff", "budget"]  # why the context is left
    card: Result  # the top of the map, which each context opens with
    failed: tuple[Checked, list[Inclusion]] | None  # the answer whose marks failed, while it is repaired
    draft: str  # what the turn would have answered so far: a later answer keeps its sources, or stands beside it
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
    known: dict[str, Place] = field(default_factory=dict)  # by what was looked for where it is spoken of
    places: list[planning.Place] = field(default_factory=list)  # of the map, where the question sits
    entered: set[str] = field(default_factory=set)  # the nodes that a call of the model named
    began: float = field(default_factory=lambda: clock())
    seq: Iterator[int] = field(default_factory=count)

    def __post_init__(self) -> None:
        self.system, self.tools = system(self.profile), offered(self.profile)

    @cached_property
    def notes(self) -> workspace.Workspace:
        """The session's, read once: no other turn of the session runs, and nobody else writes them."""
        return workspace.Workspace(self.store.notes(), f"agent:{self.name}", self.earlier)

    @cached_property
    def earlier(self) -> list[Earlier]:
        return self.store.earlier()

    def tokens(self, characters: int) -> int:
        """What so many characters are estimated at: not fewer than they take (§7.4)."""
        return round(characters / self.profile.context.chars_per_token)

    def held(self, calls: int) -> int:
        return shared(self.profile.limits, calls)[0]

    @property
    def room(self) -> int:
        """The characters of the first message of a context that a full step still follows (§3.2, rule 2)."""
        context, limits = self.profile.context, self.profile.limits
        most = int((context.handoff_tokens - limits.output_tokens) * context.chars_per_token)
        return most - limits.step_chars - fixed(self.profile) - len(prompt.RESUMED)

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
    return catalogue.definitions(profile.tools, NOTES)


def system(profile: Profile) -> str:
    return prompt.system(profile.prompt.version, profile.tools)


def fixed(profile: Profile) -> int:
    """The characters of the tools and the system text, the same first bytes of every request, and of the loop's own
    words in the first message of a context."""
    tools = json.dumps(offered(profile), ensure_ascii=False)
    return len(system(profile)) + len(tools) + WORDS


def writes(text: str) -> bool:
    """Whether a text writes out a call, which nothing runs; one that is set as code inside a line is told of."""
    return bool(CALL.search(QUOTED.sub("", text)))


def answers(reply: Message) -> bool:
    """Whether the reply ended by itself with a text, and none that writes out a call."""
    return bool(reply["finish_reason"] == "stop" and reply["content"].strip() and not writes(reply["content"]))


def nothing(reply: Message) -> bool:
    """Whether the reply neither answers nor calls."""
    return not answers(reply) and not reply.get("tool_calls")


def why(reply: Message) -> str:
    """Why a reply is nothing: the cap cut it, it calls for more than a step can answer, it wrote a call as text, or it
    is empty."""
    ended = "written" if writes(reply["content"]) else "empty"
    return {"length": "cut", "crowded": "crowded"}.get(reply["finish_reason"], ended)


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


def shown(runtime: Runtime[Turn], state: State, body: dict[str, Any], until: float, hidden: bool) -> dict[str, Any]:
    """The gateway's answer to `body`, its text streamed as it comes, unless it is `hidden`. The gateway's client tries
    again, before `until`, until some of it was shown. One that breaks off after that is taken back and asked for once
    more, which is no other call."""
    turn, usage, began = runtime.context, state["usage"], False
    call = usage.model_copy(update={"calls": usage.calls + 1})

    def piece(delta: dict[str, Any]) -> None:
        nonlocal began
        began = True
        for kind, text in (("think", delta.get("reasoning")), ("say", delta.get("content"))):
            if text and not hidden:
                runtime.stream_writer(TurnDelta.model_validate({"call": call.calls, "kind": kind, "text": text}))

    try:
        return turn.ask(body, until, piece)
    except JobFailed as failure:
        if not began or not failure.retryable:
            raise
    keep(runtime, usage, state["basis"], turn.mark(call, "again", {"reason": "broken"}))
    return turn.ask(body, until, piece)


def asked(
    runtime: Runtime[Turn],
    state: State,
    history: list[Message],
    choice: str,
    cap: int,
    until: float | None = None,
    *,
    system: str = "",
    bare: bool = False,
    hidden: bool = False,
) -> dict[str, Any]:
    """The model's reply to `history`, as a change of the state. Its words are kept as rows, its reasoning and what
    stands beside its calls. Those of a reply that is nothing are not, and one whose calls cannot each have a result is
    nothing. What may pass is tried again while the turn has time, or before `until`. The `system` text is the turn's
    where none is given; a `bare` request is answered without reasoning, where a model may reason past the cap before it
    writes a line, and goes as any other to a server that refuses that; a `hidden` one is not shown as it comes."""
    turn, usage = runtime.context, state["usage"]
    messages = [{"role": "system", "content": system or turn.system}, *history]
    body = {"model": turn.profile.route, "messages": messages, "max_tokens": cap}
    body |= {"effort": "none"} if bare else {}
    if choice == "auto" or any(one.get("tool_calls") for one in history):  # a history of calls needs its tools
        body |= {"tools": turn.tools, "tool_choice": choice}
    until = until or max(turn.ends, clock() + LATE)
    try:
        told = shown(runtime, state, body, until, hidden)
    except JobFailed as failure:
        if not bare or failure.code != "invalid_request":
            raise
        told = shown(runtime, state, {key: value for key, value in body.items() if key != "effort"}, until, hidden)
    [first], took = told["choices"], told["usage"]
    if not took["prompt_tokens"]:  # a turn is bounded by what the gateway counts
        raise ApiError("upstream_error", "the server of the route's model counts no tokens", retryable=False)
    reply = first["message"] | {"finish_reason": first["finish_reason"]}
    reply["content"] = RUN.sub(r"\1", reply["content"])
    if turn.held(len(reply.get("tool_calls") or [])) < 0:
        reply = {"role": "assistant", "content": "", "finish_reason": "crowded"}
    usage = counted(usage, told)
    words = {"think": reply.get("reasoning"), "say": reply["content"] if reply.get("tool_calls") else None}
    rows = [
        WordsStep.model_validate({"seq": next(turn.seq), "call": usage.calls, "kind": kind, "text": text})
        for kind, text in words.items()
        if text and text.strip() and not nothing(reply) and not hidden
    ]
    keep(runtime, usage, state["basis"], *rows)
    grown = 0 if nothing(reply) else took["completion_tokens"]  # a reply that is nothing is not in the next request
    return {"reply": reply, "usage": usage, "size": took["prompt_tokens"] + grown}


def longer(turn: Turn, size: int, kept: int) -> int:
    """`max_tokens` for the repeat of a reply that the cap cut: what the route allows, as far as `size` tokens of a
    request and `kept` for what comes after it leave room in the window (§6.3)."""
    return max(turn.profile.limits.output_tokens, min(turn.most, turn.window - size - kept))


def worded(text: str) -> Message:
    """A `text` as a reply that came to its end."""
    return {"role": "assistant", "content": text, "finish_reason": "stop"}


def back(reply: Message) -> Message:
    """A reply as it goes back: as it came, but for the reasoning, which is a reader's."""
    return {key: reply[key] for key in ("role", "content", "tool_calls", "replay") if reply.get(key) is not None}


def final(
    runtime: Runtime[Turn],
    state: State,
    history: list[Message],
    cap: int,
    kept: int,
    until: float | None = None,
    good: Callable[[Message], bool] = answers,
) -> dict[str, Any]:
    """The change after a request in which no tool can be called, as `history` says at its end. Where its reply is not
    `good` it goes once more, without reasoning, and after a cut one with a higher `cap`, which leaves `kept` tokens of
    the window. Without tools the gateway refuses a reply that holds no text, as it does one that the model declined:
    the second such ends the turn, or is an empty one where an `until` says that another text can stand for it, since
    what the first took is counted."""
    turn, usage, reason = runtime.context, state["usage"], "empty"
    try:
        change = asked(runtime, state, history, "none", cap, until)
        if good(change["reply"]):
            return change
        usage, reason = change["usage"], "draft" if answers(change["reply"]) else why(change["reply"])
        cap = longer(turn, change["size"], kept) if reason == "cut" else cap
    except JobFailed as failure:
        if failure.code != "content_rejected":
            raise
    keep(runtime, usage, state["basis"], turn.mark(usage, "again", {"reason": reason}))
    try:
        return asked(runtime, state | {"usage": usage}, history, "none", cap, until, bare=True)
    except ApiError, JobFailed:
        if until is None:
            raise
        return {"usage": usage, "reply": worded("")}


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
    told = {"error": result.error, "counts": result.counts, "refs": result.refs, "result_chars": len(result.message())}
    outcome = "error" if result.error else "ok"
    return ToolStep.model_validate(step.model_dump() | told | {"outcome": outcome, "duration_ms": took})


def of_notes(call: Message) -> bool:
    return bool(call["function"]["name"] == "notes")


def read(turn: Turn, given: dict[str, Any], bound: int, had: Collection[str]) -> Result:
    """A reading of what the session was given, which says of what it leaves out. One of a scope goes on from what the
    context `had`, and those of the turn before it."""
    had = {**turn.notes.read, **dict.fromkeys(had)}
    known = {*Ledger(turn.store.refs()).given, *re.findall(r"\w+:[\w-]+", turn.question)}
    given, lost = grounded(given, known, had)
    names = clipped(", ".join(lost), 100)
    if lost and not (given.get("refs") or given.get("scope")):
        return failed("not_found", prompt.MADE_UP.format(refs=names), bound)
    said = f"{prompt.LEFT_OUT.format(refs=names)}\n\n" if lost else ""
    room, full = bound - len(said), min(turn.profile.limits.read_chars, shared(turn.profile.limits, 1)[1])
    found = catalogue.run(turn.navigation, "read", given, turn.corpus, turn.reader, room, had=[*had], full=full)
    return replace(found, then=(said + found.then).rstrip())  # what to do next stays the last


def looked(history: list[Message]) -> bool:
    """Whether the model has looked for anything itself, beyond what the turn opened with."""
    return any(not of_notes(call) for one in history for call in one.get("tool_calls") or [])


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
        result = repeated(before, {**turn.notes.read, **texts(had)}, bound)  # as a reading of them says
    elif of_notes(call):
        result = turn.notes.run(given, Ledger(turn.store.refs()), basis, lambda: turn.store.log(LOGGED), bound)
    elif name == "read":
        result = read(turn, given, bound, texts(had))
    else:
        wait = min(limits.describe_seconds, turn.ends - began)
        result = catalogue.run(turn.navigation, name, given, turn.corpus, turn.reader, bound, wait, turn.store.look)
        result = planning.into(result) if turn.profile.context.leads else result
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
    return {"role": "tool", "tool_call_id": call["id"], "content": result.message(), "is_error": failed}


def ending(messages: list[Message], said: str) -> list[Message]:
    """`said` after the last of the `messages`: a message of its own after the results would teach the model to end its
    turn there (§6.3)."""
    if messages and messages[-1]["role"] == "tool":
        return [*messages[:-1], messages[-1] | {"content": f"{messages[-1]['content']}\n\n{said}"}]
    return [*messages, {"role": "user", "content": said}]


def onward(state: State, runtime: Runtime[Turn], more: list[Message], lines: list[str]) -> dict[str, Any]:
    """The next request: `more` appended, and the loop's own `lines` after it; or why there is none, where a budget
    ended or a fresh context is due."""
    turn, usage, change = runtime.context, state["usage"], dict[str, Any]()
    size = state["size"] + turn.tokens(sum(len(message["content"]) + FRAME for message in more))
    marks = []
    if over := turn.over(usage):
        change["last"] = "budget"
        marks.append(turn.mark(usage, "budget", {"budget": over}))
    elif size > turn.profile.context.handoff_tokens:
        change["last"] = "handoff"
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


def written(runtime: Runtime[Turn], usage: Usage, basis: Basis | None, given: dict[str, Any], ledger: Ledger) -> bool:
    """Whether a note that the loop writes is kept, by a call of `notes` like the model's own."""
    turn = runtime.context
    step = ToolStep(seq=next(turn.seq), call=usage.calls, tool="notes", input=given)
    runtime.stream_writer(step)
    result = turn.notes.run(given, ledger, basis, list, LEAST)
    keep(runtime, usage, basis, ended(step, result))
    return result.error is None


def nearest(runtime: Runtime[Turn], usage: Usage) -> Result | None:
    """The passages nearest to the question, whole: what plain retrieval would answer from is where a turn begins, so
    that no model does worse for having tools (docs/agent/04 §7.4). A question that follows another is asked with it.
    None where the profile has no room for them, or navigation gives none."""
    turn = runtime.context
    room = turn.profile.context.nearest_chars - TITLED - len(prompt.BEYOND)
    if room < LEAST:
        return None
    before = [one.question for one in turn.earlier[-1:]]
    query = catalogue.one_thing("\n".join([*before, turn.question])[-QUESTION:])
    found = of_itself(runtime, usage, "search", {"query": query, "k": NEAREST}, turn.profile.limits.result_chars)
    if not (refs := found.chunks()):
        return None
    result = of_itself(runtime, usage, "read", {"refs": refs, "around": 0}, room)
    return result if result.extracts else None


def placed(runtime: Runtime[Turn], usage: Usage, read: Result | None) -> str:
    """Where on the map the passages lie that the turn opened with, as its opening says it."""
    turn = runtime.context
    if not (most := turn.profile.context.places) or not read:
        return ""
    given = planning.asked(read.chunks(), most)
    turn.places = planning.places(of_itself(runtime, usage, "facet", given, turn.profile.limits.result_chars))
    return planning.block(turn.places, turn.profile.context.marked)


def course(turn: Turn, basis: Basis | None, had: list[Had]) -> list[str]:
    """The plan written anew with what the turn did in the places of its question, and what the model is told of them:
    those that it has not looked into."""
    if not turn.places:
        return []

    def count(given: dict[str, Any]) -> Result:
        room = turn.profile.limits.result_chars
        return catalogue.run(turn.navigation, "facet", given, turn.corpus, turn.reader, room)

    if (read := planning.counts(count, [*{**turn.notes.read, **texts(had)}])) is None:
        return []
    turn.notes.marked(lambda body: planning.marked(body, turn.places, read, turn.entered), basis)
    return [*filter(None, [planning.left(turn.places, read, turn.entered)])]


def mentioned(turn: Turn, state: State) -> Left:
    """By its scope each thing that the turn looked for and how many passages speak of it that a `read` of that scope
    would give: a snippet of a search is no reading. None where the profile does not ask for it. The last that it looked
    for is counted first, while the turn has time, and a name before a reference, since a name may be that of several
    entities; of a turn that no longer runs the store tells."""
    if not turn.profile.context.look_on:
        return {}

    def things() -> Iterator[str]:
        for thing in sorted(reversed([*state["sought"]]), key=lambda one: bool(ENTITY.fullmatch(one)))[:COUNTED]:
            turn.store.look()
            if clock() >= turn.ends:
                return
            yield thing

    had = {**turn.notes.read, **texts(state["had"])}
    left = unread(turn.navigation, turn.corpus, turn.reader, things(), had, turn.known, state["told"])
    names = {one.ref: one.title for one in turn.store.refs() if one.title}  # a scope has the reference alone
    return {scope: (names.get(name, name), count) for scope, (name, count) in left.items()}


# The nodes.


def opened(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """A context of its own: the turn's first, or the one that goes on from what those before it wrote down."""
    turn, usage, basis, context = runtime.context, state["usage"], state["basis"], runtime.context.profile.context
    turn.notes.planned(turn.question)
    card, read, earlier = state["card"], None, turn.earlier
    if state["last"]:
        keep(runtime, usage, basis, turn.mark(usage, "handoff", {"tokens": state["size"]}))
        onward = prompt.RESUMED if {*turn.notes.wrote} - {workspace.PLAN} else prompt.UNNOTED
        things = mentioned(turn, state | {"had": []})  # which this context does not have
        left = telling(untouched(things, {})[0], turn.profile.limits)
        lines = [*([prompt.MOVED] if newest([card], basis) != basis else []), onward, *left]
        room = turn.room - len("".join(left))
        said = reopening(turn.question, card.content, turn.notes, earlier, turn.store.log(LAST), context, room)
    else:
        card = of_itself(runtime, usage, "map", {}, context.card_chars - TITLED)  # docs/agent/01 §5.1
        basis = newest([card], None)
        read = nearest(runtime, usage)
        lines = moved(runtime, usage, turn.notes.basis(), basis) + ([prompt.BEYOND] if read else [])
        if lines and context.leads:
            lines[-1] += planning.FOURTH if context.places and not context.late else planning.ANY
        passages = read.content if read else ""  # what to do next is said once, at the end
        sits = placed(runtime, usage, read)
        said = opening(turn.question, card.content, passages, turn.notes, earlier, context)
        said = "\n\n".join(filter(None, [said, "" if context.late else sits]))
    history = [{"role": "user", "content": "\n\n".join([said, *lines])}]
    opens = {"history": Overwrite(history), "had": Overwrite([Had(None, read)] if read else []), "last": ""}
    return opens | {
        "offered": False,
        "card": card,
        "basis": basis,
        "missed": False,
        "cap": turn.profile.limits.output_tokens,
    }


def model(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """One call of the model. A reply that is nothing is left out, as if it had not been asked for, and what is asked
    after it is asked without reasoning, which may be what filled it. Where the gateway fails, a turn that has an answer
    to give, which was sent back, ends with that."""
    try:
        change = asked(runtime, state, state["history"], "auto", state["cap"], bare=state["missed"])
    except (ApiError, JobFailed) as failure:
        if not state["draft"]:
            raise
        log.warning("the look ends with the answer that was sent back: %s", failure.code)
        return {"reply": worded(""), "missed": True}
    if nothing(change["reply"]):
        return change
    output = runtime.context.profile.limits.output_tokens
    return change | {"history": [back(change["reply"])], "missed": False, "cap": output}


def again(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """A reply that was nothing is asked for once more, as a step like any other: a cut one with a higher cap, that
    leaves room for the results of its calls, an answer and its repair; each after a line of the loop's own."""
    turn, limits = runtime.context, runtime.context.profile.limits
    reason = "nothing" if state["missed"] else why(state["reply"])
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "again", {"reason": reason}))
    if state["missed"]:  # nothing that it is told helps: it answers from what it has
        return {"last": "budget"}
    lines = {"cut": prompt.CUT, "empty": prompt.EMPTY, "crowded": prompt.CROWDED, "written": prompt.WRITTEN}
    change = onward(state, runtime, [], [lines[reason]])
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
    if turn.profile.context.late and usage.calls == 1:
        lines += [planning.block(turn.places, turn.profile.context.marked)]
    turn.entered |= {ref for call in calls for ref in planning.named(parsed(call))}
    more = [told(call, result) for call, result in zip(calls, found, strict=True)]
    had = [
        Had((call["function"]["name"], call["function"]["arguments"]), result)
        for call, result in zip(calls, found, strict=True)
        if not of_notes(call)
    ]
    if not usage.calls % planning.EVERY:
        lines += course(turn, basis, [*state["had"], *had])
    change = onward(state | {"basis": basis}, runtime, more, lines) | {"basis": basis, "had": had, "offered": False}
    if change.get("last"):  # the next context opens with the plan
        course(turn, basis, [*state["had"], *had])
    ran = [call for call, result in zip(calls, found, strict=True) if not result.error]
    looks = [sought(call["function"]["name"], parsed(call) or {}) for call in ran if not of_notes(call)]
    followed = {scope for scope in state["told"] if any(follows(parsed(call) or {}, scope) for call in ran)}
    return change | {
        "sought": {name: None for look in looks for name in look},
        "followed": state["followed"] | followed,
    }


def findings(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """What the context read, written down before it is left, in a context of its own and by calls of `notes` that the
    loop makes. Asked to call it, a small model asked for the next passage instead, and all that it had read was lost.
    Where no text comes, or the cap cut it, what was read counts as unread."""
    turn, usage, basis, read = runtime.context, state["usage"], state["basis"], texts(state["had"])
    if given := material(state["had"]):
        said = noting(turn.question, turn.earlier, given, turn.profile.context)
        cap = longer(turn, turn.tokens(len(prompt.NOTING) + len(said) + 2 * FRAME), 0)
        try:
            history = [{"role": "user", "content": said}]
            change = asked(runtime, state, history, "none", cap, system=prompt.NOTING, bare=True)
        except (ApiError, JobFailed) as failure:  # of the gateway: a turn is not lost for its notes
            log.warning("what a context read was not written down: %s", failure.code)
            usage = usage.model_copy(update={"calls": usage.calls + 1})  # a turn is bounded by what it asks for
            change = {"usage": usage, "reply": worded("")}
        usage, reply, ledger = change["usage"], change["reply"], Ledger(turn.store.refs())
        looked = [*read, *glimpsed(state["had"])]
        made = [
            written(runtime, usage, basis, one, ledger)
            for one in turn.notes.gathered(turn.question, reply["content"], looked, ledger, turn.room // 6)
        ]
        if made and all(made) and reply["finish_reason"] == "stop":
            turn.notes.read |= read
        else:
            turn.known.clear()  # a thing that was read to its end is to be counted again
    over = turn.over(usage) if state["last"] == "handoff" else None  # a fresh context would have no step left
    if over:
        keep(runtime, usage, basis, turn.mark(usage, "budget", {"budget": over}))
    return {"usage": usage} | ({"last": "budget"} if over else {})


def apart(turn: Turn, read: list[str], draft: str = "") -> tuple[list[Message], bool]:
    """The context of its own that an answer is written in, with the `draft` where it has room and as many of the
    passages `read` as leave room for the answer and its repair, and whether that is all of them."""
    told = turn.question, turn.notes, turn.earlier, turn.store.log(LAST), turn.profile.context
    output = turn.profile.limits.output_tokens
    left = turn.window - 2 * output - turn.tokens(REPAIR)
    around = fixed(turn.profile) + len(closing(*told, " ", draft))
    room = int(left * turn.profile.context.chars_per_token) - around
    if draft and room < 0:
        return apart(turn, read)[0], False
    said = closing(*told, first([f"{one}\n" for one in read], room), draft)
    return [{"role": "user", "content": said}], sum(len(one) + 2 for one in read) <= room


def sources(turn: Turn, text: str) -> Sources:
    """What an answer cites, by itself and by the notes that it includes, a passage or a document with its document. A
    passage that it names by its number alone is one of them here: the answer's check has such a mark written out."""
    ledger = Ledger(turn.store.refs())
    found, copies = turn.notes.checked(bracketed(text), ledger)
    cited = [*ledger.checked(workspace.whole(found.text, copies)).cited, *ledger.numbered(found.failed)]
    return {ref: one.document if (one := ledger.read.get(ref)) else None for ref in cited}


def joined(turn: Turn, before: str, now: str) -> str:
    """What a turn answers by the answer it had `before` and the one that came `now` (`ledger.stands`)."""
    which = stands(sources(turn, before), sources(turn, now)) if before else "later"
    return {"later": now, "both": f"{before}\n\n{now}", "first": before}[which]


def over(state: State, runtime: Runtime[Turn], history: list[Message], draft: str) -> dict[str, Any]:
    """The change after the answer is written over its `draft`, as `history` asks for it. The draft is the answer where
    nothing better comes: none, or one that does not keep the draft's sources; at a budget's end the draft was sent back
    long before, and what cites other sources stands beside it. A gateway that fails is tried again for
    so long only as at an answer after the turn's time: a model that thinks in silence past the client's wait would do
    so again."""
    turn, output, had = runtime.context, runtime.context.profile.limits.output_tokens, sources(runtime.context, draft)
    change = dict[str, Any]({"reply": worded("")})

    def better(reply: Message) -> bool:
        return answers(reply) and stands(had, sources(turn, reply["content"])) == "later"

    with suppress(ApiError, JobFailed):  # of the gateway
        change = final(runtime, state, history, output, turn.tokens(REPAIR) + output, clock() + LATE, better)
    if not better(change["reply"]):
        beside = state["last"] == "budget" and answers(change["reply"])
        text = joined(turn, draft, change["reply"]["content"]) if beside else draft
        sent = fixed(turn.profile) + sum(len(one["content"]) for one in history)
        change |= {"reply": worded(text), "size": turn.tokens(sent + len(text))}
    return change | {"history": Overwrite([*history, back(change["reply"])]), "draft": draft}


def rewrite(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer, written from every passage that the context held and the draft that the model ended its look with: at
    the end of a long context a model leaves out much of what stands far above. The draft stays where the passages have
    no room beside it."""
    turn, draft = runtime.context, state["reply"]["content"]
    history, whole = apart(turn, catalogue.passages(one.result for one in state["had"]), draft)
    if not whole:
        return {}
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "again", {"reason": "draft"}))
    return over(state, runtime, history, draft)


def answer(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer at a budget's end, written in a context of its own from the notes, the draft where one was sent back,
    and as many of the passages that the context held as fit. A turn that has none of them answers from the context that
    holds what else it found, where the window has room for it."""
    turn, output, draft = runtime.context, runtime.context.profile.limits.output_tokens, state["draft"]
    kept, read = turn.tokens(REPAIR) + output, catalogue.passages(one.result for one in state["had"])
    history, _ = apart(turn, read, draft)
    if draft:
        return over(state, runtime, history, draft)
    size = state["size"] + turn.tokens(len(prompt.ANSWER))
    if not read and not {*turn.notes.wrote} - {workspace.PLAN} and size + output + kept <= turn.window:
        history = ending(state["history"], prompt.ANSWER)
    change = final(runtime, state, history, output, kept)
    if not answers(change["reply"]):
        raise no_answer()
    return change | {"history": Overwrite([*history, back(change["reply"])])}


def check(state: State, runtime: Runtime[Turn]) -> Command[Literal["repair", "__end__"]]:
    """The turn's answer, kept once each of its marks names what the session's tools gave, or a note of it (§7.5). One
    that does not is repaired once; what fails after that is taken out, and the answer says so. Where that leaves less
    of its draft's sources than it was taken for, the draft is the answer."""
    turn, ledger = runtime.context, Ledger(runtime.context.store.refs())
    found, copies = turn.notes.checked(bracketed(state["reply"]["content"]), ledger)
    if found.failed and not state["failed"]:
        return Command(goto="repair", update={"failed": (found, copies)})
    if state["failed"] and found.bare:  # the marks came back without their answer
        found, copies = state["failed"]
    draft = state["draft"] if state["failed"] else ""
    if draft and stands(sources(turn, draft), sources(turn, found.text)) != "later":
        found, copies = turn.notes.checked(bracketed(draft), ledger)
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
    gateway fails, or the window has no room for it, as after an answer put together of several, the first one stays."""
    assert state["failed"]
    turn, (failed, _) = runtime.context, state["failed"]
    if state["size"] + turn.tokens(REPAIR) + turn.profile.limits.output_tokens > turn.window:
        return {}
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "repair", {"failed": len(failed.failed)}))
    faults = clipped(failed.faults(), REPAIR - FRAME - len(prompt.REPAIR))
    history = [*state["history"], {"role": "user", "content": prompt.REPAIR.format(faults=faults)}]
    cap = longer(turn, state["size"] + turn.tokens(REPAIR), 0)  # the answer may have needed as much
    try:
        change = final(runtime, state, history, cap, 0)
    except ApiError, JobFailed:  # of the gateway: an answer is not lost for its marks
        return {}
    return change if answers(change["reply"]) else {}


def lacking(state: State, runtime: Runtime[Turn], draft: str) -> tuple[list[str], Usage]:
    """The parts of the question that a `draft` leaves without an answer, as a request of its own names them. Where the
    gateway fails there are none, and it was a call as any other."""
    turn, usage = runtime.context, state["usage"]
    history = [{"role": "user", "content": prompt.CHECK.format(question=turn.question, draft=draft)}]
    alone: dict[str, Any] = {"system": prompt.CHECKING, "bare": True, "hidden": True}
    try:
        change = asked(runtime, state, history, "none", NAMES, clock() + LATE, **alone)
    except ApiError, JobFailed:
        usage = usage.model_copy(update={"calls": usage.calls + 1})
        keep(runtime, usage, state["basis"])
        return [], usage
    whole = change["reply"]["finish_reason"] == "stop"
    return parts_in(turn.question, change["reply"]["content"]) if whole else [], change["usage"]


def remaining(state: State, runtime: Runtime[Turn], draft: str) -> tuple[list[str], Left, Usage]:
    """What a turn that would end with this `draft` has left to look for while a budget lasts: the parts without an
    answer, as long as they become fewer, and the things that have passages it was not given. Nothing, where it was just
    told and called no tool, and where the draft is longer than a reply that would write it again."""
    turn, usage = runtime.context, state["usage"]
    checked = usage.model_copy(update={"calls": usage.calls + 1})
    whole = turn.tokens(len(draft)) <= turn.profile.limits.output_tokens
    if state["offered"] or not whole or not turn.profile.context.look_on or turn.over(checked):
        return [], {}, usage
    parts, usage = lacking(state, runtime, draft)
    if turn.over(usage):
        return [], {}, usage
    things = mentioned(turn, state)
    return [] if 0 < state["lacking"] <= len(parts) else parts, things, usage


def complete(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """Whether a reply without a call ends the look. A small model ends it with what it would look for next, or with a
    few facts of each thing: it is told of what is left. Asked only whether that is all, it would go on from any answer.
    What is sent back is kept to the turn's end, which may come before a better one, but for a text that leaves parts
    out and cites nothing: that is no answer, and one that finds nothing is better."""
    turn, given = runtime.context, state["reply"]["content"]
    text = joined(turn, state["draft"], given)
    parts, left, usage = remaining(state, runtime, text)
    things, told = untouched(left, state["told"], state["followed"])
    if not parts and not things:
        ends = {"offered": False, "usage": usage, "draft": state["draft"] and text}
        if text == given:
            return ends
        size = state["size"] + turn.tokens(len(text))  # what may be repaired is the last that the model reads
        return ends | {
            "size": size,
            "reply": worded(text),
            "history": Overwrite([*state["history"][:-1], back(worded(text))]),
        }
    lines = [prompt.LACKING.format(parts="\n".join(f"- {one}" for one in parts))] if parts else []
    keep(runtime, usage, state["basis"], turn.mark(usage, "again", {"reason": "unfinished"}))
    said = prompt.UNFINISHED.format(left="\n\n".join([*lines, *telling(things, turn.profile.limits)]))
    change = onward(state | {"usage": usage}, runtime, [], [said]) | {"usage": usage}
    change |= {"draft": text if not parts or sources(turn, text) else ""}
    if "last" in change:  # the next context has not been told
        return change
    lacking = len(parts) or state["lacking"]
    return change | {"offered": True, "told": told, "followed": frozenset(), "lacking": lacking}


def after_model(state: State) -> str:
    if answers(state["reply"]):
        return "complete"
    return "again" if nothing(state["reply"]) else "tools"


def after_complete(state: State, runtime: Runtime[Turn]) -> str:
    """An answer is written once more where the profile says so and its context read a passage, or began with the last
    of several notes alone."""
    if state["last"] or state["offered"]:
        return onto(state)
    turn = runtime.context
    more = texts(state["had"]) or (turn.notes.read and len({*turn.notes.wrote} - {workspace.PLAN}) > 1)
    return "rewrite" if turn.profile.context.rewrite and more else "check"


def onto(state: State) -> str:
    return "findings" if state["last"] else "model"


def after_findings(state: State) -> str:
    return "opened" if state["last"] == "handoff" else "answer"


def no_answer() -> ApiError:
    return ApiError("upstream_error", "the model gave no answer twice in a row", {"reason": "no_answer"})


def graph() -> Any:
    built = StateGraph(State, context_schema=Turn)
    for node in (opened, model, again, tools, complete, findings, rewrite, answer, check, repair):
        built.add_node(node.__name__, node)
    built.add_edge(START, "opened")
    built.add_edge("opened", "model")
    for before in ("rewrite", "answer", "repair"):
        built.add_edge(before, "check")
    built.add_conditional_edges("model", after_model, ["complete", "again", "tools"])
    built.add_conditional_edges("complete", after_complete, ["model", "findings", "rewrite", "check"])
    for before in ("again", "tools"):
        built.add_conditional_edges(before, onto, ["model", "findings"])
    built.add_conditional_edges("findings", after_findings, ["opened", "answer"])
    return built.compile()


GRAPH = graph()


def run(turn: Turn) -> Iterator[Step | TurnDelta | Answer]:
    """The rows of the turn's transcript as they are made, a call's also as it begins, the pieces of a reply before what
    came of it, and the answer last. A turn that fails raises: `ApiError` or the gateway's `JobFailed`, or what the
    store raises of a turn that runs no longer."""
    start = {
        "history": [],
        "had": [],
        "draft": "",
        "size": 0,
        "cap": turn.profile.limits.output_tokens,
        "reply": {},
        "missed": False,
        "sought": {},
        "offered": False,
        "told": {},
        "followed": frozenset(),
        "lacking": 0,
    }
    start |= {"last": "", "card": Result(""), "failed": None, "noticed": frozenset(), "usage": Usage(), "basis": None}
    backstop = {"recursion_limit": 4 * turn.profile.budget.steps + 10}  # above what the budget allows, never the bound
    yield from GRAPH.stream(start, context=turn, stream_mode="custom", config=backstop)
