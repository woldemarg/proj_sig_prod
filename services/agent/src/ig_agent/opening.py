"""What a context opens with (docs/agent/04 §7.4): the question, the session's notes and its earlier turns, each part
within the characters that the profile's rules count for it (§3.2), its title among them."""

from collections.abc import Iterable, Sequence
from itertools import accumulate

from ig_agent import prompt
from ig_agent.catalogue import DATED
from ig_agent.profile import LOG_TAIL, NOTE, Context
from ig_agent.transcript import Earlier, ToolStep
from ig_agent.workspace import Workspace, entry, told, whole

LAST = 10  # calls of the log that a fresh context is shown, as many of them as fit
TITLED = 40  # characters of a part that its title takes
ANSWERED = "Question {n}: {question}\n\nAnswer {n}: {answer}"


def cut(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[: most - 6]}… (cut)"


def part(title: str, text: str, most: int) -> str:
    return cut(f"# {title}\n\n{text}", most) if text else ""


def first(rows: Sequence[str], most: int) -> str:
    """The first of the lines `rows`, as many as `most` characters hold."""
    ends = accumulate(len(row) + 1 for row in rows)
    return "\n".join(row for row, end in zip(rows, ends, strict=True) if end <= most)


def recalled(earlier: Sequence[Earlier], most: int, opened: str = "") -> str:
    """The session's turns before this one, by their numbers: of the last that was answered the question and the answer,
    cut at half of `most`; a line for each of the others, as many of the last ones as fit; and in the place of its line
    each answer that fits whole, the last first. What room is left then goes to what was cut and to the notes that the
    answers included, which stand as marks before. A request with tools is told how one that is not here is `opened`."""
    if not earlier:
        return ""
    title, lines = prompt.EARLIER + opened, dict[int, str]()
    for n, turn in enumerate(earlier, 1):
        state = "" if turn.answer else f" ({turn.state})"
        lines[n] = f"{n}. {cut(' '.join(turn.question.split()), 160)}{state}"
    answers = {n: (turn.question, turn.answer) for n, turn in enumerate(earlier, 1) if turn.answer}
    left, shown = most - len(title) - 80, dict[int, str]()  # less the line of the rest
    if answers:
        n, (asked, answer) = [*answers.items()][-1]
        shown[n] = ANSWERED.format(n=n, question=cut(asked, most // 4), answer=cut(told(answer), most // 2))
        left -= len(shown[n]) + 2
        del lines[n]
    fit = sum(end <= left for end in accumulate(len(line) + 1 for line in reversed(lines.values())))
    rest = [f"({len(lines) - fit} earlier ones are left out here)"] if fit < len(lines) else []
    lines = {n: lines[n] for n in [*lines][len(lines) - fit :]}
    left -= sum(len(line) + 1 for line in lines.values())
    for n, (asked, answer) in reversed(answers.items()):
        text = ANSWERED.format(n=n, question=asked, answer=told(answer))
        if n in lines and len(text) + 1 - len(lines[n]) <= left:
            left -= len(text) + 1 - len(lines.pop(n))
            shown[n] = text
    for n in sorted(shown, reverse=True):
        asked, answer = answers[n]
        text = ANSWERED.format(n=n, question=asked, answer=whole(answer.text, answer.inclusions))
        if len(text) - len(shown[n]) <= left:
            left -= len(text) - len(shown[n])
            shown[n] = text
    return "\n\n".join(filter(None, [title, "\n".join([*rest, *lines.values()]), *(shown[n] for n in sorted(shown))]))


def kept(
    question: str,
    notes: Workspace,
    earlier: Sequence[Earlier],
    log: Iterable[ToolStep],
    context: Context,
    opened: str,
) -> list[str]:
    """What every context has; `log` is the calls before it, where a turn goes on or ends in a fresh one."""
    return [
        prompt.QUESTION.format(question=question),
        part("Your notes, index.md", notes.index(context.index_chars - TITLED), context.index_chars),
        part("Your plan, plan.md", notes.plan(), NOTE),
        part("Earlier in this conversation", recalled(earlier, context.recall_chars, opened), context.recall_chars),
        part("Your last calls", first([*map(entry, log)], LOG_TAIL - TITLED), LOG_TAIL),
    ]


def opening(
    question: str,
    card: str,
    nearest: str,
    notes: Workspace,
    earlier: Sequence[Earlier],
    context: Context,
) -> str:
    """The first message of a turn; `card` is the top of the map, and `nearest` the passages read before it."""
    asked, *others = kept(question, notes, earlier, [], context, prompt.OPENED)
    top = part("The top of the map", card, context.card_chars)
    read = part("The passages nearest to the question", nearest, context.nearest_chars)
    return "\n\n".join(filter(None, [asked, top, *others, read]))


def reopening(
    question: str,
    card: str,
    notes: Workspace,
    earlier: Sequence[Earlier],
    log: Iterable[ToolStep],
    context: Context,
    most: int,
) -> str:
    """The first message of a context that goes on from the notes, within `most` characters: the notes whole, as many as
    half of the room holds, so that as much is left to read in, and the top of the map where it fits beside them."""
    asked, *others = kept(question, notes, earlier, log, context, prompt.OPENED)
    room = most - sum(len(one) + 2 for one in (asked, *others))
    at_hand = part("Your notes", notes.at_hand(room // 2 - TITLED), room // 2)
    top = part("The top of the map", card, context.card_chars)
    top = top if len(top) + len(at_hand) + 4 <= room else ""
    return "\n\n".join(filter(None, [asked, top, *others, at_hand]))


def noting(question: str, earlier: Sequence[Earlier], given: str, context: Context) -> str:
    """The message that a context's notes are written from: what the tools gave it, and nothing else of it."""
    before = part("Earlier in this conversation", recalled(earlier, context.recall_chars), context.recall_chars)
    asked = prompt.QUESTION.format(question=question)
    return "\n\n".join(filter(None, [asked, before, f"# What you have read\n\n{given}", prompt.NOTE_DOWN]))


def closing(
    question: str,
    notes: Workspace,
    earlier: Sequence[Earlier],
    log: Iterable[ToolStep],
    context: Context,
    passages: str = "",
    draft: str = "",
    places: str = "",
) -> str:
    """The message that an answer is written from: the notes, and the `passages` that the turn read, by document, with
    the `places` of them on the map; the `draft` is what the model wrote with all of it far above. Where the notes
    outgrow their room, the first of them stay: the last were written from the passages that stand beside them."""
    at_hand = part("Your notes", notes.at_hand(context.notes_chars - TITLED, oldest=True), context.notes_chars)
    parts = [*kept(question, notes, earlier, log, context, ""), at_hand]
    if not passages and not draft:
        return "\n\n".join(filter(None, [*parts, places, prompt.ANSWER]))
    keeping = prompt.DRAFTED if draft else ", and say what is missing in it"
    what = " and ".join(filter(None, [at_hand and "your notes", passages and "the passages"])) or "it"
    read = [
        passages and f"# The passages that you have read\n\n{passages}",
        places,
        draft and f"# Your draft of the answer\n\n{draft}",
    ]
    return "\n\n".join(filter(None, [*parts, *read, prompt.WHOLE.format(what=what, keeping=keeping), DATED]))
