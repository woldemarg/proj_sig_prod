"""The `agent` profile (docs/agent/04 §3.1) and its fit to the window of the route it names (§3.2): a profile that does
not fit starts no turn, so that nothing a tool returns can pass the window later."""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, NonNegativeInt, PositiveInt

from ig_agent.catalogue import TOOLS
from ig_agent.results import LEAST

# Characters at most: a question, a note's body, the last calls in a context, the request to repair an answer.
QUESTION, NOTE, LOG_TAIL, REPAIR = 2000, 8000, 1000, 1200


def offered(tools: list[str]) -> list[str]:
    if unknown := {*tools} - {*TOOLS, "notes"}:
        raise ValueError(f"no tool {', '.join(sorted(unknown))}")
    if "notes" not in tools:  # a fresh context, and the answer at a budget's end, start from them
        raise ValueError("the tools have `notes` among them")
    return tools


class Prompt(BaseModel):
    version: Literal[1, 2]  # of `ig_agent.prompt.SYSTEM`


class Budget(BaseModel):
    steps: Annotated[int, Field(ge=3)]  # a step, the request that writes down what was read, the answer
    seconds: PositiveInt
    tokens: PositiveInt
    notice: Annotated[float, Field(gt=0, le=1)]  # the share of any of the three at which the model is told


class Limits(BaseModel):
    result_chars: Annotated[int, Field(ge=LEAST)]
    read_chars: Annotated[int, Field(ge=LEAST)]
    step_chars: Annotated[int, Field(ge=2 * LEAST)]
    describe_seconds: PositiveInt
    parallel: PositiveInt
    output_tokens: PositiveInt


class Context(BaseModel):
    handoff_tokens: PositiveInt
    chars_per_token: Annotated[float, Field(gt=0)]
    card_chars: Annotated[int, Field(ge=2 * LEAST)]
    index_chars: PositiveInt
    notes_chars: PositiveInt
    recall_chars: PositiveInt
    nearest_chars: NonNegativeInt = 0  # of the passages nearest to the question, which a turn opens with
    rewrite: bool = False  # an answer is written once more, from the passages that its context read
    places: NonNegativeInt = 0  # of the map that a turn is told its question sits in, and keeps its plan over
    leads: bool = False  # the loop's lines lead to the map as well
    late: bool = False  # the places stand after the first results in place of the opening
    marked: bool = False  # a place of which no description is written is marked as such
    look_on: bool = False  # an answer that leaves a part of the question, or what was looked for unread, is sent back


class Profile(BaseModel):
    route: str
    prompt: Prompt
    tools: Annotated[list[str], AfterValidator(offered)]
    budget: Budget
    limits: Limits
    context: Context

    def unfit(self, window: int, most: int, fixed: int) -> dict[str, Any] | None:
        """The first rule of §3.2 that fails on a route of `window` tokens whose replies are at most `most`, with its
        numbers, or None. `fixed` is the length of the tools and the system text in characters."""
        context, limits, rate = self.context, self.limits, self.context.chars_per_token
        reply, step, first = limits.output_tokens, limits.step_chars / rate, fixed / rate
        asked = QUESTION + NOTE + context.index_chars + context.recall_chars  # the plan is a note
        repair = REPAIR / rate
        rules = (
            (context.handoff_tokens + step + 3 * reply + repair, window),
            (
                first + (asked + context.card_chars + context.nearest_chars + LOG_TAIL) / rate + step + reply,
                context.handoff_tokens,
            ),
            (first + (asked + context.notes_chars + LOG_TAIL) / rate + 2 * reply + repair, window),
            (reply, most),
        )
        for rule, (needs, holds) in enumerate(rules, 1):
            if needs > holds:
                return {"rule": rule, "needs": round(needs), "holds": holds}
        return None
