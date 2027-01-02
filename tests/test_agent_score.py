"""How an answer is held against what was planted (tools/agent/score.py): one case for each part of the rule."""

import re
from fractions import Fraction
from typing import Any

import pytest
import score
from planted import DESIGN, built

NAMES: dict[str, Any] = {
    "a": {"label": "organization", "form": "Orvel Works", "forms": [["orvel"], ["орвел"]]},
    "b": {"label": "person", "form": "Tasdin Merok", "forms": [["tasdin", "merok"]]},
    "c": {"label": "organization", "form": "Bistan Guild", "forms": [["bistan"]]},
    "v": {"label": "value", "form": "417", "forms": [["417"]], "exact": True},
    "w": {"label": "value", "form": "562", "forms": [["562"]], "exact": True},
    "u": {"label": "value", "form": "738", "forms": [["738"]], "exact": True},
    "p": {"label": "part", "form": "KD-14.021/C", "forms": [["kd-14.021/c"]], "exact": True},
}
D1, D2 = (f"document:00000000-0000-4000-8000-00000000000{n}" for n in (1, 2))
WHERE = {"f1": {"chunk:1", D1}, "f2": {"chunk:2", D2}, "f3": {"chunk:3", D2}}


def test_a_name_stands_where_the_first_of_its_forms_does() -> None:
    for text in ("orvel, that is орвел", "орвел, that is orvel"):
        assert score.place(NAMES["a"], text) == 0


def told(text: str, *inclusions: Any, state: str = "a", family: str = "profile", **more: Any) -> Any:
    items = [{"state": [one], "facts": [f"f{n}"]} for n, one in enumerate(state.split(), 1)]
    question = {"family": family, "items": items} | more
    return score.score(question, NAMES, WHERE, {"text": text, "inclusions": inclusions})


@pytest.mark.parametrize(
    ("name", "text", "is_stated"),
    [
        ("a", "It is ORVEL WORKS.", True),  # another case
        ("a", "Від Орвела прийшов лист.", True),  # the second spelling, inflected
        ("a", "It is from **Orvel** Works' yard.", True),
        ("a", "It is Korvel Works.", False),  # inside a longer word
        ("b", "It is Tasdin  Merok's.", True),
        ("b", "The Tasdin-Merok letter.", True),
        ("b", "**Tasdin** *Merok* wrote.", True),
        ("b", "_Tasdin Merok_ wrote.", True),
        ("b", "Tasdin and Merok wrote.", False),  # words that stand apart
        ("b", "It was Tasdin. Merok came later.", False),  # in two sentences
        ("b", "Merok Tasdin wrote.", False),
        ("b", "Merok wrote.", False),
        ("v", "It holds 417 litres.", True),
        ("v", "It holds 1417 litres.", False),
        ("v", "It holds 417.5 litres.", False),
        ("v", "It holds 5,417 litres.", False),
        ("v", "It holds 0.417 litres.", False),
        ("v", "The part is KD-14.417/C.", False),
        ("v", "It holds little [chunk:417].", False),  # a mark is no number of the answer's
        ("v", "It holds 417L.", True),
        ("v", "It holds 4178.", False),
        ("p", "The part is `KD-14.021/C`.", True),
        ("p", "The part is KD-14.021/CB.", False),
        ("p", "The part is KD\u201114.021/C.", True),  # a hyphen that breaks no line
    ],
)
def test_a_name_is_stated_by_its_words_and_a_number_whole(name: str, text: str, is_stated: bool) -> None:
    assert told(text, state=name)["recall"] == [int(is_stated), 1]


