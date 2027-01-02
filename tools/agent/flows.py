"""The reference flows of the agent (docs/agent/05-reference-flows.md) carried out by a script over a served corpus,
with the tools of `ig_agent.catalogue` alone and no model: the second inner gate of A5 (docs/reports/agent-service.md).

    IG_API_URL=<proxy> IG_API_TOKEN=<reader's> python flows.py <corpus> <profile> ...

A flow takes what it needs from the results a model would read, cut as the profile's bounds cut them, and stops where a
result does not hold what its next step is asked with. The subjects are drawn from the corpus by a fixed seed.

Prints counts and seconds, no name, title or text of the corpus's; exits 1 when a walk is not carried out, or a call is
refused for its arguments or passes its bound.
"""

import json
import os
import random
import re
import sys
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from importlib.resources import files
from statistics import median
from typing import Any, NamedTuple

import httpx
from ig_agent import catalogue
from ig_agent.loop import fixed, shared
from ig_agent.navigation import Navigation, Reader
from ig_agent.opening import TITLED
from ig_agent.profile import Profile

SEED, SUBJECTS = 20261225, 3  # subjects a flow
VISITED, NAMES, PARTS = 3, 5, 20  # domains a sweep enters; names a scope takes; words a `text` clause holds
WINDOWS = {"window-200k": 200_000, "window-64k": 64_000, "window-32k": 32_000}  # tokens, a profile's smallest route
OUTPUT = 8192  # tokens of a reply, by the shipped route

Json = dict[str, Any]
Asked = tuple[str, Json]


class Stuck(Exception):
    """A step's results do not hold what the next one is asked with."""


class Took(NamedTuple):
    """A call: its tool, with a facet's dimension; its seconds; why it failed; whether it says it was cut; its result's
    characters, and the most it was given."""

    tool: str
    seconds: float
    error: str | None
    cut: bool
    chars: int
    bound: int


def every(*clauses: Json) -> Json:
    return {"all": [*clauses]}


def within(*refs: str) -> Json:
    return {"in": [*refs]}


def mentions(*refs: str, **more: str) -> Json:
    return {"mentions": [*refs]} | more


def words(text: str) -> list[str]:
    """The beginnings of a text's words, as a `text` clause takes them: a stem finds a word's forms."""
    return [word[: max(4, len(word) - 2)] for word in re.findall(r"[^\W\d_]{4,}", text)][:PARTS]


def designations(texts: Iterable[str], but: str) -> list[str]:
    """The parts that some passages list, as a reader without a model can tell them: words that hold a digit and a
    letter, then those that open with a capital inside a sentence; none of the words of `but`."""
    text = " ".join(texts)
    coded = re.findall(r"\b(?=[\w/.-]*\d)(?=[\w/.-]*[^\W\d_])[\w/.-]{3,40}\b", text)
    capital = re.findall(r"(?<=[^\W\d_] )[^\W\d_a-zа-яіїєґ][^\W\d_]{4,}", text)
    left = [word for word in dict.fromkeys(coded + capital) if word.lower() not in but.lower()]
    return left[:PARTS]


class Walk:
    """One flow over one subject: its steps, each some calls at once within the bounds of the profile."""

    def __init__(self, run: Callable[..., Any], profile: Profile) -> None:
        self.run, self.limits, self.card_chars = run, profile.limits, profile.context.card_chars - TITLED
        self.steps = 0
        self.took: list[Took] = []

    def call(self, name: str, arguments: Json, bound: int) -> Json:
        began = time.monotonic()
        result = self.run(name, arguments, bound=bound)
        seconds, answer = time.monotonic() - began, json.loads(result.content)
        tool = f"{name} by {arguments['by']}" if name == "facet" else name
        error = result.error["code"] if result.error else None
        self.took.append(Took(tool, seconds, error, "cut" in answer, len(result.content), bound))
        return dict(answer)

    def card(self) -> Json:
        return self.call("map", {}, self.card_chars)

    def step(self, *calls: Asked) -> list[Json]:
        """The answers to `calls` as the loop runs those of one reply (`ig_agent.loop.results`), those that a step does
        not hold asked again in the next; a failure among them holds nothing."""
        self.steps += 1
        held, share = shared(self.limits, len(calls))
        run, left = calls[:held], calls[held:]
        bounds = [min(share, self.limits.read_chars if name == "read" else self.limits.result_chars) for name, _ in run]
        with ThreadPoolExecutor(self.limits.parallel) as pool:
            answers = [*pool.map(self.call, *zip(*run, strict=True), bounds)]
        return answers + (self.step(*left) if left else [])


