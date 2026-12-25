"""The agent's loop (docs/agent/04 §7) as a graph of LangGraph, a node per state of it (docs/agent/07 §1): the model is
asked, its calls are run, their results go back, until it answers or a budget ends.

What the model is sent grows and is never edited: a node returns what it appends, and only `opened` begins a history
anew. Each row of the transcript goes to the turn's store, which refuses it once the turn no longer runs, and then into
the graph's stream. ponytail: no saver of the library, so a turn does not outlive its process (RQ-8)."""

import json
import operator
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from itertools import count
from typing import Annotated, Any, Literal, Protocol, TypedDict

from ig_common.http import ApiError
from ig_common.worker import JobFailed
from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite

from ig_agent import catalogue, prompt
from ig_agent.ledger import Checked, Ledger
from ig_agent.navigation import Navigation, Reader
from ig_agent.profile import REPAIR, Profile
from ig_agent.transcript import Answer, Basis, MarkStep, StepRef, ToolStep, Usage, WordsStep, storable

Message = dict[str, Any]
Step = WordsStep | ToolStep | MarkStep
KEPT = 2  # of `budget.steps`, the calls that a turn keeps for its end: the reply that writes the notes, and the answer
LATE = 60.0  # seconds in which a call after the turn's time, as an answer's is, may be tried again
OWN = 600  # of the characters of a step's results, those kept for the loop's own lines
FRAME = 120  # characters around a result's content: its role, the id of its call
NOT_RUN = catalogue.Result('{"error":{"code":"not_run"}}', error={"code": "not_run", "message": "the call was not run"})
clock = time.monotonic


class Store(Protocol):
    """Where a running turn is kept. All but `refs` raise, and keep nothing, once the turn no longer runs."""

    def look(self) -> None: ...  # asked before a call begins

    def put(self, steps: list[Step], usage: Usage, basis: Basis | None) -> None: ...

    def refs(self) -> list[StepRef]: ...  # what the tools gave in the turn's session so far, in order

    def answered(self, answer: Answer) -> None: ...


class State(TypedDict):
    history: Annotated[list[Message], operator.add]
    size: int  # tokens of the next request, estimated: the last as the gateway counted, and what was appended since
    cap: int  # `max_tokens` of the next request
    reply: Message  # the last one, with its `finish_reason`
    missed: bool  # the reply before the last was no answer
    last: Literal["", "handoff", "budget"]  # why the next reply is to write the notes
    failed: Checked | None  # the answer whose marks failed, while it is repaired
    noticed: frozenset[str]  # the budgets whose coming end the model was told of
    usage: Usage
    basis: Basis | None


