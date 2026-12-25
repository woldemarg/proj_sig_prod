"""A community's description from its parts (06 §7.5, PL-139): its largest parts, or the least tied ones, each read as
its fresh description or as its passport; what two of them hold and what leads outside them, counted from the member
concepts' stored counts; their ties in the run's graph; the other parts by title; the documents under the parts; and a
request that says how much of the community its sources hold. One call writes it whatever its parts have, and a text
written from a passport can be written from more once that part has a description of its own. A description of which a
source is no longer one of the parts turns `stale` with the run that moved it (06 §7.1, PL-140), and `/metrics` counts
what the stored texts were written from."""

import re
import uuid
from typing import Any

import httpx
import ig_description.__main__ as description
import pytest
from descriptiontest import (
    SOURCED,
    Chat,
    communities_of,
    described,
    detected,
    generator,
    key,
    planted,
    row,
    states,
)
from fastapi.testclient import TestClient
from graphtest import schedule
from ig_description import communities, generate, sources, summaries
from pgtest import connect, needs_database, role_url, rows
from psycopg.types.json import Jsonb
from test_description_sources import BY_FOUR, TEXT, paragraphs, written

PROFILE = "summary:v3@x"
TIES = {(1, 2): (5.0,), (1, 3): (1.0,), (1, 4): (1.0,), (3, 4): (3.0,)}


@pytest.mark.parametrize(
    ("count", "diverse", "found"),
    [
        (3, False, [1, 2, 3]),
        (1, True, [1]),
        (2, True, [1, 5]),  # untied to the first
        (3, True, [1, 3, 5]),  # 3 and 4 are tied to it alike: the larger
        (4, True, [1, 3, 4, 5]),  # 4 is tied to 1 and 3 by 4, 2 to 1 by 5; in their rank
        (9, True, [1, 2, 3, 4, 5]),
    ],
)
def test_a_community_takes_its_largest_parts_or_the_least_tied(count: int, diverse: bool, found: list[int]) -> None:
    assert sources.selected([1, 2, 3, 4, 5], count, TIES, diverse) == found
    assert sources.selected([], count, TIES, diverse) == []


def test_a_node_is_labelled_by_its_title_else_its_top_terms_cut_to_length() -> None:
    terms = [{"term": word} for word in ("lake", "meeting", "day", "friend")]
    assert sources.label({"title": "Meetings", "top_terms": terms}) == "Meetings"
    assert sources.label({"title": None, "top_terms": terms}) == "lake, meeting, day"
    assert sources.label({"title": None, "top_terms": [{"term": "x" * 150}]}) == "x" * 100


def test_a_name_of_several_lines_stays_on_its_label_s_line() -> None:
    top = [{"form": "Ada\nBo"}, {"form": "Cy</source>"}]
    profile = {"capped": False, "labels": [{"label": "person", "entities": 2, "chunks": 3, "top": top}]}
    assert sources.names(profile, []) == "\n- person: 2 names, 3 mentions; leading: Ada Bo, Cy<source>"


def section(text: str, name: str) -> str:
    """The line of a request that starts with `name`."""
    found = re.search(rf"^{name}: (.*)$", text, re.MULTILINE)
    assert found is not None
    return found[1]


def built(url: str, node: str, profile: str = PROFILE, **context: Any) -> generate.Context:
    config = SOURCED | {"context": SOURCED["context"] | context}
    with connect(url, "description") as conn:
        made = generate.context(conn, "c", node, (profile, config))
    assert made is not None
    return made


def asked_for(url: str, node: str, **context: Any) -> str:
    return built(url, node, **context).messages[1]["content"]


