"""The synthetic corpora of the agent's gate (tools/agent/planted.py): what is planted stands where the truth says, in a
chunk of its own, under names that nothing else begins with."""

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from fractions import Fraction
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

import planted
import pytest
from ig_common.forms import lemma
from ig_ingestion import demonstrations
from ig_ingestion.splitter import split
from planted import CASES, DESIGN, TOPICS, VARIED, WORDS, Fact, Paper, World, built
from score import folded, stated

Built = tuple[list[dict[str, Any]], dict[str, Any]]
DIGESTS = {  # SHA-256 of `documents.jsonl` and of `truth.json` of the corpora that are written again from their seed
    "dev": (
        "21dff8da8a72586bb3e08966cf42b54ada1859d52ad89e2a370a6a3c698f37a8",
        "9d866c1dc1a1f030bcd4edbcb0be683dc5c454156239a1e97b217c71d1ff23c0",
    ),
    "test": (
        "f43a204cbcd79a579d6f65e60fdc549a1483c867ffc208b0f4322f3d9881728d",
        "0749f26cb974cb85bf22176e6d51f98354771dc5d9bea6fe254b0131add800f8",
    ),
}
SUMS = [planted.EVALS / "suites" / suite / "SHA256SUMS" for suite in ("agent-cases", "agent-cases-2")]


@cache
def made(name: str) -> Built:
    return built(**DESIGN["corpora"][name])


