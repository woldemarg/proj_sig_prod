"""What a context opens with (docs/agent/04 §7.4): the question, the session's notes and its earlier turns, each part
within the characters that the profile's rules count for it (§3.2), its title among them."""

from collections.abc import Iterable, Sequence
from itertools import accumulate
from typing import NamedTuple

from ig_agent import prompt
from ig_agent.catalogue import DATED
from ig_agent.profile import LOG_TAIL, NOTE, Context
from ig_agent.transcript import Answer, State, ToolStep
from ig_agent.workspace import INCLUDED, PLAN, Workspace, entry

LAST = 10  # calls of the log that a fresh context is shown, as many of them as fit
TITLED = 40  # characters of a part that its title takes


class Earlier(NamedTuple):
    """A turn of the session before this one."""

    question: str
    state: State
    answer: Answer | None


def cut(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[: most - 6]}… (cut)"


def part(title: str, text: str, most: int) -> str:
    return cut(f"# {title}\n\n{text}", most) if text else ""


def first(rows: Sequence[str], most: int) -> str:
    """The first of the lines `rows`, as many as `most` characters hold."""
    ends = accumulate(len(row) + 1 for row in rows)
    return "\n".join(row for row, end in zip(rows, ends, strict=True) if end <= most)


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
    lines = [f"- {cut(' '.join(turn.question.split()), 160)} ({turn.state})" for turn in turns if turn is not last]
    others = first(lines, left)
    return "\n\n".join([*rows, *([f"Asked too:\n{others}"] if others else [])])


def kept(
    question: str, notes: Workspace, earlier: Iterable[Earlier], log: Iterable[ToolStep], context: Context
) -> list[str]:
    """What every context has; `log` is the calls before it, where a turn goes on or ends in a fresh one."""
    return [
        prompt.QUESTION.format(question=question),
        part("Your notes, index.md", notes.index(context.index_chars - TITLED), context.index_chars),
        part("Your plan, plan.md", notes.notes[PLAN].body, NOTE),
        part("Earlier in this conversation", recalled(earlier, context.recall_chars), context.recall_chars),
        part("Your last calls", first([*map(entry, log)], LOG_TAIL - TITLED), LOG_TAIL),
    ]


def opening(
    question: str,
    card: str,
    nearest: str,
    notes: Workspace,
    earlier: Iterable[Earlier],
    context: Context,
) -> str:
    """The first message of a turn; `card` is the top of the map, and `nearest` the passages read before it."""
    asked, *others = kept(question, notes, earlier, [], context)
    top = part("The top of the map", card, context.card_chars)
    read = part("The passages nearest to the question", nearest, context.nearest_chars)
    return "\n\n".join(filter(None, [asked, top, *others, read]))


def reopening(
    question: str,
    card: str,
    notes: Workspace,
    earlier: Iterable[Earlier],
    log: Iterable[ToolStep],
    context: Context,
    most: int,
) -> str:
    """The first message of a context that goes on from the notes, within `most` characters: the notes whole, as many as
    half of the room holds, so that as much is left to read in, and the top of the map where it fits beside them."""
    asked, *others = kept(question, notes, earlier, log, context)
    room = most - sum(len(one) + 2 for one in (asked, *others))
    at_hand = part("Your notes", notes.at_hand(room // 2 - TITLED), room // 2)
    top = part("The top of the map", card, context.card_chars)
    top = top if len(top) + len(at_hand) + 4 <= room else ""
    return "\n\n".join(filter(None, [asked, top, *others, at_hand]))


def noting(question: str, earlier: Iterable[Earlier], given: str, context: Context) -> str:
    """The message that a context's notes are written from: what the tools gave it, and nothing else of it."""
    before = part("Earlier in this conversation", recalled(earlier, context.recall_chars), context.recall_chars)
    asked = prompt.QUESTION.format(question=question)
    return "\n\n".join(filter(None, [asked, before, f"# What you have read\n\n{given}", prompt.NOTE_DOWN]))


def closing(
    question: str,
    notes: Workspace,
    earlier: Iterable[Earlier],
    log: Iterable[ToolStep],
    context: Context,
    passages: str = "",
    draft: str = "",
) -> str:
    """The message that an answer is written from: the notes, and the `passages` that the turn read, by document; the
    `draft` is what the model wrote with all of it far above. Where the notes outgrow their room, the first of them
    stay: the last were written from the passages that stand beside them."""
    at_hand = part("Your notes", notes.at_hand(context.notes_chars - TITLED, oldest=True), context.notes_chars)
    parts = [*kept(question, notes, earlier, log, context), at_hand]
    if not passages and not draft:
        return "\n\n".join(filter(None, [*parts, prompt.ANSWER]))
    keeping = ", and keep what your draft has right" if draft else ", and say what is missing in it"
    what = " and ".join(filter(None, [at_hand and "your notes", passages and "the passages"])) or "it"
    read = [
        passages and f"# The passages that you have read\n\n{passages}",
        draft and f"# Your draft of the answer\n\n{draft}",
    ]
    return "\n\n".join(filter(None, [*parts, *read, prompt.WHOLE.format(what=what, keeping=keeping), DATED]))