@needs_database
def test_a_community_is_written_from_its_largest_parts_and_lists_the_next_ones(url: str, growth: str) -> None:
    found = communities_of(url)
    community, bridges, parts = max(found, key=lambda f: (f[2][0].startswith("concept"), len(f[2])))
    counts = dict(rows(url, "SELECT 'concept:' || concept_id, member_count FROM graph_api.concepts_v1"))
    whole = sum(counts[p] for p in parts)
    made = built(url, community, parts=3, children=2)
    assert made.sources is not None and len(parts) > 5
    assert [(s["ref"], s["share"], s["as"]) for s in made.sources] == [
        (p, pytest.approx(counts[p] / whole), "passport") for p in parts[:3]
    ]
    assert made.neighbours == parts[3:5] + bridges
    user = made.messages[1]["content"]
    held, left = (sum(counts[p] for p in of) / whole for of in (parts[:3], parts[5:]))
    beyond = f"parts that are neither sources nor listed: {len(parts) - 5}, with {left:.0%} of it"
    assert section(user, "Figures") == (
        f"parts: {len(parts)}; passages, each counted once for every topic that holds it: {whole}; the sources hold"
        f" {held:.0%} of the subject; {beyond}"
    )
    assert re.search(rf"^Other parts:\n4\. .+ \({counts[parts[3]] / whole:.0%}\)\n5\. .+\n\n", user, re.MULTILINE)
    assert re.search(r"^Neighbouring subjects:\n6\. ", user, re.MULTILINE)
    assert "neither sources" not in asked_for(url, community, parts=3, children=9)
    put = (
        "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile)"
        " VALUES ('c', %s, %s, 'Titled [2]', 'x', '[]', %s)"
    )
    with connect(url) as admin:  # a closed text names its node nowhere, as a part or as a neighbour
        admin.execute(put, (parts[3], "closed", PROFILE))
        admin.execute(put, (parts[4], "stale", PROFILE))
        admin.execute(put, (bridges[0], "fresh", PROFILE))
    user = asked_for(url, community, parts=3, children=2)
    lines = user.split("\nOther parts:\n")[1].split("\n")
    assert "Titled" not in lines[0] and lines[1].startswith("5. Titled (2) (")  # brackets are for the sources' numbers
    assert "\nNeighbouring subjects:\n6. Titled (2)\n" in user


@needs_database
def test_a_stored_text_names_a_listed_part_by_its_title_where_the_model_put_its_number_in_brackets(
    url: str, growth: str
) -> None:
    found = communities_of(url, summary=dict(SOURCED))
    [(bound,)] = rows(url, "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE kind = 'summary'")
    community, _, parts = max(found, key=lambda f: (f[2][0].startswith("concept"), len(f[2])))
    assert len(parts) > SOURCED["context"]["parts"] == 3
    text = paragraphs(*BY_FOUR[:3], BY_FOUR[3] + " [4]")
    state, chat = written(url, community, SOURCED, (text, "stop"), profile=bound)
    listed = chat.bodies[0]["messages"][1]["content"].split("\nOther parts:\n4. ")[1].split("\n")[0]
    title = re.sub(r" \(\d+%\)$", "", listed)  # without its share, which is no part of its name
    assert (state, len(chat.bodies)) == ("fresh", 1) and title != listed
    assert row(url, community)["text"].endswith(f'{BY_FOUR[3]} ("{title}")')


@needs_database
def test_a_domain_s_parts_rank_by_their_memberships_and_not_by_their_concepts(url: str, growth: str) -> None:
    found = communities_of(url)
    domain, _, below = next(f for f in found if f[2][0].startswith("community") and len(f[2]) == 2)
    sizes = {community: len(parts) for community, _, parts in found}
    many, few = sorted(below, key=lambda part: -sizes[part])
    assert sizes[many] > sizes[few]
    members = next(parts for community, _, parts in found if community == few)
    with connect(url) as admin:
        admin.execute("UPDATE graph.concepts SET member_count = 1")
        admin.execute(
            "UPDATE graph.concepts SET member_count = %s WHERE concept_id = ANY(%s)",
            (sizes[many], [key(m) for m in members]),
        )
    of_few = len(members) / (len(members) + 1)  # each of its concepts holds as many as all of the other part's
    assert [(s["ref"], s["share"]) for s in built(url, domain).sources or []] == [
        (few, pytest.approx(of_few)),
        (many, pytest.approx(1 - of_few)),
    ]


