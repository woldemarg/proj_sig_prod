"""`POST /entities:search` (07 §7.7; docs/agent/01-toolset-ssd.md §5.4; plan A3.3): the three matches and their order, a
name's case forms, an entity that no form leads to, the counts inside a scope against the oracle, refusals, plans and
time."""

import logging
import random
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
import scopes
from entitytest import bound, document, sealed, settle
from fastapi.testclient import TestClient
from ig_common.forms import words
from ig_navigation import entities, scope
from ingestiontest import READER
from navigationtest import C, client, planned
from pgtest import connect, needs_database
from psycopg.rows import dict_row
from scopetest import WORDS, holding

URL = f"{C}/entities:search"
ENTITY = (
    "INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, resolution_profile,"
    " created_change_seq) VALUES ('c', %s, %s, %s, 'resolution:x', 1) RETURNING entity_id"
)
FORM = "INSERT INTO entity.forms VALUES ('c', %s, %s, 'canonical', %s, 'resolution:x')"
LONG = "One Two Three Four Five Six Seven"


def named(url: str) -> SimpleNamespace:
    """`holding`, its five entities with their forms, and more of them: names that share words, one name of two
    labels, a name of Cyrillic words, and two that no projectable form leads to. The graph has linked `beta` alone."""
    m = holding(url)
    more = {
        "alpha": ("Alpha Beta", "kind"),
        "other": ("Alpha Beta", "sort"),
        "turned": ("Beta of Alpha", "kind"),
        "begun": ("Alphabet Betas", "kind"),
        "beta": ("Beta", "kind"),
        "owl": ("Нова Хвиля", "kind"),
        "long": (LONG, "kind"),
        "short": ("Qx", "kind"),
        "under": ("Alp_a Beta", "kind"),
    }
    with connect(url) as admin:
        for key, (name, label) in more.items():
            [(entity,)] = admin.execute(ENTITY, (key, name, label)).fetchall()
            setattr(m, key, entity)
            admin.execute(FORM, (words(name), entity, key not in ("long", "short")))
        for name, entity in (("ada", m.ada), ("bo", m.bo), ("cy", m.cy), ("hub", m.hub), ("old", m.old)):
            admin.execute(FORM, (name, entity, True))
        admin.execute(
            "INSERT INTO graph.entity_nodes (entity_id, corpus_id, mention_degree, name_degree, any_degree,"
            " anchor_status, name_status, status) VALUES (%s, 'c', 1, 7, 7, 'singleton', 'hub', 'active')",
            (m.beta,),
        )
        admin.execute(
            "INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, label, score)"
            " VALUES ('c', %s, %s, 'mention', 'kind', 0.9)",
            (m.a1, m.beta),
        )
    return m


def asked(c: TestClient, name: str, **body: Any) -> dict[str, Any]:
    answer = c.post(URL, headers=READER, json={"name": name} | body)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()
    return found


def matches(c: TestClient, name: str, **body: Any) -> list[tuple[str, str]]:
    return [(item["ref"], item["match"]) for item in asked(c, name, **body)["items"]]


def listed(match: str, *numbers: int) -> list[tuple[str, str]]:
    return [(f"entity:{number}", match) for number in numbers]


# What a name meets.


@needs_database
def test_an_equal_form_comes_before_one_that_holds_the_words_and_that_before_one_they_begin(url: str) -> None:
    m = named(url)
    with client(url) as c:
        assert matches(c, "alpha beta") == [
            *listed("exact", m.alpha, m.other),  # one name on two entities: both
            *listed("words", m.turned),
            *listed("prefix", m.begun),
        ]
        whole = listed("words", m.alpha, m.other, m.turned, m.under)
        assert matches(c, "Beta") == [*listed("exact", m.beta), *whole, *listed("prefix", m.begun)]
        assert matches(c, "bet alph") == listed("prefix", m.alpha, m.other, m.turned, m.begun)
        assert matches(c, "alp_a") == listed("words", m.under)  # a character of a pattern is itself
        assert matches(c, "lpha") == matches(c, "alpha gamma") == []


@needs_database
def test_an_entity_comes_once_by_its_best_match(url: str) -> None:
    m = named(url)
    with connect(url) as admin:  # `beta`, which a chunk mentions, has two forms and a name of its own
        admin.execute("UPDATE entity.entities SET canonical_form = 'X' WHERE entity_id = %s", (m.beta,))
        admin.execute(FORM, ("beta gamma", m.beta, True))
    with client(url) as c:
        assert matches(c, "beta")[0] == (f"entity:{m.beta}", "exact")
        assert matches(c, "beta", scope={}) == listed("exact", m.beta)


@needs_database
def test_a_name_s_case_forms_and_punctuation_meet_its_form(url: str) -> None:
    m = named(url)
    with client(url) as c:
        for name in ("Нова Хвиля", "нової хвилі", "«Нову Хвилю»"):
            assert matches(c, name) == listed("exact", m.owl)
        assert matches(c, "хвилі") == listed("words", m.owl)
        assert matches(c, " Alpha, Beta's ")[0] == (f"entity:{m.alpha}", "exact")


