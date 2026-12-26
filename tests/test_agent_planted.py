"""The synthetic corpora of the agent's gate (tools/agent/planted.py): what is planted stands where the truth says, in a
chunk of its own, under names that nothing else begins with."""

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import planted
import pytest
from ig_ingestion.splitter import split
from planted import DESIGN, WORDS, World, built
from score import folded, stated

Built = tuple[list[dict[str, Any]], dict[str, Any]]
DIGESTS = {  # SHA-256 of `documents.json` and of `truth.json`, as the gate was read on them
    "dev": (
        "fc80d6038a68d6d5a920d089bfe78a91c17d818270e98c1d7df3a7e917d79018",
        "9d866c1dc1a1f030bcd4edbcb0be683dc5c454156239a1e97b217c71d1ff23c0",
    ),
    "test": (
        "5da7f1fa16fd200dcd4e962d87ec444d88f90d4133c3cbfd150176f2d8f5afe2",
        "0749f26cb974cb85bf22176e6d51f98354771dc5d9bea6fe254b0131add800f8",
    ),
}


@pytest.fixture(scope="module", params=DESIGN["corpora"].values(), ids=DESIGN["corpora"])
def corpus(request: pytest.FixtureRequest) -> Built:
    return built(request.param)


def test_a_seed_gives_one_corpus_and_another_seed_another(corpus: Built) -> None:
    documents, truth = corpus
    assert json.dumps(built(truth["seed"])) == json.dumps(corpus)
    other, _ = built(truth["seed"] + 1)
    assert not {one["text"] for one in documents} & {one["text"] for one in other}


def test_the_two_languages_have_the_same_words_to_say_it_with() -> None:
    def shape(part: Any) -> Any:
        if isinstance(part, dict):
            return {key: shape(one) for key, one in part.items() if key not in ("names", "stems", "generic")}
        return len(part) if isinstance(part, list) else set(re.findall(r"{\w+}", part))

    assert shape(WORDS["en"]) == shape(WORDS["uk"])


def test_the_questions_are_as_many_as_the_design_says_and_name_what_there_is(corpus: Built) -> None:
    documents, truth = corpus
    questions, ids = truth["questions"], {one["id"] for one in truth["questions"]}
    assert Counter(one["family"] for one in questions) == DESIGN["questions"] and len(ids) == 66
    assert len(documents) == DESIGN["documents"] == len({one["title"] for one in documents})
    for one in questions:
        items, sides = one["items"], one.get("sides", [])
        facts = [fact for item in items for fact in item["facts"]] + [side["fact"] for side in sides]
        keys = [key for item in items for key in item["state"]] + [side["value"] for side in sides]
        keys += one.get("bystanders", []) + one.get("mixed", []) + ([one["about"]] if "about" in one else [])
        assert set(facts) <= truth["facts"].keys() and set(keys) <= truth["names"].keys() and "{" not in one["question"]
    order = [one["id"] for one in questions]
    after = [one for one in questions if one["family"] == "follow-up"]
    assert all(order.index(one["after"]) < order.index(one["id"]) for one in after)
    parents = {one["id"]: one for one in questions}
    assert all(one["about"] == parents[one["after"]]["about"] for one in after)
    assert len({one["after"] for one in after}) == len(after)
    assert {parents[one["after"]]["by"] for one in after} == {"plain", "crossing"}  # `it` is one thing
    assert not any(truth["names"][one["about"]]["form"].split()[0] in one["question"] for one in after)
    assert {one["language"] for one in questions} == {"en", "uk"}
    assert sum(one.get("instruction", False) for one in questions) == 1


def test_a_planted_sentence_stands_in_one_chunk_with_the_names_it_states(corpus: Built) -> None:
    documents, truth = corpus
    texts, names = {one["external_id"]: one["text"] for one in documents}, truth["names"]
    sizes: dict[str, Any] = {"size": 960, "overlap": 128, "separators": ["\n\n", "\n", " ", ""]}  # as the stack's
    chunks = {key: [(start, start + len(said)) for said, start in split(text, **sizes)] for key, text in texts.items()}
    assert all(len(of) == planted.PASSAGES for of in chunks.values())
    for fact in truth["facts"].values():
        assert sum(start <= fact["start"] and fact["end"] <= end for start, end in chunks[fact["document"]]) == 1
    for question in truth["questions"]:
        for item in question["items"]:
            said = " ".join(
                texts[at["document"]][at["start"] : at["end"]] for at in map(truth["facts"].get, item["facts"]) if at
            )
            part = [key for key in item["state"] if names[key]["label"] == "part"]  # its number stands beside it
            stated = item["state"] if len(part) == 0 or len(item["facts"]) > 1 else item["state"][1:]
            if question["family"] != "overview":
                assert all(any(names[key].get(form, "\0") in said for form in ("form", "other")) for key in stated)


def test_a_word_is_drawn_again_where_one_that_is_there_begins_it_or_it_begins_one_in_either_script() -> None:
    first, second = (world := World(random.Random(1))).word(), world.word()
    for there in (first, first[:4], f"{first}s", first.translate(planted.CYRILLIC)):
        assert World(random.Random(1), stems={there}).word() == second
    assert World(random.Random(1), stems={first[1:]}).word() == first