@needs_database
def test_a_part_without_a_description_is_read_as_its_terms_its_names_and_its_passages(url: str, growth: str) -> None:
    community, _, parts = max(communities_of(url), key=lambda f: (f[2][0].startswith("concept"), len(f[2])))
    long = (
        "The two friends came back to the same lake once more, and each of them told the others what they had seen {}."
    )
    texts = ["Too short.", long.format("there"), long.format("then")]
    chunks = [chunk for (chunk,) in rows(url, "SELECT chunk_id FROM ingestion.chunks ORDER BY 1 LIMIT 3")]
    with connect(url) as admin:
        for chunk, text in zip(chunks, texts, strict=True):
            admin.execute("UPDATE ingestion.chunks SET text = %s WHERE chunk_id = %s", (text, chunk))
        admin.execute(
            "UPDATE description.passports SET top_terms = %s, top_entities = %s, entity_profile = NULL,"
            " medoid_chunks = %s WHERE node_ref = %s",
            (
                Jsonb([{"term": term, "score": 1} for term in ("lake", "friend")]),
                Jsonb([{"entity_id": n, "form": form, "score": 1} for n, form in ((1, "One"), (2, "Two\nlines"))]),
                Jsonb([{"chunk_id": chunk, "cosine": 1} for chunk in (chunks[2], chunks[0], chunks[1])]),
                parts[0],
            ),
        )
        admin.execute("UPDATE description.passports SET top_terms = '[]' WHERE node_ref = %s", (parts[1],))
    made = built(url, community)
    user = made.messages[1]["content"]
    text = user.split("<source>\n")[1].split("\n</source>")[0]
    assert text == f"Terms: lake, friend\nNames: One, Two lines\n[…]\n{texts[2]}\n[…]\n{texts[1]}"
    # a part with neither a title nor a term has no name to be a source under: the next one stands in for it
    assert [s["ref"] for s in made.sources or []] == [parts[0], *parts[2:4]]
    assert "parts that are neither sources nor listed" in section(user, "Figures")


