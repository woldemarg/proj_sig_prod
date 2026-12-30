"""The preview of a passage (07 §7.3): what a word of it meets, which place is shown, and where it is cut; and what a
search and a listing of passages ask by. The names are invented; a passage is a sentence that matters behind sentences
that do not."""

import re
import unicodedata
from typing import Any

import pytest
from fastapi.testclient import TestClient
from ig_common.scope import Scope
from ig_navigation import preview
from ingestiontest import READER
from navigationtest import C, client
from pgtest import connect, needs_database
from scopetest import holding

EN = "The bench is wiped, the lamp is trimmed and the ledger is ruled for the day. " * 6
UK = "Стіл витерто, лампу заправлено, а журнал розліновано на весь день наперед. " * 6
SOFT = str.maketrans({"й": "и\u0306", "ї": "і\u0308"})  # as two characters each


def shown(text: str, *words: str, items: tuple[str, ...] = (), beside: tuple[str, ...] = ()) -> str:
    return preview.previews({1: text, **dict(enumerate(beside, 2))}, preview.Asked(words, items))[1]


@pytest.mark.parametrize(
    ("word", "written"),
    [
        ("насос", "насосами"),  # a word of the dictionary, by its lemma
        ("Тропур", "Тропуром"),  # an invented name, by its beginning
        ("Гранобець", "Гранобцем"),  # whose stem changes its sound
        ("Тримолок", "Тримолка"),
        ("Задорній", "Задорнього"),
        ("Тропур", "Тропухами"),  # five letters shared and four others, the most that are let differ
        ("Лук'яній", "Лук’яньому"),
        ("Лукʼяній", "Лук'яньому"),
        ("Лук’яній", "Лукʼяньому"),
        ("Майвійський", "Майвійського".translate(SOFT)),
        ("Поїздинський".translate(SOFT), "Поїздинського"),
        ("ПК-12", "ПК-12"),
        ("Tropur", "TROPUR"),
        ("Tropur's", "Tropur’s"),
        ("O'Tropur", "O’Tropur"),
        ("Tropur", "Tropur-Velmar"),  # a compound of letters is met by its parts, and by its parts alone
        ("Тропур", "Вельмаро-Тропуром"),
        ("Tropur-Velmar", "Velmar"),
        ("KV-14.02/C", "KV-14.02/C"),
    ],
)
def test_a_word_is_met_in_the_forms_it_takes(word: str, written: str) -> None:
    text = f"{UK}Тут стоїть {written} і більше нічого. {UK}"
    assert written in shown(text, word)
    assert shown(text, word) != text[:200]


@pytest.mark.parametrize(
    ("word", "written"),
    [
        ("Тропур", "Тропека"),  # four letters shared
        ("Тропур", "Тропуровими"),  # an ending of five
        ("Тропуровими", "Тропур"),
        ("ПК-12", "ПК-125"),  # another designation
        ("AB-14", "AB-15"),
        ("valve", "valves"),  # a Latin word is met as it is written
        ("Tropurin", "Tropurina"),
        ("Tropur", "Тропур"),
    ],
)
def test_a_word_is_not_met_by_another(word: str, written: str) -> None:
    text = f"{UK}Тут стоїть {written} і більше нічого. {UK}"
    assert shown(text, word) == text[:200]


@pytest.mark.parametrize(
    ("item", "written"),
    [
        ("гід", "гідровимірювальними"),  # however long the rest of the word is
        ("KV-14", "KV-14.02/C"),
        ("14.02", "KV-14.02/C"),
        ("вузол", "«Вузолний-7»,"),
        ("п’ят", "п'ятиденний"),
        ("п'ят", "п’ятиденний"),
        ("Поїзд", "Поїздинський".translate(SOFT)),
        ("O'Trop", "O’Tropur"),
        ('"Tropur"', "Tropur"),
        ("~200", "200"),
        ("Tropur", "Velmar-Tropur"),
    ],
)
def test_an_item_of_a_text_clause_is_met_by_what_begins_with_it(item: str, written: str) -> None:
    text = f"{UK}Тут стоїть {written} і більше нічого. {UK}"
    assert written in shown(text, items=(item,))