@needs_database
def test_a_form_that_begins_as_an_article_does_is_met_by_its_own_words(url: str) -> None:
    m = named(url)
    with connect(url) as admin:
        admin.execute(FORM, ("a gamma", m.under, True))  # of a name such as A/Gamma
    with client(url) as c:
        for name in ("A/Gamma", "a gamma"):
            assert matches(c, name) == listed("exact", m.under), name


@needs_database
def test_a_name_as_a_text_has_it_meets_the_entity_the_registry_made_of_that_text(url: str) -> None:
    """Through the resolver itself: the article and the marks a mention loses, a searched name loses too."""
    bound(url)
    document(url, "a", ["When the Alpha Beta came, One Two Three Four Five Six Seven spoke of «Нову Хвилю»."])
    sealed(url)
    settle(url)
    with connect(url) as admin:
        found = dict(admin.execute("SELECT canonical_key, 'entity:' || entity_id FROM entity.entities").fetchall())
    with client(url) as c:
        for key, names in {
            "alpha beta": ("Alpha Beta", "The Alpha Beta", "the «Alpha  Beta»", "alpha beta,"),
            LONG.lower(): (LONG, f"The {LONG}", f'"{LONG.replace(" ", "  ")}"'),
        }.items():
            for name in names:
                assert matches(c, name) == [(found[key], "exact")], name
        assert matches(c, "the alp") == [(found["alpha beta"], "prefix")]


@needs_database
def test_an_entity_that_no_form_leads_to_is_found_by_its_own_name_as_written(url: str) -> None:
    m = named(url)
    with client(url) as c:
        assert matches(c, f" {LONG.upper()} ") == listed("exact", m.long)
        assert matches(c, "qx") == listed("exact", m.short)
        assert matches(c, "Two Three") == []
        with connect(url) as admin:
            admin.execute("UPDATE entity.entities SET canonical_form = '№ Щ' WHERE entity_id = %s", (m.short,))
        assert matches(c, " № щ ") == listed("exact", m.short)
        assert matches(c, "№") == matches(c, "?!") == []  # no word, so no form: not every form


@needs_database
def test_an_item_shows_the_entity_and_its_place_in_the_graph(url: str) -> None:
    m = named(url)
    with client(url) as c:
        [first, second, *_] = asked(c, "beta")["items"]
        [old] = asked(c, "old")["items"]
        [cy] = asked(c, "cy")["items"]
    shown = {"name": "Beta", "label": "kind", "status": "active", "redirect": None, "match": "exact"}
    counts = {"chunks": 1, "mention_degree": 1, "name_degree": 7, "anchor_status": "singleton", "name_status": "hub"}
    assert first.pop("specificity") > 0 and first == {"ref": f"entity:{m.beta}"} | shown | counts
    unlinked = {"chunks": 0, "mention_degree": 0, "name_degree": 0, "specificity": None}
    assert second.items() >= (unlinked | {"anchor_status": "singleton", "name_status": "singleton"}).items()
    assert (old["status"], old["redirect"], cy["status"]) == ("merged", [f"entity:{m.ada}"], "dormant")


@needs_database
def test_the_most_mentioned_come_first_and_a_page_says_that_it_was_cut(url: str) -> None:
    m = named(url)
    with connect(url) as admin:
        admin.execute("UPDATE entity.forms SET form_words = 'same ' || entity_id WHERE entity_id < %s", (m.alpha,))
    order = listed("words", m.hub, m.bo, m.ada, m.cy, m.old)  # by 4, 3, 2, 1 and 0 mentions
    with client(url, max_nodes=4) as c:
        assert matches(c, "same") == order[:4] == matches(c, "same", limit=9)
        cut, none = asked(c, "same", limit=2), asked(c, "nobody")
        assert ([item["ref"] for item in cut["items"]], cut["total"], cut["truncated"]) == (
            [ref for ref, _ in order[:2]],
            5,
            True,
        )
        assert (none["total"], none["truncated"], none["basis"]) == (0, False, cut["basis"])
        with client(url) as wide:
            assert not asked(wide, "same", limit=5)["truncated"]  # the whole list
            assert asked(wide, "same", limit=4)["truncated"]  # all but its last
        assert matches(c, "alpha beta", labels=["sort", "none"]) == listed("exact", m.other)
        assert asked(c, "alpha beta", labels=["none"])["total"] == 0


# Inside a scope.