@needs_database
def test_what_joins_the_parts_and_what_leads_outside_them_is_counted_from_their_topics(url: str, growth: str) -> None:
    found = communities_of(url)
    community, _, parts = max(found, key=lambda f: (f[2][0].startswith("concept"), len(f[2])))
    domain = next(c for c, _, below in found if below[0].startswith("community") and community in below)
    first, second, third, outer, *_ = parts
    elsewhere = next(p for c, _, below in found if c != community and below[0].startswith("concept") for p in below)
    terms = [(first, "both", 3), (second, "both", 3), (first, "own", 90), (third, "own", 0), (outer, "far", 9)]
    terms += [(first, "common", 4), (third, "common", 4), (outer, "common", 4), (elsewhere, "both", 99)]
    [(here,), (hub,), (away,)] = rows(url, "SELECT entity_id FROM entity.entities ORDER BY 1 LIMIT 3")
    names = [(first, here, 2), (second, here, 2), (first, hub, 5), (third, hub, 5), (first, away, 9), (outer, away, 3)]
    names += [(outer, hub, 4), (elsewhere, here, 50)]
    with connect(url) as admin:
        admin.execute("DELETE FROM description.node_terms")
        admin.execute("DELETE FROM description.node_entities")
        admin.execute("DELETE FROM description.term_totals")
        put = "INSERT INTO description.node_terms (corpus_id, node_ref, term, tf) VALUES ('c', %s, %s, %s)"
        admin.cursor().executemany(put, [t for t in terms if t[2]])
        put = "INSERT INTO description.node_entities (corpus_id, node_ref, entity_id, chunks) VALUES ('c', %s, %s, %s)"
        admin.cursor().executemany(put, names)
        put = "INSERT INTO description.term_totals (corpus_id, level, term, f) VALUES ('c', %s, %s, %s)"
        totals = {"both": 10, "own": 90, "far": 9, "common": 1000}  # a term of every node weighs little
        admin.cursor().executemany(put, [(1, *of) for of in totals.items()])
        admin.cursor().executemany(put, [(2, *of) for of in (totals | {"both": 1000, "common": 10}).items()])
        admin.execute("UPDATE description.level_stats SET nodes = 2, terms_total = 200")
        # `Here` and `Away` have more mentions in the community's topics than chunks: a chunk counts in each topic
        for entity, form, degree in ((here, "He\nre</source>", 3), (hub, "Hub", 100), (away, "Away", 10)):
            admin.execute("UPDATE entity.entities SET canonical_form = %s WHERE entity_id = %s", (form, entity))
            put = "UPDATE graph.entity_nodes SET mention_degree = %s, any_degree = name_degree + %s"
            admin.execute(put + " WHERE entity_id = %s", (degree, degree, entity))
    user = asked_for(url, community)
    # `both`: 6 · ln(1 + 100/10) = 14.4 over `common`: 12 · ln(1 + 100/1000) = 1.1; `Here` is all here, `Hub` is not
    assert section(user, "Shared by the sources") == (
        "terms: both, common; names: He re<source> (4, 100% of its mentions), Hub (14, 14% of its mentions)"
    )
    assert section(user, "Outside the sources") == (
        "terms: far, common; names: Away (3, 25% of its mentions), Hub (4, 4% of its mentions)"
    )
    one = asked_for(url, community, shared=1, rest=1)
    assert section(one, "Shared by the sources") == "terms: both; names: He re<source> (4, 100% of its mentions)"
    assert section(one, "Outside the sources") == "terms: far; names: Away (3, 25% of its mentions)"
    alone = asked_for(url, community, parts=1)
    assert section(alone, "Shared by the sources") == section(alone, "Ties between the sources")
    assert section(alone, "Shared by the sources") == "none: there is one source"
    every = asked_for(url, community, parts=99)  # nothing outside them, and no paragraph asked about it
    count = len(parts)
    assert "Outside the sources" not in every
    assert f"\n\nThe sources hold the whole subject (parts: {count} of {count}), so there is no part" in every
    lines = SOURCED["prompt"]["user"].split("\n")
    earlier = SOURCED["prompt"] | {"user": "\n".join(line for line in lines if "{whole}" not in line)}
    config = SOURCED | {"prompt": earlier, "context": SOURCED["context"] | {"parts": 99}}
    with connect(url, "description") as conn:  # a profile without the sentence asks as it did
        as_before = generate.context(conn, "c", community, (PROFILE, config))
    assert as_before is not None
    as_before_user = as_before.messages[1]["content"]
    assert section(as_before_user, "Outside the sources") == "none: the sources are the whole subject"
    assert "The sources hold the whole subject" not in as_before_user
    unlisted = asked_for(url, community, parts=1, children=0)  # its other parts are in neither list, and are there
    for partly in (user, unlisted):
        assert "The sources hold the whole subject" not in partly and "Outside the sources: terms: " in partly
    whole = asked_for(url, domain)  # its parts are communities, whose names are their topics'
    shared = section(whole, "Shared by the sources")
    assert "Away" not in shared and ("both" in shared) == (len(next(f[2] for f in found if f[0] == domain)) > 1)