def need(what: str, found: list[Any]) -> list[Any]:
    if not found:
        raise Stuck(what)
    return found


def refs(answer: Json, name: str = "items") -> list[str]:
    return [one["ref"] for one in answer.get(name, [])]


def texts(answer: Json) -> list[str]:
    return [text for one in answer.get("extracts", []) for text in one["text"].values()]


def chunks(*answers: Json) -> list[str]:
    return [ref for answer in answers for one in answer.get("extracts", []) for ref in one["text"]]


def facet(by: str, scope: Json, **more: Any) -> Asked:
    return "facet", {"by": by, "scope": scope} | more


def read(scope: Json | None = None, **more: Any) -> Asked:
    return "read", ({"scope": scope} if scope else {}) | more


def forms(walk: Walk, name: str, more: Iterable[Asked] = ()) -> tuple[list[str], list[Json]]:
    """The entities that carry a name, those whose form it is before the others, and what `more`, asked beside, gave."""
    found, *others = walk.step(("find_entities", {"name": name}), *more)
    exact = [one["ref"] for one in found.get("entities", []) if one["match"] == "exact"]
    return need("no entity", exact or refs(found, "entities"))[:NAMES], others


# The flows, by the sections of the document. Each takes a subject: a name with its type, a type, or some words.


def sweep_by_type(walk: Walk, label: str) -> None:  # 3
    kinds = {one["ref"]: one.get("entities", {}).get(label, {}).get("density", 0) for one in walk.card()["nodes"]}
    order = need("no domain with the type", sorted(filter(kinds.get, kinds), key=lambda ref: -kinds[ref]))
    read_in = []
    for domain in order[:VISITED]:
        here = within(domain)
        *_, names = walk.step(
            ("describe", {"node_ref": domain}),
            ("map", {"parent": domain}),
            facet("entity", every(here), labels=[label]),
        )
        top = mentions(*need("no name in the domain", refs(names))[:NAMES])
        documents, _ = walk.step(facet("document", every(here, top)), facet("entity", every(here, top)))
        [text] = walk.step(read(every(here, top), refs=need("no document", refs(documents))[:3]))
        read_in += texts(text)
        walk.step(("neighbors", {"node_ref": domain}), facet("community", every(top), level=2))
    need("no text", read_in)


def sweep_by_subject(walk: Walk, subject: str) -> None:  # 3.1
    walk.card()
    near, _ = walk.step(
        ("find_nodes", {"query": subject}),
        ("find_nodes", {"query": subject, "level": 2}),
    )
    topics = within(*need("no topic", refs(near, "nodes"))[:NAMES])
    spread, documents = walk.step(
        facet("community", every(topics), level=2),
        facet("document", every(topics, {"text": need("no word", words(subject))})),
    )
    leading = refs(documents)[:3]
    read_in = []
    for domain in need("no domain", refs(spread))[:VISITED]:
        here = every(within(domain), topics)
        text, _ = walk.step(read(here, **({"refs": leading} if leading else {})), facet("entity", here))
        read_in += texts(text)
    need("no text", read_in)