def test_an_item_of_a_text_clause_is_not_met_inside_a_word() -> None:
    text = f"{UK}Тут стоїть перегідний XKV-14 і більше нічого. {UK}"
    assert shown(text, items=("гід", "KV-14")) == text[:200]


def test_a_passage_that_holds_nothing_asked_shows_its_beginning_as_it_is() -> None:
    text = f"{EN}Nothing here is of use. {EN}"
    assert shown(text, "насос") == shown(text) == shown(text, "") == text[:200]
    assert shown("short", "насос") == "short"
    assert preview.previews({}, preview.Asked(["one"])) == {}


@pytest.mark.parametrize("length", [198, 199, 200, 201])
def test_a_passage_that_fits_is_shown_whole(length: int) -> None:
    text = f"{EN[: length - 7].rstrip()} Tropur".rjust(length, "-")
    found = shown(text, "Tropur")
    assert len(text) == length and found.endswith("Tropur") and len(found) <= 200
    assert (found == text) == (length <= 200)


def test_a_preview_is_cut_between_words_and_says_so() -> None:
    text = f"{EN}Here stands Tropur, and no more. {EN}"
    middle = shown(text, "Tropur")
    assert middle.startswith("…") and middle.endswith("…") and len(middle) <= 200
    inside = middle.strip("…")
    at = text.index(inside)
    assert text[at - 1].isspace() and text[at + len(inside)].isspace()
    assert len(middle) > 200 - 2 * max(map(len, text.split()))  # all the room but a word at each end
    before, after = inside.split("Tropur")
    assert abs(len(before) - len(after)) < 40  # the match stands in the middle

    first = shown(f"Tropur stands here. {EN}", "Tropur")
    assert first.startswith("Tropur") and first.endswith("…") and len(first) <= 200
    last = shown(f"{EN}And here Tropur", "Tropur")
    assert last.startswith("…") and last.endswith("Tropur") and len(last) > 180
    assert shown("All of it: Tropur.", "Tropur") == "All of it: Tropur."


@pytest.mark.parametrize("before", [EN, ""])
@pytest.mark.parametrize("after", [f" {EN}", ""])
def test_a_word_longer_than_a_preview_is_cut_inside(before: str, after: str) -> None:
    found = shown(f"{before}Tropur-{'x' * 400}{after}", items=("Tropur",))
    assert found.startswith("…Tropur-x" if before else "Tropur-x") and found.endswith("x…")
    assert 199 <= len(found) <= 200


def test_two_words_are_shown_together_where_both_have_room() -> None:
    def between(gap: int) -> str:
        return f"{EN}Tropur {'x' * (gap - 14)} Velmar {EN}"  # from the first letter of the one to the last of the other

    assert "Velmar" in (both := shown(between(198), "Tropur Velmar")) and "Tropur" in both and len(both) == 200
    assert "Velmar" not in (one := shown(between(199), "Tropur Velmar")) and "Tropur" in one
    assert "Tropur of Velmar" in shown(f"{between(199)}Tropur of Velmar. {EN}", "Tropur Velmar")  # one holds both


def test_the_place_that_holds_most_of_what_was_asked_is_shown() -> None:
    text = f"{EN}Tropur is named. {EN}Tropur feeds the Velmar basin. {EN}"
    assert "Velmar basin" in shown(text, "Which basin does Tropur feed, Velmar?")
    twice = f"{EN}Tropur is named first. {EN}Tropur is named again. {EN}"
    assert "first" in shown(twice, "Tropur")  # of equal places the first
    assert "Velmar" in shown(f"{EN}Tropur, Tropur and Tropur. {EN}Tropur of Velmar. {EN}", "Tropur Velmar")  # not twice