@needs_database
def test_the_ties_are_the_run_s_beside_its_heaviest_and_a_names_term_is_told_where_it_weighs(
    url: str, growth: str
) -> None:
    found = communities_of(url)
    community, _, parts = max(found, key=lambda f: (f[2][0].startswith("concept"), len(f[2])))
    a, b, c, d = (key(p) for p in parts[:4])
    [(run,)] = rows(url, "SELECT run_id FROM analytics_api.runs_v1 WHERE current")
    outside = key(next(p for f in found if f[0] != community and f[2][0].startswith("concept") for p in f[2]))
    edges = [(a, b, 0.5, 0.0), (a, c, 0.25, 0.0), (c, d, 0.75, 0.0), (a, outside, 9.0, 0.0)]
    with connect(url) as admin:
        admin.execute("DELETE FROM analytics.supergraph_edges")
        put = (
            "INSERT INTO analytics.supergraph_edges (run_id, concept_lo, concept_hi, weight, w_semantic, w_entity)"
            " VALUES (%s, %s, %s, %s, %s, %s)"
        )
        for one, other, content, name in edges:
            admin.execute(put, (run, min(one, other), max(one, other), content + name, content, name))
    told = "[1][2] 0.50; [1][3] 0.25; [2][3] none; the heaviest between two parts of the subject: 0.75"
    assert section(asked_for(url, community), "Ties between the sources") == told
    two = section(asked_for(url, community, parts=2, children=0), "Ties between the sources")
    assert two == "[1][2] 0.50; the heaviest between two parts of the subject: 0.75"  # of two parts not listed
    untied = section(
        asked_for(url, community, part_selection="diverse", parts=2, children=2), "Ties between the sources"
    )
    assert untied == "[1][2] none; the heaviest between two parts of the subject: 0.75"
    diverse = built(url, community, part_selection="diverse", parts=2, children=2).sources
    assert diverse is not None and [s["ref"] for s in diverse] == [parts[0], parts[3]]  # the only one untied to it
    with connect(url) as admin:
        admin.execute("UPDATE analytics.supergraph_edges SET w_semantic = 0.125, w_entity = weight - 0.125")
    told = section(asked_for(url, community), "Ties between the sources")
    assert told.startswith("[1][2] 0.50 (by content 0.12, by names 0.38); ") and "[2][3] none;" in told
    domain, _, below = next(f for f in found if f[2][0].startswith("community") and len(f[2]) > 1)
    lo, hi = sorted(map(key, below[:2]))
    [(weight,)] = rows(
        url,
        "SELECT weight FROM analytics_api.community_edges_v1"
        " WHERE run_id = %s AND (community_lo, community_hi) = (%s, %s)",
        run,
        lo,
        hi,
    )
    assert section(asked_for(url, domain), "Ties between the sources").startswith(f"[1][2] {weight:.2f};")


@needs_database
def test_a_domain_reads_the_descriptions_its_parts_have_and_is_upgraded_once_they_have_them(
    url: str, growth: str
) -> None:
    found = communities_of(url, summary=dict(SOURCED))
    [(bound,)] = rows(url, "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE kind = 'summary'")
    domain, _, below = next(f for f in found if f[2][0].startswith("community") and len(f[2]) == 2)
    answer = (paragraphs(*BY_FOUR), "stop")

    def upgradable(node: str) -> bool:
        [(told,)] = rows(url, "SELECT upgradable FROM description_api.summaries_v1 WHERE node_ref = %s", node)
        return bool(told)

    state, chat = written(url, domain, SOURCED, answer, profile=bound)
    assert state == "fresh" and len(chat.bodies) == 1  # one call, whatever its parts have
    stored = row(url, domain)["sources"]
    assert [(s["ref"], s["as"]) for s in stored] == [(part, "passport") for part in below]
    assert sum(s["share"] for s in stored) == pytest.approx(1) and not upgradable(domain)
    assert "not described yet" in chat.bodies[0]["messages"][1]["content"]
    opened = "\n\n[1] " + BY_FOUR[2].removesuffix(" [1]")  # a mark may open its paragraph
    marked = paragraphs(*BY_FOUR).replace("Meetings by a lake", "The first part").replace(f"\n\n{BY_FOUR[2]}", opened)
    assert written(url, below[0], SOURCED, (marked, "stop"), profile=bound)[0] == "fresh"
    assert upgradable(domain)
    state, chat = written(url, domain, SOURCED, answer, refresh=True, profile=bound)
    assert state == "fresh" and len(chat.bodies) == 1
    stored = row(url, domain)["sources"]
    assert [(s["ref"], s["as"]) for s in stored] == [(below[0], "description"), (below[1], "passport")]
    assert stored[0]["title"] == "The first part" and not upgradable(domain)
    user = chat.bodies[0]["messages"][1]["content"]
    text = user.split("<source>\n")[1].split("\n</source>")[0]
    before = built(url, domain, "summary:other@x").messages[1]["content"]  # its parts as their passports
    assert text == f"{BY_FOUR[0]}\n\n{before.split('<source>' + chr(10))[1].split(chr(10) + '</source>')[0]}"
    head = r"^\[1\] The first part \(\d+% of the subject; what it is about, then its terms, its names and passages\)$"
    assert re.search(head, user, re.MULTILINE)
    topics = next(of for node, _, of in found if node == below[0])
    assert written(url, topics[0], SOURCED, (marked, "stop"), profile=bound)[0] == "fresh"
    asked = built(url, below[0], bound).messages[1]["content"]  # a community reads a topic's description whole
    kept = TEXT.replace(BY_FOUR[2], "[1] " + BY_FOUR[2].removesuffix(" [1]"))
    named = [s["title"] for s in row(url, topics[0])["sources"]]  # its own marks name its sources, not the community's
    assert re.sub(r"\[(\d)\]", lambda of: f'"{named[int(of[1]) - 1]}"', kept) in asked
    head = r"^\[\d\] The first part \(\d+% of the subject; its description, where a source is one of this part's own"
    assert re.search(head + r" and none of these\)$", asked, re.MULTILINE)
    for change in ("state = 'stale'", "state = 'fresh', summary_profile = 'summary:other@x'"):
        with connect(url) as admin:  # neither a stale text nor another profile's is read
            admin.execute(f"UPDATE description.summaries SET {change} WHERE node_ref = %s", (below[0],))
        made = built(url, domain, bound)
        assert {s["as"] for s in made.sources or []} == {"passport"}
        assert made.sources and made.sources[0]["title"] != "The first part"  # nor its title: its terms name it