def sweep_by_question(walk: Walk, question: str) -> None:  # 3.2
    seen = {one["ref"] for one in walk.card()["nodes"]}
    [near] = walk.step(("find_nodes", {"query": question, "level": 2}))
    asked = need("no domain", refs(near, "nodes"))[:8]
    probe: Json = {"query": question, "mode": "bridge", "reach": "corpus"}
    found = walk.step(*(("search", probe | {"scope": every(within(domain))}) for domain in asked))
    best = [[one["ref"] for one in one["results"] if one["in_scope"]][:2] for one in found if one.get("results")]
    away = [one["ref"] for one in found for one in one.get("results", []) if not one["in_scope"]]
    leading = [ref for two in need("no passage", best) for ref in two]
    outside = [facet("community", every(within(*dict.fromkeys(away))), level=2)] if away else []
    borders = [("neighbors", {"node_ref": domain}) for domain in asked[:VISITED]]
    text, *others = walk.step(read(refs=leading), *borders, *outside)
    need("no text", texts(text))
    onward = [ref for ref in (refs(others[-1]) if outside else []) if ref in seen and ref not in asked][:1]
    for domain in onward:
        walk.step(("describe", {"node_ref": domain}), ("search", probe | {"scope": every(within(domain))}))


def profile(walk: Walk, subject: tuple[str, str]) -> None:  # 4
    name, label = subject
    walk.card()
    taken, _ = forms(walk, name)
    here = every(mentions(*taken))
    apart = every({"text": need("no word", words(name))}, {"not": mentions(*taken, link="any")})
    walk.step(
        *(
            one
            for ref in taken[:3]
            for one in (
                facet("community", every(mentions(ref)), level=2),
                facet("entity", every(mentions(ref)), labels=[label], order="of_item"),
            )
        ),
        facet("community", apart, level=2),
    )
    beside, _, places, documents = walk.step(
        facet("entity", here),
        facet("label", here),
        facet("community", here, level=1),
        facet("document", here),
    )
    need("no document", refs(documents))
    walk.step(*(("describe", {"node_ref": ref}) for ref in need("no community", refs(places))[:3]))
    others = [ref for ref in refs(beside) if ref not in taken][:2]
    both = [every(mentions(*taken), mentions(other)) for other in others]
    if both:
        walk.step(*(facet("document", scope) for scope in both))
        need("no text", [one for text in walk.step(*map(read, both)) for one in texts(text)])
    [found] = walk.step(("search", {"query": name, "scope": here}))
    need("no passage", refs(found, "results"))


def overview(walk: Walk, _: None) -> None:  # 5.1
    domains = need("no domain", refs(walk.card(), "nodes"))
    walk.step(*(("describe", {"node_ref": domain}) for domain in domains[:VISITED]))
    [parts] = walk.step(("map", {"parent": domains[0]}))
    said = walk.step(*(("describe", {"node_ref": ref}) for ref in need("no part", refs(parts, "nodes"))[:VISITED]))
    need("nothing said of a part", [one for one in said if one.get("text") or one.get("terms")])


def focused(walk: Walk, question: str) -> None:  # 5.2
    walk.card()
    [found] = walk.step(("search", {"query": question}))
    leading = need("no passage", refs(found, "results"))[:3]
    text, _ = walk.step(read(refs=leading), facet("community", every(within(*leading))))
    need("no text", texts(text))


def follow_up(walk: Walk, subject: tuple[str, str]) -> None:  # 5.3, from the scope a note of the first turn would hold
    name, _ = subject
    walk.card()
    taken, _ = forms(walk, name)
    before, places = walk.step(read(every(mentions(*taken))), facet("community", every(mentions(*taken)), level=2))
    narrowed = every(mentions(*taken), within(need("no domain", refs(places))[0]))
    if known := chunks(before)[:100]:
        narrowed["all"].append({"not": within(*known)})
    found, more = walk.step(("search", {"query": name, "scope": narrowed}), read(narrowed))
    if known and not refs(found, "results"):  # the first turn read all there is
        return
    need("no text", texts(more))