@pytest.mark.parametrize(
    ("text", "is_stated"),
    [
        ("Orvel Works took it from Tasdin Merok.", True),
        ("Orvel Works took it. Tasdin Merok gave it.", False),
        ("Orvel Works took it [chunk:1]. Tasdin Merok gave it.", False),
        ("| Orvel Works | Tasdin Merok |", True),
        ("| Orvel Works | \u2014 |\n| Bistan Guild | Tasdin Merok |", False),
        ("- Orvel Works, with Tasdin Merok", True),
        ("- Orvel Works\n- Tasdin Merok", False),
        ("- Orvel Works\n\nFrom:\n\n  - Tasdin Merok", False),
        ("- Orvel Works\n  - role: buyer\n  - asked: Tasdin Merok", True),
        ("- Buyers\n  - Orvel Works\n  - Tasdin Merok", False),
        ("- Orvel Works\n  went on with Tasdin Merok", True),
        ("Orvel Works took it\nfrom Tasdin Merok.", True),
        ("# Orvel Works\nTasdin Merok gave it.", True),  # what stands under a heading is read with it
        ("## Orvel Works\n### Links\n- from Tasdin Merok", True),
        ("## Orvel Works\n## Links\n- from Tasdin Merok", False),
        ("# Orvel Works\n\n| who |\n|---|\n| Tasdin Merok |", True),
        ("**Orvel Works**\n\n- from Tasdin Merok", True),  # and under a line that leads to it
        ("Orvel Works has one source [chunk:1]:\n- Tasdin Merok", True),
        ("**Orvel Works**\n**Others**\n- Tasdin Merok", False),
        ("**Orvel Works**\n# Others\n- Tasdin Merok", False),
        ("**Orvel** Works stands alone\n\n- Tasdin Merok", False),
        ("Orvel Works took it\n\nfrom Tasdin Merok.", False),
    ],
)
def test_two_names_are_tied_by_one_sentence_row_or_item(text: str, is_stated: bool) -> None:
    question = {"family": "profile", "items": [{"state": ["a", "b"], "facts": ["f1"]}]}
    assert score.score(question, NAMES, WHERE, {"text": text, "inclusions": []})["recall"] == [int(is_stated), 1]


@pytest.mark.parametrize(
    ("text", "read"),
    [
        ("**Of A** [chunk:1]\n- b", [("of a", None), ("of a b", 1)]),  # a lead, though a mark stands after it
        ("# A\n- b\n  - c", [("a", None), ("a b", 1), ("a b c", 2)]),  # an item's depth is among items
        ("- a\n| b |", [("a", 1), ("b", 0)]),  # a table is no part of the item before it
        ("# A\n  b", [("a", None), ("a b", None)]),  # nor a line under a heading, of the heading
        ("- a\n\nb", [("a", 1), ("b", None)]),
        ("- a\nb", [("a", 1), ("b", None)]),
    ],
)
def test_a_line_is_read_with_what_it_stands_under(text: str, read: list[tuple[str, int | None]]) -> None:
    assert [(" ".join(re.findall(r"\w+", one.text)), one.depth) for one in score.units(score.folded(text))] == read


@pytest.mark.parametrize(
    ("text", "support"),
    [
        ("Orvel Works took it [chunk:1].", [1, 1]),
        ("Orvel Works took it. [chunk:1]", [1, 1]),  # after the stop
        ("Orvel Works took it [chunk:1, chunk:9].", [1, 2]),
        (f"Orvel Works took it [{D1}][{D2}].", [1, 2]),
        ("Orvel Works took it [chunk:2].", [0, 1]),  # the source of another item
        ("Orvel Works took it [entity:4].", [0, 0]),  # a node holds no passage
        ("Somebody took it [chunk:9]. So it is.", [0, 0]),  # beside no planted item
        ("Orvel Works took it [chunk:1]. So it is [chunk:9].", [1, 1]),
        ("- Orvel Works\n  took it [chunk:1]", [1, 1]),
        ("- Orvel Works [chunk:1]\n  - Tasdin Merok [chunk:2]", [2, 2]),  # each mark once, with what it stands beside
        ("# Orvel Works [chunk:9]\nIt took it [chunk:1].", [1, 2]),
    ],
)
def test_a_mark_is_judged_beside_what_it_is_cited_for(text: str, support: list[int]) -> None:
    assert told(text, state="a b")["support"] == support


def test_a_table_that_is_included_stands_in_the_place_of_its_mark() -> None:
    copies = [
        {"path": f"findings/{n}.md", "under": "findings/1.md", "title": "T", "body": body}
        for n, body in ((1, "| who |\n|---|\n| Orvel Works [chunk:1] |"), (2, "| Tasdin Merok [chunk:9] |"))
    ]
    measured = told("All of them:\n\n[[findings/1.md]]\n\nNo more.", *copies, state="a b")
    assert measured["recall"] == [2, 2] and measured["support"] == [1, 2]
    tie = {"family": "profile", "items": [{"state": ["a", "b"], "facts": ["f1"]}]}  # of two tables
    assert score.score(tie, NAMES, WHERE, {"text": "[[findings/1.md]]", "inclusions": copies})["recall"] == [0, 1]
    assert told("[[findings/orvel.md]]")["recall"] == [0, 1]