@dataclass
class Turn:
    """What a turn runs with, the same for each of its nodes."""

    question: str
    corpus: str
    reader: Reader
    profile: Profile
    window: int  # tokens that the route's model holds
    most: int  # tokens of a reply that the route allows
    ask: Callable[[dict[str, Any], float], dict[str, Any]]  # the gateway's answer to a request, tried until a `clock`
    navigation: Navigation
    store: Store
    began: float = field(default_factory=lambda: clock())
    seq: Iterator[int] = field(default_factory=count)

    def __post_init__(self) -> None:
        self.system, self.tools = prompt.SYSTEM[self.profile.prompt.version], catalogue.definitions(self.profile.tools)

    def tokens(self, characters: int) -> int:
        """What so many characters are estimated at: not fewer than they take (§7.4)."""
        return round(characters / self.profile.context.chars_per_token)

    def held(self, calls: int) -> int:
        """Of so many calls of a reply, those whose results the step's bound holds: each takes `LEAST` characters at
        the least, and one that is not run its refusal. Negative where it does not hold as many refusals (§7.6)."""
        refused = FRAME + len(NOT_RUN.content)
        return min(calls, (self.room - calls * refused) // (catalogue.LEAST - len(NOT_RUN.content)))

    @property
    def room(self) -> int:
        return self.profile.limits.step_chars - OWN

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


def fixed(profile: Profile) -> int:
    """The characters of the tools and the system text, the same first bytes of every request."""
    tools = json.dumps(catalogue.definitions(profile.tools), ensure_ascii=False)
    return len(prompt.SYSTEM[profile.prompt.version]) + len(tools)


def answers(reply: Message) -> bool:
    return bool(reply["finish_reason"] == "stop" and reply["content"].strip())


def nothing(reply: Message) -> bool:
    """Whether the reply neither answers nor calls."""
    return not answers(reply) and not reply.get("tool_calls")


def why(reply: Message) -> str:
    """Why a reply is nothing: the cap cut it, it calls for more than a step can answer, or it is empty."""
    return {"length": "cut", "crowded": "crowded"}.get(reply["finish_reason"], "empty")


def keep(runtime: Runtime[Turn], usage: Usage, basis: Basis | None, *steps: Step) -> None:
    runtime.context.store.put([*steps], usage, basis)
    for step in steps:
        runtime.stream_writer(step)


def asked(runtime: Runtime[Turn], state: State, history: list[Message], choice: str, cap: int) -> dict[str, Any]:
    """The model's reply to `history`, as a change of the state. Its words are kept as rows, its reasoning and what
    stands beside its calls; those of a reply that is nothing are not, and one whose calls cannot each have a result
    is nothing."""
    turn, usage = runtime.context, state["usage"]
    messages = [{"role": "system", "content": turn.system}, *history]
    body = {"model": turn.profile.route, "messages": messages, "tools": turn.tools, "tool_choice": choice}
    told = turn.ask(body | {"max_tokens": cap}, max(turn.ends, clock() + LATE))
    [first], took = told["choices"], told["usage"]
    if not took["prompt_tokens"]:  # a turn is bounded by what the gateway counts
        raise ApiError("upstream_error", "the server of the route's model counts no tokens", retryable=False)
    reply = first["message"] | {"finish_reason": first["finish_reason"]}
    if turn.held(len(reply.get("tool_calls") or [])) < 0:
        reply = {"role": "assistant", "content": "", "finish_reason": "crowded"}
    usage = Usage(
        model=told["model"],
        calls=usage.calls + 1,
        prompt_tokens=usage.prompt_tokens + took["prompt_tokens"],
        cached_prompt_tokens=usage.cached_prompt_tokens + (took.get("cached_prompt_tokens") or 0),
        completion_tokens=usage.completion_tokens + took["completion_tokens"],
    )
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
    answer it goes once more, after a cut one with a higher `cap`, which leaves `kept` tokens of the window."""
    turn = runtime.context
    change = asked(runtime, state, history, "none", cap)
    if answers(change["reply"]):
        return change
    reason = why(change["reply"])
    keep(runtime, change["usage"], state["basis"], turn.mark(change["usage"], "again", {"reason": reason}))
    cap = longer(turn, change["size"], kept) if reason == "cut" else cap
    return asked(runtime, state | {"usage": change["usage"]}, history, "none", cap)


def parsed(call: Message) -> dict[str, Any] | None:
    """A call's arguments as they are kept, or None where they are no JSON object that can be."""
    try:
        given = storable(json.loads(call["function"]["arguments"]))
    except ValueError, RecursionError:
        return None
    return given if isinstance(given, dict) else None


def begun(turn: Turn, reply: Message, number: int) -> list[ToolStep]:
    return [
        ToolStep(seq=next(turn.seq), call=number, tool=call["function"]["name"], input=parsed(call) or {})
        for call in reply.get("tool_calls") or []
    ]


def ended(step: ToolStep, result: catalogue.Result, took: int = 0) -> ToolStep:
    told = {"error": result.error, "counts": result.counts, "refs": result.refs, "result_chars": len(result.content)}
    outcome = "error" if result.error else "ok"
    return ToolStep.model_validate(step.model_dump() | told | {"outcome": outcome, "duration_ms": took})


def ran(turn: Turn, call: Message, bound: int) -> tuple[catalogue.Result, int]:
    """What a call came to, within `bound` characters, and its milliseconds. One whose turn is out of time is not
    begun, so that a step ends soon after it."""
    began, limits, name, given = clock(), turn.profile.limits, call["function"]["name"], parsed(call)
    turn.store.look()
    if began > turn.ends:
        return NOT_RUN, 0
    if name not in turn.profile.tools:
        result = catalogue.failed("unknown_tool", f"the tools are {', '.join(turn.profile.tools)}", bound)
    elif given is None:
        result = catalogue.failed("invalid_arguments", "the arguments are not a JSON object", bound)
    else:
        own = limits.read_chars if name == "read" else limits.result_chars
        result = catalogue.run(turn.navigation, name, given, turn.corpus, turn.reader, min(bound, own))
    return result, round((clock() - began) * 1000)


def results(runtime: Runtime[Turn], state: State) -> list[catalogue.Result]:
    """What the last reply's calls came to, in their order, a few run at once. They share the step's bound in equal
    parts, and where there are more than it holds of the smallest, the last are not run (§7.6)."""
    turn, usage, basis = runtime.context, state["usage"], state["basis"]
    calls, steps = state["reply"]["tool_calls"], begun(turn, state["reply"], usage.calls)
    held = turn.held(len(calls))
    share = (turn.room - len(calls) * FRAME - (len(calls) - held) * len(NOT_RUN.content)) // max(1, held)
    found = [NOT_RUN] * len(calls)
    for step in steps[:held]:
        runtime.stream_writer(step)
    with ThreadPoolExecutor(turn.profile.limits.parallel) as pool:
        waited = {pool.submit(ran, turn, call, share): n for n, call in enumerate(calls[:held])}
        try:
            for done in as_completed(waited):
                n, (result, took) = waited[done], done.result()
                keep(runtime, usage, basis, ended(steps[n], result, took))
                found[n] = result
        except BaseException:  # the turn is over: a call that still waits is not begun
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    keep(runtime, usage, basis, *(ended(step, NOT_RUN) for step in steps[held:]))
    return found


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
    elif (near := turn.near(usage)) - state["noticed"]:
        change["noticed"] = state["noticed"] | near
        marks.append(turn.mark(usage, "notice", {f"{name}_left": left for name, left in turn.left(usage).items()}))
        lines = [*lines, prompt.LEFT.format(**turn.left(usage))]
    keep(runtime, usage, state["basis"], *marks)
    said = "\n".join(lines)
    if more and said:  # a message of its own after the results would teach the model to end its turn there (§6.3)
        more = [*more[:-1], more[-1] | {"content": f"{more[-1]['content']}\n\n{said}"}]
    elif said:
        more = [{"role": "user", "content": said}]
    return change | {"history": more, "size": size + turn.tokens(len(said))}


# The nodes.


def opened(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """A context of its own: the turn's first, or the one after the notes of a hand-off."""
    turn = runtime.context
    if state["last"]:
        mark = turn.mark(state["usage"], "handoff", {"tokens": state["size"]})
        keep(runtime, state["usage"], state["basis"], mark)
    opening = prompt.QUESTION.format(question=turn.question)
    return {"history": Overwrite([{"role": "user", "content": opening}]), "last": ""}


def model(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """One call of the model. A reply that is nothing is left out, as if it had not been asked for."""
    change = asked(runtime, state, state["history"], "auto", state["cap"])
    if nothing(change["reply"]):
        return change
    output = runtime.context.profile.limits.output_tokens
    return change | {"history": [back(change["reply"])], "missed": False, "cap": output}


def again(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """A reply that was nothing is asked for once more, as a step like any other: a cut one with a higher cap, that
    leaves room for the results of its calls, an answer and its repair; another after a line of the loop's own."""
    turn, limits, reason = runtime.context, runtime.context.profile.limits, why(state["reply"])
    if state["missed"]:
        raise no_answer()
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "again", {"reason": reason}))
    lines = {"cut": [], "empty": [prompt.EMPTY], "crowded": [prompt.CROWDED]}[reason]
    change = onward(state, runtime, [], lines)
    kept = turn.tokens(limits.step_chars + REPAIR) + 2 * limits.output_tokens
    cap = longer(turn, change["size"], kept) if reason == "cut" else limits.output_tokens
    return change | {"missed": True, "cap": cap}


def tools(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The results of the last reply's calls, each naming its call, and whether the graph moved on meanwhile."""
    turn, usage, before = runtime.context, state["usage"], state["basis"]
    found, calls = results(runtime, state), state["reply"]["tool_calls"]
    lines = [prompt.CROWDED] if turn.held(len(calls)) < len(calls) else []
    read = [Basis.model_validate(result.basis) for result in found if result.basis]
    basis = max(read, key=lambda one: one.epoch or 0, default=before)
    if before and basis and basis != before:
        keep(runtime, usage, basis, turn.mark(usage, "basis", {"before": before.epoch, "epoch": basis.epoch}))
        lines.append(prompt.MOVED)
    more = [
        {"role": "tool", "tool_call_id": call["id"], "content": result.content, "is_error": result.error is not None}
        for call, result in zip(calls, found, strict=True)
    ]
    return onward(state | {"basis": basis}, runtime, more, lines) | {"basis": basis}


def notes(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The reply that writes the notes. A graph's call in it is not run: what it read would be left behind at once.
    ponytail: a turn has no notes yet (A5.7), so no call is run."""
    turn, usage = runtime.context, state["usage"]
    steps: list[Step] = [ended(step, NOT_RUN) for step in begun(turn, state["reply"], usage.calls)]
    over = turn.over(usage) if state["last"] == "handoff" else None  # a fresh context would have no step left
    if over:
        steps.append(turn.mark(usage, "budget", {"budget": over}))
    keep(runtime, usage, state["basis"], *steps)
    return {"last": "budget"} if over else {}


def answer(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer at a budget's end, from a context of its own, with room kept for its repair."""
    turn, output = runtime.context, runtime.context.profile.limits.output_tokens
    history = [{"role": "user", "content": f"{prompt.QUESTION.format(question=turn.question)}\n\n{prompt.ANSWER}"}]
    change = final(runtime, state, history, output, turn.tokens(REPAIR) + output)
    if not answers(change["reply"]):
        raise no_answer()
    return change | {"history": Overwrite([*history, back(change["reply"])])}


def check(state: State, runtime: Runtime[Turn]) -> Command[Literal["repair", "__end__"]]:
    """The turn's answer, kept once each of its marks names what the session's tools gave (§7.5). One that does not is
    repaired once; what fails after that is taken out, and the answer says so."""
    turn = runtime.context
    found = Ledger(turn.store.refs()).checked(state["reply"]["content"])
    if found.failed and not state["failed"]:
        return Command(goto="repair", update={"failed": found})
    if state["failed"] and found.bare:  # the marks came back without their answer
        found = state["failed"]
    given = Answer(
        text=found.text,
        citations=found.citations,
        grounded=not found.failed,
        removed=len(found.failed),
        partial=state["last"] == "budget",
    )
    turn.store.answered(given)
    runtime.stream_writer(given)
    return Command(goto="__end__")


def repair(state: State, runtime: Runtime[Turn]) -> dict[str, Any]:
    """The answer written once more by a model that is told which of its marks failed. Where that gives none, or the
    gateway fails, the first one stays."""
    turn, failed = runtime.context, state["failed"]
    assert failed
    keep(runtime, state["usage"], state["basis"], turn.mark(state["usage"], "repair", {"failed": len(failed.failed)}))
    faults = catalogue.clipped(failed.faults(), REPAIR - FRAME - len(prompt.REPAIR))
    history = [*state["history"], {"role": "user", "content": prompt.REPAIR.format(faults=faults)}]
    cap = longer(turn, state["size"] + turn.tokens(REPAIR), 0)  # the answer may have needed as much
    try:
        change = final(runtime, state, history, cap, 0)
    except ApiError, JobFailed:  # of the gateway: an answer is not lost for its marks
        return {}
    return change if answers(change["reply"]) else {}


def after_model(state: State) -> str:
    if answers(state["reply"]):
        return "check"
    if state["last"]:
        return "notes"
    return "again" if nothing(state["reply"]) else "tools"


def after_notes(state: State) -> str:
    return "opened" if state["last"] == "handoff" else "answer"


def no_answer() -> ApiError:
    return ApiError("upstream_error", "the model gave no answer twice in a row", {"reason": "no_answer"})


def graph() -> Any:
    built = StateGraph(State, context_schema=Turn)
    for node in (opened, model, again, tools, notes, answer, check, repair):
        built.add_node(node.__name__, node)
    built.add_edge(START, "opened")
    edges = (("opened", "model"), ("again", "model"), ("tools", "model"), ("answer", "check"), ("repair", "check"))
    for before, after in edges:
        built.add_edge(before, after)
    built.add_conditional_edges("model", after_model, ["check", "notes", "again", "tools"])
    built.add_conditional_edges("notes", after_notes, ["opened", "answer"])
    return built.compile()


GRAPH = graph()


def run(turn: Turn) -> Iterator[Step | Answer]:
    """The rows of the turn's transcript as they are made, a call's also as it begins, and its answer last. A turn that
    fails raises: `ApiError` or the gateway's `JobFailed`, or what the store raises of a turn that runs no longer."""
    start = {"history": [], "size": 0, "cap": turn.profile.limits.output_tokens, "reply": {}, "missed": False}
    start |= {"last": "", "failed": None, "noticed": frozenset(), "usage": Usage(), "basis": None}
    backstop = {"recursion_limit": 3 * turn.profile.budget.steps + 10}  # above what the budget allows, never the bound
    yield from GRAPH.stream(start, context=turn, stream_mode="custom", config=backstop)