def chain(walk: Walk, subject: tuple[str, str]) -> None:  # 5.4
    about, label = subject
    walk.card()
    near, found = walk.step(("find_nodes", {"query": about}), ("search", {"query": about}))
    topic = need("no topic", refs(near, "nodes"))[0]
    [text] = walk.step(read(refs=need("no passage", refs(found, "results"))[:3]))
    named = {"text": need("no part", designations(texts(text), about))}
    _, documents, _ = walk.step(
        facet("community", every(named), level=2),
        facet("document", every(named, {"not": within(topic)})),
        facet("entity", every(named), labels=[label]),
    )
    theirs = within(*need("no document that names a part", refs(documents))[:10])
    names, _ = walk.step(facet("entity", every(theirs), labels=[label]), read(every(theirs, named)))
    who = mentions(*need("no name in those documents", refs(names))[:NAMES])
    ties, _, _ = walk.step(
        read(every(theirs, who)),
        ("search", {"query": about, "scope": every(theirs)}),
        facet("document", every(who | {"link": "any"})),
    )
    need("no text", texts(ties))


def roster(walk: Walk, subject: tuple[str, str]) -> None:  # 5.5
    name, label = subject
    walk.card()
    stems = need("no word", words(name))
    more = (
        ("find_nodes", {"query": name, "level": 2}),
        facet("community", every({"text": stems}), level=2),
    )
    taken, _ = forms(walk, name, more)
    passages = every({"any": [mentions(*taken), {"text": stems}]})
    documents = {"any": [mentions(*taken, within="document"), {"text": stems, "within": "document"}]}
    page = partial(facet, "entity", labels=[label], limit=50)
    _, wide = walk.step(page(passages), page(every(documents)))
    listed = refs(wide)
    while (cursor := wide.get("next_cursor")) and len(listed) < 200:
        [wide] = walk.step(page(every(documents), cursor=cursor))
        listed += refs(wide)
    rows = need("no candidate", [ref for ref in dict.fromkeys(listed) if ref not in taken])[:16]
    read_in = []
    for first in range(0, len(rows), 8):
        eight = walk.step(*(read(every(documents, mentions(ref)), around=1) for ref in rows[first : first + 8]))
        read_in += [one for one in eight if texts(one)]
    if len(read_in) < len(rows):
        raise Stuck("a candidate without a passage")
    walk.step(*(facet("document", every(mentions(ref))) for ref in rows[:2]))


def comparison(walk: Walk, subject: tuple[str, str]) -> None:  # 5.6
    name, _ = subject
    walk.card()
    stems = need("no word", words(name))
    more = (
        facet("community", every({"text": stems}), level=2),
        ("find_nodes", {"query": name}),
    )
    taken, _ = forms(walk, name, more)
    theirs = {"any": [mentions(*taken), {"text": stems}]}
    places, documents = walk.step(
        facet("community", every(theirs), level=1), facet("document", every(theirs), order="date")
    )
    need("no document", refs(documents))
    two = need("no place", refs(places))[:2]
    found = walk.step(*(("search", {"query": name, "scope": every(theirs, within(place))}) for place in two))
    pair = [refs(one, "results")[0] for one in found if refs(one, "results")]
    if len(pair) < len(two):
        raise Stuck("a place without a passage")
    walk.step(*(read(refs=[ref], around=2) for ref in pair))
    [both] = walk.step(read(refs=pair, around=1))
    need("no text", texts(both))


# The subjects. A name is one that many chunks mention, since a flow is asked of what a corpus speaks of.


class Subjects(NamedTuple):
    types: list[str]
    names: list[tuple[str, str]]  # each with its type
    topics: list[str]  # the leading terms of a community
    questions: list[str]  # those of three domains together


def drawn(walk: Walk) -> Subjects:
    rng, everything = random.Random(SEED), every()
    kinds = walk.call("facet", facet("label", everything)[1], 20_000)["items"]
    types = rng.sample([one["label"] for one in kinds[:8]], SUBJECTS)
    names = []
    for label in types:
        page = walk.call("facet", facet("entity", everything, labels=[label], order="chunks", limit=60)[1], 20_000)
        names.append((rng.choice([one["name"] for one in page["items"]]), label))
    domains = rng.sample(walk.call("map", {}, 30_000)["nodes"], SUBJECTS)
    topics = [
        " ".join(rng.choice(walk.call("map", {"parent": one["ref"]}, 30_000)["nodes"])["terms"][:3]) for one in domains
    ]
    questions = [" ".join(term for one in rng.sample(domains, 3) for term in one["terms"][:2]) for _ in range(SUBJECTS)]
    return Subjects(types, names, topics, questions)