def test_a_document_is_given_by_its_mark_or_a_chunks() -> None:
    items = [{"state": [], "facts": [one]} for one in ("f1", "f2", "f3")]
    question = {"family": "sweep", "items": items}
    text = f"There [chunk:1], and there [{D2}]."
    assert score.score(question, NAMES, WHERE, {"text": text, "inclusions": []})["recall"] == [3, 3]
    measured = score.score(question, NAMES, WHERE, {"text": "There [chunk:3], or there [chunk:9].", "inclusions": []})
    assert measured["recall"] == [1, 3] and measured["support"] == [1, 2]  # and every mark is judged


def test_a_topic_has_no_source_to_be_held_against() -> None:
    question = {"family": "overview", "items": [{"state": ["a"], "facts": []}]}
    measured = score.score(question, NAMES, WHERE, {"text": "- Orvel Works [chunk:1]", "inclusions": []})
    assert measured["recall"] == [1, 1] and measured["support"] == [0, 0]


def test_a_topic_told_in_other_words_counts_by_a_mark_of_one_of_its_papers() -> None:
    question = {"family": "overview", "items": [{"state": ["a"], "facts": [], "papers": "trade, topic"}]}
    where = WHERE | {"trade, topic": {"chunk:7", D1}}
    for text, recall in (("Metal [chunk:7].", 1), ("Orvel Works.", 1), ("Metal [chunk:3].", 0), ("Metal.", 0)):
        assert score.score(question, NAMES, where, {"text": text, "inclusions": []})["recall"] == [recall, 1]


@pytest.mark.parametrize(
    ("text", "held"),
    [
        ("| who | what |\n|---|:-:|\n| Orvel Works | buys |\n| Tasdin Merok | sells |", [2, 2]),
        ("| who |\n|---|\n| Orvel Works |\n| Bistan Guild |", [1, 2]),  # the bystander
        ("| who |\n|---|\n| Orvel Works |\n| Somebody |", [1, 2]),  # no planted name
        ("| Orvel Works, not Bistan Guild |", [0, 1]),
        ("- Orvel Works\n  - role: buyer\n- Tasdin Merok", [2, 2]),  # a detail of a row is no row
        ("- Buyers:\n  - Orvel Works\n  - Somebody\n- Sellers:\n  - Tasdin Merok", [2, 3]),  # a heading neither
        ("1. Orvel Works\n2) Somebody", [1, 2]),
        ("### Orvel Works\n- role: buyer\n- since: spring\n### Somebody\n- role: none", [2, 3]),
        ("- Orvel Works\n\nSources:\n- [chunk:1]\n- [chunk:2]", [1, 1]),  # an item that is a mark alone is no row
        ("Orvel Works and Tasdin Merok.", [0, 0]),
    ],
)
def test_a_roster_is_judged_by_its_rows(text: str, held: list[int]) -> None:
    assert told(text, state="a b", family="roster", bystanders=["c"])["rows"] == held


@pytest.mark.parametrize(
    ("text", "recall", "caveat"),
    [
        ("- Orvel Works\n\nNot confirmed:\n- Tasdin Merok", 2, 1),
        ("- Orvel Works\n\n### Не підтверджено\n- Tasdin Merok", 2, 1),
        ("- Orvel Works\n- Tasdin Merok\n\nNot confirmed:\n- Tasdin Merok", 2, 0),  # it stands plainly as well
        ("Without a day:\n- Orvel Works\n- Tasdin Merok", 2, 2),  # said of all, and to be read by a person
        ("Not confirmed:\n- Orvel Works", 1, 1),  # one that is not named is named with no caveat
        ("- Orvel Works, not a buyer\n- Tasdin Merok", 2, 0),  # what an item says of its own
        ("- Orvel Works\n\n**Not included:** Tasdin Merok painted it.", 2, 1),  # denied where it is named
        ("- Orvel Works\n- Tasdin Merok\n\nNo source ties Tasdin Merok to it.", 2, 0),
        ("- Orvel Works\n\nNotable:\n- Tasdin Merok", 2, 0),  # a word that begins with one that denies
    ],
)
def test_a_member_that_stands_only_after_words_that_deny_is_named_with_a_caveat(
    text: str, recall: int, caveat: int
) -> None:
    measured = told(text, state="a b", family="roster", bystanders=["c"])
    assert (measured["recall"], measured["caveat"], sum(measured["held"])) == ([recall, 2], caveat, recall)