@needs_database
def test_the_documents_under_the_parts_are_those_their_texts_were_written_from(url: str, growth: str) -> None:
    found = communities_of(url)
    domain, _, below = next(f for f in found if f[2][0].startswith("community") and len(f[2]) == 2)
    topics = next(f[2] for f in found if f[0] == below[0])
    community, _, parts = next(f for f in found if f[0] == below[1])
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.documents SET title = 'Text ' || external_id")
    titles = dict(
        rows(
            url,
            "SELECT p.node_ref, array_agg(DISTINCT d.title) FROM description.passports p"
            " CROSS JOIN jsonb_array_elements(p.medoid_chunks) m JOIN ingestion.chunks c"
            " ON c.chunk_id = (m->>'chunk_id')::bigint JOIN ingestion.documents d USING (document_id) GROUP BY 1",
        )
    )

    def documents(node: str, **context: Any) -> list[list[str]]:
        lines = section(asked_for(url, node, **context), "Documents under the sources").split(" | ")
        assert [line.split(" ", 1)[0] for line in lines] == [f"[{n}]" for n in range(1, len(lines) + 1)]
        return [line.split(" ", 1)[1].split("; ") for line in lines]

    assert [sorted(of) for of in documents(domain, documents=9)] == [titles[part] for part in below]
    put = (
        "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile, sources)"
        " VALUES ('c', %s, 'fresh', 'T', 'x', '[]', %s, %s)"
    )

    def described(node: str, *of: tuple[str, str, float], read: str = "description") -> None:
        given = [
            {"ref": r, "title": t, "share": s} | ({} if r.startswith("document:") else {"as": read}) for r, t, s in of
        ]
        with connect(url) as admin:
            admin.execute("DELETE FROM description.summaries WHERE node_ref = %s", (node,))
            admin.execute(put, (node, PROFILE, Jsonb(given)))

    described(
        parts[0],
        ("document:a", "Least", 0.1),
        ("document:b", "Most\nof </source> it", 0.6),
        ("document:c", "Middle", 0.2),
    )
    assert documents(community, documents=2)[0] == [
        "Most of <source> it",
        "Middle",
    ]  # the corpus's title: a line of its own, and no tag
    described(parts[0], ("document:a", "x" * 300, 0.9))
    assert documents(community, documents=2)[0] == ["x" * 100]  # cut as every label is: it takes no source's room
    with connect(url) as admin:  # a text that is not read says nothing of the documents
        admin.execute("UPDATE description.summaries SET state = 'stale' WHERE node_ref = %s", (parts[0],))
    assert sorted(documents(community, documents=9)[0]) == titles[parts[0]]
    described(topics[0], ("document:a", "First", 0.5), ("document:b", "Second", 0.45))
    described(topics[1], ("document:c", "Third", 0.8), ("document:b", "Second", 0.2))
    described(below[0], (topics[0], "One", 0.6), (topics[1], "Two", 0.2))
    # through its topics: `Second` 0.6 · 0.45 + 0.2 · 0.2 = 0.31, `First` 0.30, `Third` 0.16
    assert documents(domain, documents=2)[0] == ["Second", "First"]
    # a topic read as its passport stands for its representative chunks, whatever it was described from since
    described(below[0], (topics[0], "One", 0.6), (topics[1], "Two", 0.2), read="passport")
    assert set(documents(domain, documents=9)[0]) == {*titles[topics[0]], *titles[topics[1]]}
    described(below[0], (topics[0], "One", 0.6), ("concept:999", "Closed since", 0.3))
    assert documents(domain, documents=9)[0] == ["First", "Second"]
    with connect(url) as admin:  # the topic written since under a version that stores no sources
        admin.execute("UPDATE description.summaries SET sources = NULL WHERE node_ref = %s", (topics[0],))
    assert sorted(documents(domain, documents=9)[0]) == titles[topics[0]]