def flows(of: Subjects) -> dict[str, tuple[Callable[[Walk, Any], None], list[Any]]]:
    parts = [(topic, label) for topic, label in zip(of.topics, of.types, strict=True)]
    return {
        "sweep, by type": (sweep_by_type, of.types),
        "sweep, by subject": (sweep_by_subject, of.topics),
        "sweep, by question": (sweep_by_question, of.questions),
        "profile": (profile, of.names),
        "overview": (overview, [None]),
        "focused": (focused, of.topics),
        "follow-up": (follow_up, of.names),
        "chain": (chain, parts),
        "roster": (roster, of.names),
        "comparison": (comparison, of.names),
    }


def spread(seconds: list[float]) -> str:
    return f"{median(seconds):.2f} {max(seconds):.2f}"


def fits(profiles: dict[str, Profile], walk: Callable[[Profile], Walk]) -> bool:
    """Criterion 6 of docs/agent/04 on this corpus: each profile in its own window, and the card in its bound."""
    print("profile, fixed characters, card's characters and bound, its nodes, the rule that fails")
    held = True
    for name, one in profiles.items():
        size, card = fixed(one), walk(one)
        nodes = card.card()["nodes"]
        failed, [took] = one.unfit(WINDOWS[name], OUTPUT, size), card.took
        print(f"  {name}: {size}, {took.chars} of {took.bound}, {len(nodes)}, {failed or 'none'}")
        held = held and not failed and took.chars <= took.bound
    return held


def walked(profile: Profile, walk: Callable[[Profile], Walk], of: Subjects) -> bool:
    held, tools = True, defaultdict[str, list[Took]](list)
    print("flow: carried out, steps, calls, failed, cut, seconds a step (median, most); why a walk stopped")
    for name, (flow, subjects) in flows(of).items():
        walks, stopped, seconds = [], Counter[str](), []
        for subject in subjects:
            one, began = walk(profile), time.monotonic()
            try:
                flow(one, subject)
            except Stuck as why:
                stopped[str(why)] += 1
            seconds.append((time.monotonic() - began) / max(1, one.steps))
            walks.append(one)
        calls = [took for one in walks for took in one.took]
        for took in calls:
            tools[took.tool].append(took)
        failed, cut = Counter(took.error for took in calls if took.error), sum(took.cut for took in calls)
        carried = len(subjects) - stopped.total()
        steps = "/".join(str(one.steps) for one in walks)
        print(
            f"  {name}: {carried}/{len(subjects)}, {steps}, {len(calls)}, {dict(failed) or 0}, {cut},"
            f" {spread(seconds)}; {dict(stopped) or '-'}"
        )
        held = (
            held
            and not stopped
            and "invalid_arguments" not in failed
            and all(took.chars <= took.bound for took in calls)
        )
    print("tool: calls, failed, cut, seconds (median, most)")
    for name, calls in sorted(tools.items()):
        failed, cut = Counter(took.error for took in calls if took.error), sum(took.cut for took in calls)
        print(f"  {name}: {len(calls)}, {dict(failed) or 0}, {cut}, {spread([took.seconds for took in calls])}")
    return held


def main(corpus: str, *names: str) -> int:
    shipped = {
        one["name"]: one["config"] for one in json.loads(files("ig_agent").joinpath("profiles.json").read_text())
    }
    profiles = {name: Profile.model_validate(config) for name, config in shipped.items()}
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=30) as client:
        navigation, reader = Navigation(client), Reader("", "", str(uuid.uuid4()))  # the proxy sets who asks

        def run(name: str, arguments: Json, bound: int) -> Any:
            return catalogue.run(navigation, name, arguments, corpus, reader, bound)

        walk = partial(Walk, run)
        held = fits(profiles, walk)
        of = drawn(walk(profiles["window-200k"]))
        for name in names:
            print(name)
            held = walked(profiles[name], walk, of) and held
    return 0 if held else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