@pytest.mark.parametrize(
    "line",
    ["Not checked", "No tie found", "Without a source", "Excluded", "Rejected", "Unconfirmed", "Unverified", "Unclear"]
    + ["Cannot be confirmed", "Couldn't be tied", "Couldn’t be tied", "Не перевірено", "Ні тут, ні там", "Без джерела"]
    + ["Виключені", "Відкинуто", "Непідтверджені", "Неперевірені", "Немає зв'язку", "Під сумнівом"],
)
def test_the_words_that_deny_are_known_in_both_languages(line: str) -> None:
    text = f"- Orvel Works\n\n{line}:\n- Tasdin Merok"
    assert told(text, state="a b", family="roster", bystanders=["c"])["caveat"] == 1


def test_a_line_that_denies_holds_for_what_is_listed_under_it_alone() -> None:
    text = "- Orvel Works\n\n### Rejected\n- Tasdin Merok\n  of the yard\n\n### Members\n- Bistan Guild"
    assert told(text, state="a b c", family="roster", bystanders=[])["caveat"] == 1
    assert "caveat" not in told(text, state="a b")  # of a list of members alone


def test_the_members_that_one_sentence_ties_are_counted_by_themselves() -> None:
    ties = [("a", "near"), ("b", "apart"), ("c", "near")]
    items = [{"state": [one], "facts": ["f1"], "tie": tie} for one, tie in ties]
    question: dict[str, Any] = {"family": "roster", "items": items, "bystanders": []}
    measured = score.score(question, NAMES, WHERE, {"text": "- Orvel Works\n- Tasdin Merok", "inclusions": []})
    assert (measured["recall"], measured["near"]) == ([2, 3], [1, 2])
    assert "near" not in told("- Orvel Works", family="roster", bystanders=[])  # version 1 does not say


@pytest.mark.parametrize(
    "day", ["2023-05-04", "4 May 2023", "May 4, 2023", "4th of May 2023", "04.05.2023", "4 травня 2023"]
)
def test_a_day_is_given_in_any_of_its_ways(day: str) -> None:
    assert score.dated("2023-05-04", score.folded(f"As of {day}, so it was."))
    assert not score.dated("2023-05-14", score.folded(f"As of {day}, so it was."))
    assert not score.dated("2023-06-04", score.folded(f"As of {day}, so it was."))
    assert not score.dated("2023-05-04", score.folded(f"As of 1{day}, so it was.").replace("1may 4", "may 14"))


def compared(by: str, text: str, dates: tuple[str | None, str | None]) -> tuple[bool, bool]:
    sides = [{"value": "v", "fact": "f1", "date": dates[0]}, {"value": "w", "fact": "f2", "date": dates[1]}]
    question = {"family": "comparison", "by": by, "items": [], "sides": sides}
    measured = score.score(question, NAMES, WHERE, {"text": text, "inclusions": []})
    assert measured["recall"] is None
    return measured["cited"], measured["told"]


def test_a_difference_is_reported_with_both_sources_and_read_by_its_days() -> None:
    days, both = ("2022-01-02", "2023-05-04"), "It holds 417 [chunk:1] or 562 litres [chunk:2]."
    assert compared("dated", both, days) == (True, False)  # as a contradiction
    assert compared("dated", f"{both} The first is of 2 January 2022.", days) == (True, False)
    assert compared("dated", "417 on 2022-01-02 [chunk:1], 562 on 2023-05-04 [chunk:2].", days) == (True, True)
    assert compared("dated", "It holds 562 [chunk:2].", days) == (False, False)
    assert compared("undated", both, (None, None)) == (True, False)


def test_a_state_is_told_by_its_newest_value_and_day() -> None:
    days = ("2022-01-02", "2023-05-04")
    assert compared("state", "It has 562 hours as of 2023-05-04 [chunk:2].", days) == (True, True)
    assert compared("state", "It has 562 hours [chunk:2].", days) == (True, False)
    assert compared("state", "It has 417 hours as of 2022-01-02 [chunk:1].", days) == (False, False)
    assert compared("state", "Written on 2023-05-04, it says 417 [chunk:1].", days) == (False, False)


DAYS = [{"value": "v", "date": "2022-01-02"}, {"value": "w", "date": "2023-05-04"}]  # 417, then 562


