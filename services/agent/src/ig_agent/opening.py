"""What a context opens with (docs/agent/04 §7.4): the question, the session's notes and its earlier turns, each part
within the characters that the profile's rules count for it (§3.2), its title among them."""

from collections.abc import Iterable
from typing import NamedTuple

from ig_agent import prompt
from ig_agent.profile import LOG_TAIL, NOTE, Context
from ig_agent.transcript import Answer, State, ToolStep
from ig_agent.workspace import INCLUDED, PLAN, Workspace, entry

LAST = 10  # calls of the log that a fresh context is shown


class Earlier(NamedTuple):
    """A turn of the session before this one."""

    question: str
    state: State
    answer: Answer | None


def cut(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[: most - 6]}… (cut)"


def part(title: str, text: str, most: int) -> str:
    return cut(f"# {title}\n\n{text}", most) if text else ""


def recalled(earlier: Iterable[Earlier], most: int) -> str:
    """The session's turns before this one, the last first: of the last that was answered the question and the answer,
    cut at half of `most`, and of the others a line each, as many as fit."""
    turns = [*earlier]
    last = next((turn for turn in turns if turn.answer), None)
    rows = []
    if last and last.answer:
        titles = {one.path: one.title for one in last.answer.inclusions}
        text = INCLUDED.sub(lambda mark: f"{mark[0]} ({titles.get(mark[1], 'a note')})", last.answer.text)
        rows += [f"Asked: {cut(last.question, most // 4)}", f"Answered: {cut(text, most // 2)}"]
    left = most - sum(len(row) + 2 for row in rows) - 60  # the titles of the two parts
    lines = []
    for turn in turns:
        line = f"- {cut(' '.join(turn.question.split()), 160)} ({turn.state})"
        if turn is not last and (left := left - len(line) - 1) >= 0:
            lines.append(line)
    return "\n\n".join([*rows, *(["\n".join(["Asked too:", *lines])] if lines else [])])


def kept(question: str, notes: Workspace, earlier: Iterable[Earlier], context: Context) -> list[str]:
    return [
        prompt.QUESTION.format(question=question),
        part("Your notes, index.md", notes.index(context.index_chars - 40), context.index_chars),
        part("Your plan, plan.md", notes.notes[PLAN].body, NOTE),
        part("Earlier in this conversation", recalled(earlier, context.recall_chars), context.recall_chars),
    ]


def opening(
    question: str, notes: Workspace, earlier: Iterable[Earlier], log: Iterable[ToolStep], context: Context
) -> str:
    """The first message of a context; `log` is the calls before it, where a turn goes on in a fresh one."""
    calls = part("Your last calls", "\n".join(map(entry, log)), LOG_TAIL)
    return "\n\n".join(filter(None, [*kept(question, notes, earlier, context), calls]))


def closing(question: str, notes: Workspace, earlier: Iterable[Earlier], context: Context) -> str:
    """The message that the answer at a budget's end is written from."""
    at_hand = part("Your notes", notes.at_hand(context.notes_chars - 40), context.notes_chars)
    return "\n\n".join(filter(None, [*kept(question, notes, earlier, context), at_hand, prompt.ANSWER]))