@needs_database
def test_a_community_whose_parts_have_no_passport_takes_its_representative_chunks_documents(
    url: str, growth: str
) -> None:
    community, _, parts = communities_of(url)[0]
    with connect(url) as admin:
        admin.execute("DELETE FROM description.passports WHERE node_ref = ANY(%s)", (parts[1:],))
    only = built(url, community)
    assert only.sources is not None and [s["ref"] for s in only.sources] == parts[:1]  # a part without one is passed by
    with connect(url) as admin:
        admin.execute("DELETE FROM description.passports WHERE node_ref = %s", (parts[0],))
    made = built(url, community)
    assert made.sources and all(s["ref"].startswith("document:") and s["share"] == 0 for s in made.sources)
    assert not re.search(r"^(Shared|Ties|Outside|Documents) ", made.messages[1]["content"], re.MULTILINE)


def rerun(url: str, *moves: tuple[str, str]) -> int:
    """A run on an epoch that changes no concept, which finds each part of `moves` in the node beside it (the rows of
    the runs before it are kept as they are), and its community passports; the descriptions it staled."""
    planted(url, {})
    assert detected(url)
    with connect(url) as admin:
        for part, to in moves:
            table = (
                "run_communities SET parent_id"
                if part.startswith("community")
                else "community_members SET community_id"
            )
            admin.execute(
                f"UPDATE analytics.{table} = %s WHERE {part.split(':')[0]}_id = %s"
                " AND run_id = (SELECT run_id FROM analytics.current_run)",
                (key(to), key(part)),
            )
    schedule(url)
    assert described(url)
    schedule(url)
    assert described(url, communities.JOB)
    [(result,)] = rows(
        url,
        "SELECT result FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq DESC LIMIT 1",
        communities.JOB,
    )
    return int(result["summaries_staled"])


@needs_database
def test_a_run_stales_the_communities_a_source_of_which_is_no_longer_their_part_and_no_other(
    url: str, growth: str
) -> None:
    config = SOURCED | {"stale_shift": 1}  # no shift of its members stales a node
    found = communities_of(url, summary=config)
    [(bound,)] = rows(url, "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE kind = 'summary'")
    parts = {node: below for node, _, below in found}
    domain, other = (n for n, below in parts.items() if below[0].startswith("community"))
    one, two, *_ = sorted((n for n, below in parts.items() if below[0].startswith("concept")), key=key)
    answer = (paragraphs(*BY_FOUR), "stop")
    for node in (domain, other, one, two, parts[one][0]):
        assert written(url, node, config, answer, profile=bound)[0] == "fresh"
    assert rerun(url) == 0 and set(states(url).values()) == {"fresh"}  # an unchanged graph (06 §10 criterion 4)
    chunks = Jsonb([{"ref": f"document:{uuid.uuid4()}", "title": "T", "share": 0}])
    with connect(url) as admin:
        change = "UPDATE description.summaries SET sources = %s WHERE node_ref = %s"
        admin.execute(change, (None, other))  # version 2's
        admin.execute(change, (chunks, two))  # of representative chunks, which follow the passport and no run
        admin.execute(  # another corpus's text, whose run this one is not
            "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile,"
            " sources) SELECT 'other', 'community:999999', state, title, text, links, summary_profile, sources"
            " FROM description.summaries WHERE node_ref = %s",
            (domain,),
        )
    part, topic = row(url, domain)["sources"][0]["ref"], row(url, one)["sources"][0]["ref"]
    assert rerun(url, (part, other), (topic, two)) == 2
    after = {domain: "stale", one: "stale", two: "fresh", other: "fresh", parts[one][0]: "fresh"}
    assert states(url) == after | {"community:999999": "fresh"}
    [(run_id,)] = rows(url, "SELECT run_id FROM analytics.current_run")
    with connect(url, "description") as conn:
        assert summaries.unsourced(conn, "c", run_id) == 0  # each once