@needs_database
def test_inside_a_scope_an_entity_counts_the_chunks_that_mention_it(url: str) -> None:
    m = named(url)
    with connect(url) as admin:
        admin.execute("UPDATE entity.forms SET form_words = 'same ' || entity_id WHERE entity_id < %s", (m.alpha,))
    with connect(url) as admin, client(url) as c:
        corpus = scopes.Corpus(admin, "c", m.r1)
        only = asked(c, "same", scope={"all": [{"in": [f"chunk:{m.b0}"]}]})
        assert [(item["ref"], item["chunks"], item["mention_degree"]) for item in only["items"]] == [
            (f"entity:{m.hub}", 1, 4),
            (f"entity:{m.bo}", 1, 3),
        ]  # and not ada, which a `name` link alone ties to it
        assert (only["total"], only["scope_size"], only["resolved"]) == (2, {"chunks": 1, "documents": 1}, [])
        merged = asked(c, "same", scope={"all": [{"in": [f"concept:{m.k4}"]}]})
        assert merged["resolved"] == [{"from": f"concept:{m.k4}", "to": [f"concept:{m.k1}"]}]
        assert "scope_size" not in (bare := asked(c, "same")) and "resolved" not in bare

        rng, met = random.Random(7), 0
        for _ in range(40):
            one = scopes.drawn(corpus, WORDS, rng, rng.randint(1, 3))
            chunks, _ = corpus.scope(one)
            expected = {
                f"entity:{entity}": count
                for entity in (m.ada, m.bo, m.cy, m.hub, m.old)
                if (count := len(corpus.linked.get(("mention", entity), set()) & chunks))
            }
            answer = asked(c, "same", scope=one)
            assert {item["ref"]: item["chunks"] for item in answer["items"]} == expected, one
            met += bool(expected)
        assert met > 10


# What a request may ask, and what is said of it.


@needs_database
def test_a_request_of_another_shape_is_refused(url: str) -> None:
    holding(url)
    with client(url) as c:
        assert c.post(URL, headers=READER, json={"name": "a"}).status_code == 200
        for body in (
            {},
            {"name": ""},
            {"name": "a" * 201},
            {"name": "a\0"},
            {"name": "a", "labels": []},
            {"name": "a", "labels": ["a\0"]},
            {"name": "a", "label": ["kind"]},
            {"name": "a", "limit": 0},
            {"name": "a", "scope": {"al": []}},
            {"name": "a", "cursor": "1"},
        ):
            answer = c.post(URL, headers=READER, json=body)
            assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request"), body


@needs_database
def test_the_log_has_no_name(url: str, caplog: pytest.LogCaptureFixture) -> None:
    named(url)
    with caplog.at_level(logging.INFO, logger="ig_common.http"), client(url) as c:
        asked(c, "Alpha Beta", limit=1)
        asked(c, "Alpha Beta", scope={"all": [{"text": ["alpha"]}]})
    [bare, inside] = [record.operation for record in caplog.records if hasattr(record, "operation")]
    assert bare.pop("seconds") >= 0 and inside.pop("seconds") >= 0
    assert bare == {"name": "searchEntities", "truncated": True, "status": 200}
    size = {"chunks": 2, "documents": 1}
    assert inside == {"name": "searchEntities", "scope": ["text 1"], "size": size, "truncated": False, "status": 200}


# How it reads.


def registry(admin: psycopg.Connection, m: SimpleNamespace, names: int) -> None:
    """So many entities more, each with a form that begins with `common`, and mentioned in a chunk."""
    admin.execute(
        "INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, resolution_profile,"
        " created_change_seq) SELECT 'c', 'n' || g, 'Common ' || g, 'kind', 'resolution:x', 1"
        " FROM generate_series(1, %s) g",
        (names,),
    )
    many = "FROM entity.entities WHERE canonical_key LIKE 'n%'"
    admin.execute(
        "INSERT INTO entity.forms SELECT 'c', lower(canonical_form), entity_id, 'canonical', true, 'resolution:x'"
        f" {many}"
    )
    admin.execute(
        "INSERT INTO graph.entity_nodes (entity_id, corpus_id, mention_degree, name_degree, any_degree, anchor_status,"
        f" name_status, status) SELECT entity_id, 'c', 1, 0, 1, 'singleton', 'singleton', 'active' {many}"
    )
    admin.execute(
        "INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, label, score)"
        f" SELECT 'c', {m.a0}, entity_id, 'mention', 'kind', 0.5 {many}"
    )


@needs_database
def test_a_name_that_meets_a_whole_registry_is_answered_in_time(url: str) -> None:
    """40,000 names begun by one word, on tables without statistics, in and out of a scope, inside three seconds."""
    m = named(url)
    with connect(url) as admin:
        registry(admin, m, 40000)
    with client(url, timeout=3.0) as c:
        for body in ({}, {"scope": {}}, {"scope": {"all": [{"in": [f"chunk:{m.a0}"]}]}}, {"labels": ["kind"]}):
            assert asked(c, "com", **body)["total"] == 40000
        assert asked(c, "common", scope={"all": [{"in": [f"chunk:{m.a1}"]}]})["total"] == 0


@needs_database
def test_a_search_reads_beside_the_registry_by_index(url: str) -> None:
    """The names are read whole, the corpus's forms and entities; what is found is looked up."""
    m = named(url)
    statements = []
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]
        inside = scope.Scope.model_validate({"all": [{"in": [f"community:{m.t1}"]}]})
        for found in (None, scope.compiled(conn, "c", m.r1, inside)):  # type: ignore[arg-type]
            query, params = entities.statement("c", found, "alpha beta", ["kind"], 5)
            statements.append((str(found is None), query, params))
    planned(url, statements)