@pytest.fixture(scope="module", params=DESIGN["corpora"])
def named(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture(scope="module")
def design(named: str) -> dict[str, Any]:
    return dict(DESIGN["corpora"][named])


@pytest.fixture(scope="module")
def corpus(named: str) -> Built:
    return made(named)


@pytest.fixture(scope="module", params=[name for name, of in DESIGN["corpora"].items() if "cases" in of])
def inflected(request: pytest.FixtureRequest) -> Built:
    """A corpus whose Ukrainian texts write a name in Cyrillic and by its case."""
    return made(request.param)


@pytest.fixture(scope="module", params=[name for name, of in DESIGN["corpora"].items() if "places" in of])
def mapped(request: pytest.FixtureRequest) -> tuple[list[dict[str, Any]], dict[str, Any], list[float]]:
    """A corpus in which a subject of no name has a place on the map, and the shares of its places."""
    return *made(request.param), DESIGN["corpora"][request.param]["places"]


def test_a_seed_gives_one_corpus_and_another_seed_another(corpus: Built, design: dict[str, Any]) -> None:
    documents, _ = corpus
    assert json.dumps(built(**design)) == json.dumps(corpus)
    other, _ = built(**design | {"seed": design["seed"] + 1})
    assert not {one["text"] for one in documents} & {one["text"] for one in other}


def test_the_two_languages_have_the_same_words_to_say_it_with() -> None:
    def shape(part: Any) -> Any:
        if isinstance(part, dict):
            return {key: shape(one) for key, one in part.items() if key not in ("names", "stems", "generic", "kinds")}
        return len(part) if isinstance(part, list) else set(re.findall(r"{(\w+)", part))

    assert shape(WORDS["en"]) == shape(WORDS["uk"])
    assert shape(WORDS["en"] | CASES["en"]) == shape(WORDS["uk"] | CASES["uk"])
    assert shape(VARIED["en"]) == shape(VARIED["uk"])


def test_the_questions_are_as_many_as_the_design_says_and_name_what_there_is(
    corpus: Built, design: dict[str, Any]
) -> None:
    documents, truth = corpus
    questions, ids = truth["questions"], {one["id"] for one in truth["questions"]}
    asked = DESIGN["questions"] | {"comparison": sum(design["comparison"].values())}
    asked |= {"sweep": 20} if "places" in design else {}
    assert Counter(one["family"] for one in questions) == asked and len(ids) == len(questions)
    assert len(documents) == DESIGN["documents"] == len({one["title"] for one in documents})
    for one in questions:
        items, sides = one["items"], one.get("sides", [])
        facts = [fact for item in items for fact in item["facts"]] + [side["fact"] for side in sides]
        keys = [key for item in items for key in item["state"]] + [side["value"] for side in sides]
        keys += one.get("bystanders", []) + one.get("mixed", []) + ([one["about"]] if "about" in one else [])
        facts, keys = facts + one.get("plain", {}).get("facts", []), keys + one.get("plain", {}).get("state", [])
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
                assert all(written(names[key], said) for key in stated)


def written(named: dict[str, Any], text: str) -> bool:
    """Whether a text writes a name in either script, in Cyrillic by any case."""
    other = r"\w* ".join(named.get("other", "\0").split())
    return named["form"] in text or re.search(rf"\b{other}", text) is not None


def test_a_word_is_drawn_again_where_one_that_is_there_begins_it_or_it_begins_one_in_either_script() -> None:
    first, second = (world := World(random.Random(1))).word(), world.word()
    for there in (first, first[:4], f"{first}s", first.translate(planted.CYRILLIC)):
        assert World(random.Random(1), stems={there}).word() == second
    assert World(random.Random(1), stems={first[1:]}).word() == first


def test_a_name_is_stated_by_each_of_its_spellings_and_no_number_is_planted_twice(
    corpus: Built, design: dict[str, Any]
) -> None:
    names = corpus[1]["names"].values()
    twice = [one for one in names if "other" in one]
    assert all(stated(one, folded(one[form])) for one in twice for form in ("form", "other"))
    if "cases" not in design:  # there every name has two, and a text the one of its language
        said = "\n".join(one["text"] for one in corpus[0])
        assert len(twice) == 12 and all(one["form"] in said and one["other"] in said for one in twice)
    exact = [one["form"] for one in names if one.get("exact")]
    assert len(exact) == len(set(exact)) > 100


def test_no_planted_word_begins_another_or_a_word_of_the_vocabularies(corpus: Built, design: dict[str, Any]) -> None:
    _, truth = corpus
    twins = defaultdict(int)
    words = []
    for one in truth["names"].values():
        if one["label"] not in ("topic", "value", "part"):
            twins[one["form"]] += 1
            words += [word for form in one["forms"] for word in form] if twins[one["form"]] == 1 else []
    assert sorted(twins.values())[-3:] == [1, 2, 2]  # the two things of one name
    assert len(words) == len(set(words)) > 500
    ordered = sorted([*words, *planted.VOCABULARY, *(planted.words_of(VARIED) if "places" in design else ())])
    wrong = [(a, b) for a, b in zip(ordered, ordered[1:], strict=False) if b.startswith(a) and {a, b} & set(words)]
    assert not wrong


def test_the_days_tell_a_difference_that_has_them_from_one_that_has_none(corpus: Built, design: dict[str, Any]) -> None:
    documents, truth = corpus
    day = {one["external_id"]: one["metadata"].get("date") for one in documents}
    compared = [one for one in truth["questions"] if one["family"] == "comparison"]
    assert Counter(one["by"] for one in compared) == design["comparison"]
    for one in compared:
        dates = [side["date"] for side in one["sides"]]
        assert dates == [day[truth["facts"][side["fact"]]["document"]] for side in one["sides"]]
        assert dates == [None, None] if one["by"] == "undated" else dates == sorted(set(dates))
    assert sum(one is None for one in day.values()) == 2 * design["comparison"]["undated"]
    assert all(one["metadata"]["kind"] for one in documents)


def test_a_part_of_a_whole_and_a_name_without_a_tie_stand_where_the_flow_looks_for_them(corpus: Built) -> None:
    documents, truth = corpus
    texts, names = {one["external_id"]: one["text"] for one in documents}, truth["names"]
    for one in truth["questions"]:
        if one["family"] == "chain":  # a document that names a part's maker does not name the whole
            of = {truth["facts"][fact]["document"] for item in one["items"] for fact in item["facts"]}
            assert len(of) == DESIGN["sizes"]["chain_parts"] + 2
            makers = Counter(item["state"][0] for item in one["items"][::2])
            assert sorted(makers.values()) == [1] * 7 + [3]  # each with a number of its own
            assert not any(written(names[one["about"]], texts[document]) for document in of)
        if one["family"] == "roster":
            of = {truth["facts"][fact]["document"] for item in one["items"] for fact in item["facts"]}
            [bystander] = [names[key] for key in one["bystanders"]]
            assert all(written(names[one["about"]], texts[document]) for document in of)
            assert sum(written(bystander, texts[document]) for document in of) == 1 and len(one["items"]) >= 15
            named = {key for item in one["items"] for key in item["state"]} | {one["about"], *one["bystanders"]}
            named |= {*one.get("plain", {}).get("state", [])}
            others = [name for key, name in names.items() if key not in named and name["label"] != "topic"]
            said = "\n".join(texts[document] for document in of)
            assert not any(written(other, said) for other in others)  # `this machine` is one
            for item in one["items"]:  # a passage that does not name it is held with the one of its document that does
                read = [truth["facts"][fact] for fact in item["facts"]]
                naming = {
                    at["document"]
                    for at in read
                    if written(names[one["about"]], texts[at["document"]][at["start"] : at["end"]])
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
        bearing = {
            doc["title"].split(",")[0] for doc in documents if written(truth["names"][one["about"]], doc["text"])
        }
        titles_of = [{words["groups"][of]["title"] for words in WORDS.values()} for of in WORDS["en"]["groups"]]
        assert sum(bool(some & bearing) for some in titles_of) == 2  # and of whatever else is said of either
    assert titled == 2


def test_a_state_only_grows(corpus: Built) -> None:
    _, truth = corpus
    for one in truth["questions"]:
        if one.get("by") == "state":
            told = [int(truth["names"][side["value"]]["form"]) for side in one["sides"]]
            assert told == sorted(told)


# Where a subject of no name has a place on the map.


def test_every_kind_of_sentence_has_at_least_eight_forms_in_a_corpus_with_places() -> None:
    for said in planted.SAID.values():
        families = {key: said[key] for key in ("links", "roles", "passing", "apart", "maker", "part", "detail")}
        families |= {"founded": said["founded"], "states": said["states"]} | said["stated"]
        families |= {key: one["says"] for of in ("types", "subjects", "parts") for key, one in said[of].items()}
        short = {key: len(set(forms)) for key, forms in families.items() if len(set(forms)) < 8}
        assert len(families) == 32 and not short


def test_the_papers_of_a_subject_lie_in_three_places_by_the_shares_and_the_rest_apart(
    mapped: tuple[list[dict[str, Any]], dict[str, Any], list[float]],
) -> None:
    _, truth, shares = mapped
    topic = {paper: key for key, papers in truth["papers"].items() if "," in key for paper in papers}
    subjects = [one for one in truth["questions"] if one.get("by") == "subject"]
    assert len(subjects) == 12 and Counter(one["language"] for one in subjects) == {"en": 6, "uk": 6}
    for one in subjects:
        of = Counter(topic[truth["facts"][item["facts"][0]]["document"]] for item in one["items"])
        homes = [round(share * of.total()) for share in shares]
        assert sorted(of.values(), reverse=True) == homes + [1] * (of.total() - sum(homes))
        [first, second, third] = [key.split(", ")[0] for key, _ in of.most_common(3)]
        assert first == third != second


def test_a_paper_keeps_to_one_topic_and_the_truth_knows_which(
    mapped: tuple[list[dict[str, Any]], dict[str, Any], list[float]],
) -> None:
    documents, truth, _ = mapped
    texts = {one["external_id"]: folded(one["text"]) for one in documents}
    topics = {key: papers for key, papers in truth["papers"].items() if "," in key}
    assert {f"{trade}, {topic}" for trade, of in TOPICS.items() for topic in of} == topics.keys()
    assert Counter(paper for papers in topics.values() for paper in papers) == dict.fromkeys(texts, 1)
    for trade in TOPICS:
        own = [paper for key, papers in topics.items() if key.startswith(f"{trade}, ") for paper in papers]
        assert sorted(truth["papers"][trade]) == sorted(own)
    acts = {
        (f"{trade}, {topic}", spoken): [folded(act) for act in of["acts"]]
        for spoken, words in WORDS.items()
        for trade, group in words["groups"].items()
        for topic, of in group["topics"].items()
    }
    for (key, spoken), own in acts.items():
        told = {paper for paper, text in texts.items() if any(act in text for act in own)}
        assert told == {paper for paper in topics[key] if language(texts[paper]) == spoken}
    whole = {one["external_id"]: one["text"] for one in documents}
    for at in truth["facts"].values():  # a sentence that is planted beside others too
        text = whole[at["document"]]
        assert re.search("[а-яіїєґ]{3}" if language(text) == "uk" else "[a-z]{3}", text[at["start"] : at["end"]])
    asked = {item["papers"] for one in truth["questions"] if one["family"] == "overview" for item in one["items"]}
    assert asked <= truth["papers"].keys() and asked >= set(TOPICS)


def test_a_list_says_how_each_member_is_tied_and_its_papers_hold_a_fact_that_is_not_asked_for(
    mapped: tuple[list[dict[str, Any]], dict[str, Any], list[float]],
) -> None:
    documents, truth, _ = mapped
    texts, names = {one["external_id"]: one["text"] for one in documents}, truth["names"]

    def said(fact: str) -> str:
        at = truth["facts"][fact]
        return texts[at["document"]][at["start"] : at["end"]]

    every = {fact for one in truth["questions"] for item in one["items"] for fact in item["facts"]}
    for one in truth["questions"]:
        if one["family"] == "roster":
            for item in one["items"]:
                [name] = item["state"]
                read, thing = [*map(said, item["facts"])], names[one["about"]]
                whole = any(written(names[name], text) and written(thing, text) for text in read)
                assert item["tie"] == ("near" if whole else "apart")
            assert Counter(item["tie"] for item in one["items"])["near"] * 2 >= len(one["items"])
            [fact], [value] = one["plain"]["facts"], one["plain"]["state"]
            assert names[value]["form"] in said(fact) and written(names[one["about"]], said(fact)) and fact not in every


def test_a_ukrainian_text_writes_an_organization_after_a_noun_of_its_kind_in_its_case(
    mapped: tuple[list[dict[str, Any]], dict[str, Any], list[float]],
) -> None:
    documents, truth, _ = mapped
    text = "\n".join(one["text"] for one in documents if language(one["text"]) == "uk")
    kinds, used = VARIED["uk"]["kinds"], Counter[int]()
    for one in truth["names"].values():
        if one["label"] == "organization":
            forms = kinds[one["form"].split()[-1]]
            [*said] = re.finditer(one["other"], text)
            for name in said:
                before = text[name.start() - 30 : name.start()].lower()
                used[next(n for n, form in enumerate(forms) if before.endswith(f"{form} "))] += 1
    assert used.keys() == {0, 1, 2, 3} and used[0] < used.total() * 2 / 3


# Where the Ukrainian texts write a name by its case.


def test_half_of_every_family_is_asked_in_ukrainian_of_texts_in_its_own_language(inflected: Built) -> None:
    documents, truth = inflected
    texts = {one["external_id"]: one["text"] for one in documents}
    asked = Counter((one["family"], one["language"]) for one in truth["questions"])
    assert all(asked[family, "uk"] == asked[family, "en"] for family in DESIGN["questions"])
    compared = [one for one in truth["questions"] if one["family"] == "comparison"]
    assert len({*Counter((one["by"], one["language"]) for one in compared if one["by"] != "dated").values()}) == 1
    for one in truth["questions"]:
        facts = [fact for item in one["items"] for fact in item["facts"]] + [s["fact"] for s in one.get("sides", [])]
        said = Counter(language(texts[truth["facts"][fact]["document"]]) for fact in facts)
        [other] = {"en", "uk"} - {one["language"]}
        assert said[other] == (said.total() / 3 if one.get("by") == "spellings" else 0)


def language(text: str) -> str:
    return "uk" if len(re.findall("[а-яіїєґ]", text)) > len(text) / 2 else "en"


def test_a_ukrainian_text_writes_a_name_in_cyrillic_and_in_several_cases(inflected: Built) -> None:
    documents, truth = inflected
    texts, endings = {one["external_id"]: one["text"] for one in documents}, Counter[str]()
    own = [
        one for one in truth["names"].values() if one["label"] not in ("part", "value", "topic") and "kind" not in one
    ]
    written = re.compile(rf"\b(?:{'|'.join(one['other'] for one in own)})(\w*)")
    for at in truth["facts"].values():
        text = texts[at["document"]]
        said = text[at["start"] : at["end"]]
        if language(text) == "uk":
            assert not any(one["form"] in said for one in own)
            endings.update(written.findall(said))
    most = Fraction(2, 3) if "papers" in truth else Fraction(1, 2)  # a kind's noun takes the ending of an organization
    assert endings.keys() == {"", "а", "у", "ом"} and endings[""] < endings.total() * most
    for one in truth["questions"]:
        if one["language"] == "uk" and one["family"] in ("profile", "roster", "focused", "chain"):
            asked = truth["names"][one["about"]] if "about" in one else None
            assert not re.search("[A-Za-z]", one["question"]) and (not asked or asked["other"] in one["question"])


def test_a_sentence_beside_others_goes_into_the_paper_with_the_fewest() -> None:
    world, of = World(random.Random(1), False, [0.5, 0.2, 0.1]), {"trade": "t", "language": "en", "day": None}
    fact = Fact("f1", "It is said.")
    world.papers = [Paper(**of, passages=[[fact]] * n) for n in (2, 1, 2)] + [Paper("t", "uk", None, [])]
    assert world.beside(fact, ["t"], "en") and [len(one.passages) for one in world.papers] == [2, 2, 2, 0]
    assert not world.beside(fact, ["another"], "en")
    world.places = []
    assert not world.beside(fact, ["t"], "en")


def test_no_sentence_is_written_that_has_another_for_names_by_case(inflected: Built) -> None:
    def templates(words: Any) -> Iterator[str]:
        for one in words.values() if isinstance(words, dict) else words:
            yield from [one] if isinstance(one, str) else templates(one)

    documents, truth = inflected
    texts, cased = {one["external_id"]: one["text"] for one in documents}, CASES["uk"]
    instead = [re.sub(r"\{.*?\}", "N", one) for one in templates(cased)]
    plain = [
        re.compile(re.sub(r"\\\{.*?\\\}", ".+", re.escape(one)))
        for one in templates({key: WORDS["uk"][key] for key in cased.keys() & WORDS["uk"].keys()})
    ]
    plain = [one for one in plain if not any(map(one.fullmatch, instead))]
    said = [texts[at["document"]][at["start"] : at["end"]] for at in truth["facts"].values()]
    assert len(plain) > 10 and not [one.pattern for one in plain if any(map(one.fullmatch, said))]


def test_the_cases_of_a_name_have_one_lemma_but_for_the_three_that_are_to_have_more(inflected: Built) -> None:
    _, truth = inflected
    apart = [one for one in truth["names"].values() if one.get("apart")]
    for one in truth["names"].values():
        if one["label"] in DESIGN["entity_types"]:
            for word in one["other"].lower().split():
                assert (len({lemma(word + ending) for ending in planted.ENDINGS}) > 1) == (one in apart)
    focused = [one for one in truth["questions"] if one["family"] == "focused"]
    asked = Counter(one["language"] for one in focused if any(name["other"] in one["question"] for name in apart))
    assert asked == {"uk": 3} and len(apart) == 3


def test_two_variants_have_a_value_each_and_the_later_one_replaces_nothing(inflected: Built) -> None:
    documents, truth = inflected
    texts = {one["external_id"]: one["text"] for one in documents}
    for one in truth["questions"]:
        if one.get("by") == "variant":
            says = [
                texts[at["document"]][at["start"] : at["end"]]
                for at in (truth["facts"][s["fact"]] for s in one["sides"])
            ]
            [first, second] = [re.sub(r"\d+", "N", said) for said in says]
            assert first != second and one["sides"][0]["date"] < one["sides"][1]["date"]
            pairs = [pair for of in CASES[one["language"]]["variants"].values() for pair in of]
            assert any(
                all(part.split("}")[1].split("{")[0] in said for part, said in zip(pair, says, strict=True))
                for pair in pairs
            )


@pytest.mark.parametrize("name", DESIGN["corpora"])
def test_the_files_are_the_same_bytes_on_any_host_and_those_of_a_frozen_corpus(name: str, tmp_path: Path) -> None:
    """A change of the generator that fails here for a frozen corpus writes a new version of it, under a new name."""
    planted.main(name, str(tmp_path))
    written = [(tmp_path / part).read_bytes() for part in ("documents.jsonl", "truth.json", "questions.md")]
    if name in DIGESTS:
        assert tuple(hashlib.sha256(one).hexdigest() for one in written[:2]) == DIGESTS[name]
    else:
        documents, folder = planted.placed(name)
        assert written == [one.read_bytes() for one in (documents, folder / "truth.json", folder / "questions.md")]


def test_the_frozen_corpora_are_those_that_the_sums_name() -> None:
    lines = [(sums.parent, *line.split("  ")) for sums in SUMS for line in sums.read_text("utf-8").splitlines()]
    held = {(folder / name).resolve(): digest for folder, digest, name in lines}
    parts = ("truth.json", "questions.md")
    frozen = {
        path
        for documents, folder in map(planted.placed, DESIGN["committed"])
        for path in (documents, *(folder / part for part in parts))
    }
    assert held.keys() == frozen
    assert {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in held} == held


def test_a_run_s_set_is_named_by_its_version_and_by_the_hash_of_its_documents_and_truth(tmp_path: Path) -> None:
    documents, folder = planted.placed("dev-cases")
    digest = hashlib.sha256(documents.read_bytes() + (folder / "truth.json").read_bytes()).hexdigest()
    assert planted.dataset("dev-cases") == {"name": "dev-cases", "version": 1, "sha256": digest}
    for part in ("documents.jsonl", "truth.json"):
        (tmp_path / part).write_text(part, encoding="utf-8")
    assert planted.dataset(tmp_path)["version"] is None  # a corpus of one's own


def test_a_question_s_row_says_how_much_an_answer_has_to_state() -> None:
    _, truth = planted.stored("dev-cases")
    rows = dict(re.findall(r"^\| `([^`]+)` \| .* \| (\d+) \|$", planted.listed("dev-cases", truth), re.M))
    assert len(rows) == len(truth["questions"]) == 76
    of = {one["id"]: one for one in truth["questions"]}
    assert rows["profile-1"] == str(len(of["profile-1"]["items"])) and rows["comparison-1"] == "2"


@pytest.mark.parametrize(
    ("corpus", "card", "values"),
    [
        ("dev-cases", "agent-cases-dev", DESIGN["analytics"]),
        ("dev-cases-2", "agent-cases-2-dev", DESIGN["analytics"] | DESIGN["places"]["analytics"]),
    ],
)
def test_the_demonstration_s_corpus_is_the_one_the_gate_is_read_on(
    corpus: str, card: str, values: dict[str, Any]
) -> None:
    """Its card in `evals/demos` holds what `ready.py load` reads from the design and from the shipped profile."""
    [one] = [one for one in demonstrations.listed(planted.EVALS / "demos") if one.name == card]
    assert one.unavailable is None and one.card is not None
    assert one.card.entity_types == {"entities": [{"label": label} for label in DESIGN["entity_types"]]}
    [shipped] = json.loads(files("ig_analytics").joinpath("live.json").read_text("utf-8"))
    [profile] = one.card.profiles
    assert (profile.kind, profile.name) == ("analytics", "agent-gate")
    assert profile.config == shipped["config"] | values
    documents, _ = planted.stored(corpus)
    declared = demonstrations.declared(planted.EVALS / "demos", card)
    assert declared == [(doc["external_id"], doc["title"]) for doc in documents] and len(declared) == one.card.documents