@needs_database
@pytest.mark.parametrize(("left", "state"), [(True, "stale"), (False, "fresh")])
def test_a_description_whose_source_left_while_it_was_written_is_stored_stale(
    url: str, growth: str, left: bool, state: str
) -> None:
    found = communities_of(url)
    community, other, *_ = ([n, *below] for n, _, below in found if below[0].startswith("concept") and len(below) > 3)
    chat, config = Chat((paragraphs(*BY_FOUR), "stop")), SOURCED | {"stale_shift": 1}

    def meanwhile(request: httpx.Request) -> httpx.Response:  # a later run's refresh passes the row by
        rerun(url, *[(community[1], other[0])] * left)
        return chat(request)

    made = generator(url, meanwhile)
    with connect(url, "description") as conn:
        token = summaries.claim(conn, "c", community[0], PROFILE, made.lease, made.cooldown)
    assert token is not None
    assert made.generated("c", community[0], token, (PROFILE, config), "on_demand") == state
    assert row(url, community[0])["state"] == state


@needs_database
def test_the_metrics_count_the_texts_by_level_their_parts_and_their_misses(url: str, growth: str) -> None:
    found = communities_of(url)
    community, _, parts = next(f for f in found if f[2][0].startswith("concept"))
    domain = next(f[0] for f in found if community in f[2])
    gone = "community:999999"
    put = (
        "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile, usage,"
        " sources) VALUES ('c', %s, %s, 'T', %s, '[]', %s, %s, %s)"
    )
    missed = {"requests": 2, "language_misses": 1, "mark_misses": 0, "number_misses": 2}
    read = [[{"ref": n, "title": "T", "share": 0.5, "as": how}] for n, how in ((parts[0], "description"),)]
    read += [[{"ref": n, "title": "T", "share": 0.5, "as": "passport"} for n in (community, parts[1])]]
    planted_rows = [
        (parts[0], "fresh", "x", {"requests": 1}, None),  # version 2's text
        (parts[1], "stale", "x", missed, [{"ref": "document:a", "title": "T", "share": 1}]),
        (parts[2], "failed", None, None, None),  # no text yet
        (community, "fresh", "x", missed, read[0]),
        (domain, "fresh", "x", missed | {"language_misses": 0}, read[1]),
        (gone, "closed", "x", missed, read[1]),
        ("concept:999999", "closed", "x", missed, None),  # kept for the retention period, and no longer of the corpus
    ]
    rerun(url)  # the communities of an earlier run are not counted beside those of the current one
    with connect(url) as admin:
        for node, state, text, usage, of in planted_rows:
            given = (usage and Jsonb(usage), of and Jsonb(of))
            admin.execute(put, (node, state, text, PROFILE, *given))
        capped = "UPDATE description.passports SET entity_profile = entity_profile || '{\"capped\": true}'"
        admin.execute(capped + " WHERE node_ref = ANY(%s)", ([parts[0], community],))
    with TestClient(description.create(role_url(url, "description"))) as client:
        told = [line for line in client.get("/metrics").text.splitlines() if not line.startswith("#")]
    counts = {"capped_concepts": 1, "language_misses": 2, "mark_misses": 0, "number_misses": 6}
    counts |= {"parts_read_as_description": 1, "parts_read_as_passport": 2}
    counts |= {"texts_level_0": 2, "texts_level_1": 1, "texts_level_2": 1}
    assert told == [f'ig_description_{name}{{corpus_id="c"}} {count}' for name, count in counts.items()]