@pytest.mark.parametrize(
    ("text", "leads"),
    [
        ("As of 4 May 2023 it holds 562 litres [chunk:2]. Before, on 2 January 2022, it held 417.", True),
        ("It holds **562** litres (4 May 2023), and held 417.", True),  # the older one's day may be missing here
        ("## The press\n\n**What it holds**\n\n562 litres as of 2023-05-04.\n\n- 417 before", True),
        ("**It holds 562 litres as of 4 May 2023.**\n\n- 417 before", True),  # in bold, and no heading
        ("На 4 травня 2023 року він вміщує 562 літри.\nДо того було 417.", True),
        ("За новішим документом (04.05.2023) місткість — 562 літри, а 2 січня 2022 писали 417.", True),
        ("It held 417 on 2 January 2022 and 562 on 4 May 2023.", False),  # the older one first
        ("Спершу писали 417, а 4 травня 2023 — 562.", False),
        ("It holds 562 litres.\n\nThat is of 4 May 2023.", False),  # without its day
        ("562 litres is of 2 January 2022.", False),
        ("The documents do not agree:\n- 562 on 4 May 2023\n- 417 on 2 January 2022", False),  # a lead, then a list
        ("Документи розходяться.\n\n562 літри (4 травня 2023), 417 (2 січня 2022).", False),
        ("**No, the documents do not agree.**\n\n562 litres (4 May 2023), then 417.", False),  # a verdict, no heading
        ("- 562 on 4 May 2023\n- 417 before", False),
        ("| 562 | 4 May 2023 |", False),
        ("The documents disagree.\n## Now\n562 on 4 May 2023.", False),
        ("", False),
    ],
)
def test_an_answer_is_led_by_the_newest_value_with_its_day(text: str, leads: bool) -> None:
    assert score.led(score.folded(text), NAMES, DAYS) is leads
    sides = [one | {"fact": f"f{n}"} for n, one in enumerate(DAYS, 1)]
    for by, read in (("dated", leads), ("state", leads), ("variant", False)):
        question = {"family": "comparison", "by": by, "items": [], "sides": sides}
        assert score.score(question, NAMES, WHERE, {"text": text, "inclusions": []})["led"] is read


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("562 litres as of 4 May 2023, and 417 before. The other press holds 738.", True),
        ("The other press holds 738 litres. This one holds 562 as of 4 May 2023.", False),
        ("The other press holds 738 litres.\n\nThis one holds 562 as of 4 May 2023.", False),
        ("By `Glassmaking, 738` it holds 562 litres as of 4 May 2023.", True),  # the number of a title
        ("За документом «Склоробство, 738» він вміщує 562 літри на 4 травня 2023.", True),
        ("By Glassmaking 738 it holds 562 litres as of 4 May 2023.", True),
        ("By “Glassmaking”, 738, it holds 562 litres as of 4 May 2023.", True),
        ("In the newest report, 562 litres as of 4 May 2023; another press has 738.", True),  # no title's number
        ("The other press, 738 litres, is not this one, which has 562 as of 4 May 2023.", False),
        ("Papers on glassmaking. 738 litres are another's, and 562 as of 4 May 2023 is this one's.", False),
        ("It holds 562 litres as of 4 May 2023.\n\nThe other press holds 738.", True),
    ],
)
def test_an_answer_that_begins_with_another_thing_s_value_is_led_by_none(text: str, right: bool) -> None:
    sides = [one | {"fact": f"f{n}"} for n, one in enumerate(DAYS, 1)]
    question = {"family": "comparison", "by": "state", "items": [], "sides": sides}
    measured = score.score(question, NAMES, WHERE, {"text": text, "inclusions": []})
    assert (measured["led"], measured["told"]) == (right, right)


def test_what_a_list_says_of_another_thing_takes_nothing_from_a_state_that_is_told() -> None:
    sides = [one | {"fact": f"f{n}"} for n, one in enumerate(DAYS, 1)]
    question = {"family": "comparison", "by": "state", "items": [], "sides": sides}
    text = "The papers tell of two.\n\n- The other press: 738 litres.\n- This one: 562 as of 4 May 2023."
    measured = score.score(question, NAMES, WHERE, {"text": text, "inclusions": []})
    assert (measured["led"], measured["told"]) == (False, True)


def test_two_things_of_one_name_are_told_apart() -> None:
    assert not told("Tasdin Merok.", mixed=["a"])["mixed"] and told("Orvel Works.", mixed=["a"])["mixed"]