def test_a_word_that_many_passages_hold_does_not_choose_the_place() -> None:
    text = f"The ledger of the day is of use to the bench. {EN}Tropur rests. {EN}"
    asked = "What is the ledger of Tropur?"
    assert "Tropur" in shown(text, asked, beside=(EN, EN))
    alone = f"{UK}Тут стоїть лампа. {UK}А тут насос. {UK}"
    beside = tuple(f"{UK}Тут стоїть лампа номер {n}." for n in range(5))
    assert "насос" in shown(alone, "лампа стоїть насос", beside=beside)


@pytest.mark.parametrize(
    ("asked", "incidental", "named", "filler"),
    [
        ("When was the pump of Tropur replaced?", "Nobody says when it rains.", "Here Tropur rests.", EN),
        ("Коли замінено насос Тропура?", "Ніхто не знає, коли буде дощ.", "Тут стоїть Тропур.", UK),
        ("Коли замінено насос Тропура?", "Ніхто не знає, коли буде дощ.", "Він стоїть за Тропухами.", UK),
    ],
)
def test_a_word_of_a_few_letters_does_not_choose_the_place_over_a_longer_one(
    asked: str, incidental: str, named: str, filler: str
) -> None:
    """It is rare in the passages that the name found, so it would choose the place."""
    beside = tuple(f"{filler}{named} {n}." for n in range(9))
    assert named in shown(f"{filler}{incidental} {filler}{named} {filler}", asked, beside=beside)
    assert incidental in shown(f"{filler}{incidental} {filler}", asked, beside=beside)  # where no longer one is met


def test_a_short_name_a_designation_and_an_item_are_asked_for() -> None:
    text, asked = f"{EN}The valve is shut. {EN}The pump of Gor rests, and so does KV7. {EN}", "Is the valve in use?"
    assert "Gor" in shown(text, asked, "Gor", beside=(EN + "valve",) * 9)  # a name beside the question
    assert "KV7" in shown(text, f"{asked} KV7", beside=(EN + "valve",) * 9)
    assert "pump" in shown(text, asked, items=("pump",), beside=(EN + "valve",) * 9)
    texts = {1: text, **dict.fromkeys(range(2, 9), "valve")}
    assert "Gor" in preview.previews(texts, preview.Asked([asked]), {1: preview.Asked(["Gor"])})[1]


def test_a_name_of_one_result_moves_its_preview_alone() -> None:
    texts = {n: f"{EN}Here stands Tropur. {EN}" for n in (1, 2)}
    found = preview.previews(texts, preview.Asked(["basin"]), {2: preview.Asked(["Tropur"])})
    assert found[1] == texts[1][:200] and "Tropur" in found[2]


def test_the_place_that_a_passage_was_found_by_is_shown_where_it_is_told_in_other_words() -> None:
    said = "The water is let in by a gate that a rope lifts."
    text = f"The ledger is of use. {EN}{said} {EN}"
    at, asked = text.index(said), preview.Asked(["Whose ledger is it?"])
    before = preview.previews({1: text, 2: EN}, asked)
    for told in ((at, at + len(said)), (at + 1, at + len(said) - 1)):  # which may begin and end inside a word
        found = preview.previews({1: text, 2: EN}, asked, None, {1: told})
        assert said not in before[1] and said in found[1] and found[2] == before[2]
    assert preview.previews({1: text}, preview.Asked([]), None, {1: (at, at + len(said))})[1].count(said) == 1
    many = {key: f"{'Tropur rests. ' if key < 2 else ''}{EN}{said} {EN}" for key in range(12)}
    where = {key: (one.index(said), one.index(said) + len(said)) for key, one in many.items()}
    found = preview.previews(many, preview.Asked(["Tropur"]), None, where)
    assert all(said in one for one in found.values())  # it weighs no less where the others were found so too
    named = f"{text}Tropur rests. {EN}"  # a word that this passage alone holds weighs as much, and stands behind it
    found = preview.previews({1: named}, preview.Asked(["Tropur"]), None, {1: (at, at + len(said))})
    assert said in found[1]
    long = f"{EN}The water {'and the rope ' * 20}rest. {EN}Tropur rests. {EN}"  # one that no preview has room for
    span = (at := long.index("The water"), long.index("rest. ", at) + 5)
    assert "Tropur" in preview.previews({1: long}, preview.Asked(["Tropur"]), None, {1: span})[1]
    both = f"{EN}Tropur rests. {said} Velmar and Tropur rest. {EN}"
    at = both.index(said)
    found = preview.previews({1: f"Tropur. {both}"}, preview.Asked(["Tropur"]), None, {1: (at + 8, at + 8 + len(said))})
    assert said in found[1] and "Tropur" in found[1]