def test_a_name_is_stated_by_each_of_its_spellings_and_no_number_is_planted_twice(corpus: Built) -> None:
    names = corpus[1]["names"].values()
    twice = [one for one in names if "other" in one]
    assert len(twice) == 12 and all(stated(one, folded(one[form])) for one in twice for form in ("form", "other"))
    said = "\n".join(one["text"] for one in corpus[0])
    assert all(one["form"] in said and one["other"] in said for one in twice)
    exact = [one["form"] for one in names if one.get("exact")]
    assert len(exact) == len(set(exact)) > 100


def test_no_planted_word_begins_another_or_a_word_of_the_vocabularies(corpus: Built) -> None:
    _, truth = corpus
    twins = defaultdict(int)
    words = []
    for one in truth["names"].values():
        if one["label"] not in ("topic", "value", "part"):
            twins[one["form"]] += 1
            words += [word for form in one["forms"] for word in form] if twins[one["form"]] == 1 else []
    assert sorted(twins.values())[-3:] == [1, 2, 2]  # the two things of one name
    assert len(words) == len(set(words)) > 500
    ordered = sorted([*words, *planted.VOCABULARY])
    wrong = [(a, b) for a, b in zip(ordered, ordered[1:], strict=False) if b.startswith(a) and {a, b} & set(words)]
    assert not wrong


def test_the_days_tell_a_difference_that_has_them_from_one_that_has_none(corpus: Built) -> None:
    documents, truth = corpus
    day = {one["external_id"]: one["metadata"].get("date") for one in documents}
    compared = [one for one in truth["questions"] if one["family"] == "comparison"]
    assert Counter(one["by"] for one in compared) == {"dated": 4, "undated": 3, "state": 3}
    for one in compared:
        dates = [side["date"] for side in one["sides"]]
        assert dates == [day[truth["facts"][side["fact"]]["document"]] for side in one["sides"]]
        assert dates == [None, None] if one["by"] == "undated" else dates == sorted(set(dates))
    assert sum(one is None for one in day.values()) == 6 and all(one["metadata"]["kind"] for one in documents)


def test_a_part_of_a_whole_and_a_name_without_a_tie_stand_where_the_flow_looks_for_them(corpus: Built) -> None:
    documents, truth = corpus
    texts, names = {one["external_id"]: one["text"] for one in documents}, truth["names"]
    for one in truth["questions"]:
        if one["family"] == "chain":  # a document that names a part's maker does not name the whole
            of = {truth["facts"][fact]["document"] for item in one["items"] for fact in item["facts"]}
            assert len(of) == DESIGN["sizes"]["chain_parts"] + 2
            makers = Counter(item["state"][0] for item in one["items"][::2])
            assert sorted(makers.values()) == [1] * 7 + [3]  # each with a number of its own
            assert not any(names[one["about"]]["form"] in texts[document] for document in of)
        if one["family"] == "roster":
            of = {truth["facts"][fact]["document"] for item in one["items"] for fact in item["facts"]}
            [bystander] = [names[key]["form"] for key in one["bystanders"]]
            assert all(names[one["about"]]["form"] in texts[document] for document in of)
            assert sum(bystander in texts[document] for document in of) == 1 and len(one["items"]) >= 15
            named = {key for item in one["items"] for key in item["state"]} | {one["about"], *one["bystanders"]}
            others = [name["form"] for key, name in names.items() if key not in named and name["label"] != "topic"]
            assert not any(other in texts[document] for document in of for other in others)  # `this machine` is one
            for item in one["items"]:  # a passage that does not name it is held with the one of its document that does
                read = [truth["facts"][fact] for fact in item["facts"]]
                naming = {
                    at["document"]
                    for at in read
                    if names[one["about"]]["form"] in texts[at["document"]][at["start"] : at["end"]]
                }
                assert {at["document"] for at in read} == naming
    long = max(len(one["items"]) for one in truth["questions"] if one["family"] == "roster")
    assert long >= 100  # more rows than one note's body holds


def test_a_name_that_two_things_bear_is_asked_about_in_the_trade_of_its_own_documents(corpus: Built) -> None:
    documents, truth = corpus
    titles, titled = {one["external_id"]: one["title"] for one in documents}, 0
    for one in truth["questions"]:
        if one.get("by") != "same name":
            continue
        of = {titles[truth["facts"][fact]["document"]].split(",")[0] for item in one["items"] for fact in item["facts"]}
        [trade] = {key for words in WORDS.values() for key, group in words["groups"].items() if group["title"] in of}
        titled += planted.trade_of(trade, one["language"]) in one["question"]
    assert titled == 2


def test_a_state_only_grows(corpus: Built) -> None:
    _, truth = corpus
    for one in truth["questions"]:
        if one.get("by") == "state":
            told = [int(truth["names"][side["value"]]["form"]) for side in one["sides"]]
            assert told == sorted(told)


@pytest.mark.parametrize("name", DIGESTS)
def test_the_files_are_the_same_bytes_on_any_host(name: str, tmp_path: Path) -> None:
    planted.main(name, str(tmp_path))
    held = [(tmp_path / f"{part}.json").read_bytes() for part in ("documents", "truth")]
    assert tuple(hashlib.sha256(one).hexdigest() for one in held) == DIGESTS[name]