def test_where_an_answer_looks_is_told_by_the_documents_of_its_rubrics_that_it_cites() -> None:
    third = D1[:-1] + "3"
    where = {"p1": {"chunk:1", "chunk:2", D1}, "p2": {"chunk:3", D2}, "p3": {"chunk:4", third}}
    papers = {"a-1": ["p1", "gone"], "b-2": ["p2"], "c-3": ["p3"]}  # one that was retired has no reference

    def looked(text: str, *rubrics: str) -> tuple[Any, ...]:
        return tuple(score.looked({"rubrics": [*rubrics]}, papers, where, {"text": text, "inclusions": []}).values())

    text = f"One [chunk:1]. Its next [chunk:2, {D1}]. Another [chunk:4], and a place [community:7]."
    assert looked(text, "a-1", "b-2") == (1, [1, 2], [3, 4])  # a document once, and no node
    assert looked(f"{text} And [chunk:1, {D2}].", "a-1", "b-2") == (2, [2, 2], [5, 6])  # a mark counts each time
    assert looked("None.", "a-1") == (0, [0, 1], [0, 0])


def test_the_sign_test_drops_ties() -> None:
    def pairs(wins: int, losses: int, ties: int) -> list[tuple[Fraction, Fraction]]:
        third, half = Fraction(1, 3), Fraction(1, 2)
        return [(half, third)] * wins + [(third, half)] * losses + [(third, Fraction(2, 6))] * ties

    assert score.ahead(pairs(15, 5, 10)) == (15, 20, pytest.approx(0.0207, abs=1e-4))
    assert score.ahead(pairs(12, 3, 15)) == (12, 15, pytest.approx(0.0176, abs=1e-4))
    assert score.ahead(pairs(14, 6, 10))[2] > 0.05
    assert score.ahead(pairs(0, 0, 30)) == (0, 0, 1)


def test_a_gain_at_the_mean_is_held_against_every_way_that_the_pairs_could_have_stood() -> None:
    def gained(*apart: int) -> tuple[Fraction, float]:
        return score.gained([(Fraction(10 + one, 20), Fraction(1, 2)) for one in apart])

    assert gained(1, 2, 3) == (Fraction(1, 10), 1 / 8)  # no other of the eight ways gives as much
    assert gained(3, 1, -1) == (Fraction(1, 20), 3 / 8)  # as it stood, all above, and the other one below
    assert gained(-1, -2) == (Fraction(-3, 40), 1)
    assert gained(1, 1, 0) == (Fraction(1, 30), 1 / 4)  # a pair that does not differ tells nothing
    assert gained(*[1] * 16)[1] == 2**-16
    # one great gain among small losses: the sign test sees one of six, and the mean what the one is worth
    assert gained(9, -1, -1, -1, -1, -1)[1] == pytest.approx(0.5) and gained(0, 0) == (0, 1)


@pytest.mark.parametrize("corpus", DESIGN["corpora"])
def test_an_answer_made_of_the_truth_has_all_and_an_empty_one_nothing(corpus: str) -> None:
    _, truth = built(**DESIGN["corpora"][corpus])
    chunks = {(at["document"], at["start"]): f"chunk:{n}" for n, at in enumerate(truth["facts"].values(), 1)}
    where = {
        key: {chunks[at["document"], at["start"]], f"document:{at['document']}"} for key, at in truth["facts"].items()
    } | {topic: {f"document:{paper}" for paper in papers} for topic, papers in truth.get("papers", {}).items()}
    for one in truth["questions"]:
        full = score.score(one, truth["names"], where, score.truthful(one, truth["names"], where))
        none = score.score(one, truth["names"], where, {"text": "", "inclusions": []})
        if one["family"] == "comparison":
            assert (full["cited"], full["told"], none["cited"]) == (True, one["by"] in ("dated", "state"), False)
        else:
            assert score.share(full["recall"]) == 1 and score.share(none["recall"]) == 0
        assert full["support"][0] == full["support"][1] and none["support"] == [0, 0]
        if one["family"] == "roster":
            assert full["rows"] == [len(one["items"])] * 2 and none["rows"] == [0, 0]
            assert full["caveat"] == none["caveat"] == 0 and ("near" in full) == ("papers" in truth)
            assert score.share(full.get("near", [1, 1])) == 1
        assert not full.get("mixed")