def test_a_scope_asks_by_the_items_of_its_text_clauses() -> None:
    scope = Scope.model_validate(
        {
            "all": [
                {"text": ["насос"]},
                {"any": [{"text": ["valve", "basin"]}, {"in": ["concept:1"]}]},
                {"mentions": ["entity:1"]},
                {"not": {"text": ["ledger"]}},
            ]
        }
    )
    assert preview.items(scope) == ["насос", "valve", "basin"]


def test_a_text_in_two_characters_a_letter_is_shown_as_it_is_written() -> None:
    text = f"{UK}Тут стоїть Майвійський млин. {UK}".translate(SOFT)
    found = shown(text, "Майвійського")
    assert found.strip("…") in text and "Майвійський" in unicodedata.normalize("NFC", found)
    assert not re.match(r"…?[\u0300-\u036f]", found)


# Over a corpus.


def snippets(c: TestClient, path: str, **body: Any) -> dict[str, str]:
    """The preview of each passage listed."""
    answer = c.post(f"{C}/{path}", json=body, headers=READER)
    assert answer.status_code == 200, answer.text
    if path == "search":
        return {f"chunk:{one['chunk_id']}": one["snippet"] for one in answer.json()["results"]}
    return {one["ref"]: one["snippet"] for one in answer.json()["items"]}


@needs_database
def test_a_search_and_a_listing_show_the_place_they_found_a_passage_by(url: str) -> None:
    """Of three passages of one document the first names entity ada in another case, the second holds a word of the
    question in another case, and the third neither."""
    m = holding(url)
    named, inflected, bare = f"{UK}Тут стоїть «Тропуром» і все. {UK}", f"{UK}Тут стоять насосами вниз. {UK}", UK * 2
    with connect(url) as admin:
        for chunk, text in ((m.a0, named), (m.a1, inflected), (m.a2, bare)):
            admin.execute("UPDATE ingestion.chunks SET text = %s WHERE chunk_id = %s", (text, chunk))
        admin.execute("UPDATE entity.entities SET canonical_form = 'Тропур' WHERE entity_id = %s", (m.ada,))
    a0, a1, a2, ada = f"chunk:{m.a0}", f"chunk:{m.a1}", f"chunk:{m.a2}", f"entity:{m.ada}"
    inside = {"in": [f"document:{m.doc_a}"]}
    with client(url) as c:
        found = snippets(c, "search", query="журнал насос", mode="lexical")
        assert "насосами" in found[a1] and "журнал" in found[a0] and "Тропуром" not in found[a0]
        found = snippets(c, "search", query="журнал", mode="lexical", scope={"all": [inside, {"mentions": [ada]}]})
        assert "Тропуром" in found[a0]  # by the scope, though the question does not name it
        found = snippets(c, "search", query="журнал", mode="lexical", scope={"all": [inside, {"text": ["насос"]}]})
        assert "насосами" in found[a1]

        def listed(*clauses: dict[str, Any]) -> dict[str, str]:
            return snippets(c, "chunks:facet", by="chunk", scope={"all": [inside, *clauses]})

        assert listed() == {a0: named[:200], a1: inflected[:200], a2: bare[:200]}
        assert "насосами" in listed({"text": ["насос"]})[a1]
        found = listed({"any": [{"mentions": [ada]}, {"text": ["насос"], "within": "document"}]})
        assert "Тропуром" in found[a0] and "насосами" in found[a1] and found[a2] == bare[:200]
        assert "Тропуром" in listed({"mentions": [f"entity:{m.old}"]})[a0]  # which was merged into it
