"""`entity.resolve` under `exact` (03 §7.3, §10; PL-25; plan WP3.5): entities, mention and name links and their feed,
batch by batch, against the projection of the registry onto the current chunks; on generated corpora with planted
forms, and on the reference corpus (its text-free fixture in CI, its texts locally)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from contracts import validate
from entities import pairs_sha256
from entitytest import (
    CONFIGS,
    IN_ORDER,
    STATES,
    STUB,
    bound,
    document,
    feed,
    holding,
    links,
    projection,
    reference_corpus,
    replayed,
    sealed,
    settle,
)
from ig_common.forms import canon, words
from ig_common.worker import Worker
from ig_coordinator import scheduler
from ig_entity import extract, mentions, resolve
from ingestiontest import FIXTURE, JOURNAL
from pgtest import connect, held, needs_database, role_url, rows
from pipelinetest import Crash, reclaim

pytestmark = needs_database

SURFACES = ["Ada Ito", "Bo Lund", "Oslo Fjord", "Cy Dee", "Ito's", "Ito", "Di Fo's", "Di Fo"]
REMOVED = "SELECT chunk_id, entity_id, link_type FROM entity.link_changes WHERE op = 'remove' AND batch_seq = %s"
RETIRED = "SELECT chunk_id FROM ingestion.chunks WHERE retired_batch_seq = %s"
SPANS_IN_ORDER = """
SELECT m.spans FROM ingestion.chunks c JOIN entity.mentions m USING (text_hash) ORDER BY c.batch_seq, c.chunk_id
"""
RESULTS = "SELECT result FROM pipeline.jobs WHERE job_type = 'entity.resolve' ORDER BY (input->>'batch_seq')::int"
TABLES = ["entities", "forms", "link_changes", "links", "applied"]
FAILED = """
INSERT INTO entity.extraction_failures (text_hash, extractor_profile, error)
SELECT text_hash, %s, '{}' FROM ingestion.chunks WHERE text = %s
"""
REGISTERED = "SELECT canonical_key, form_words, projectable FROM entity.entities JOIN entity.forms USING (entity_id)"
EXAMPLES = Path(__file__).parents[1] / "docs/ssd/services/03-entity-ssd.md"  # its table of 03 §3.2


def planted(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
    """A model that finds the planted surfaces as whole words, overlapping ones too ("Ito" in "Ito's")."""
    return [
        [
            {"text": m.group(), "label": labels[0], "score": 0.9, "start": m.start(), "end": m.end()}
            for surface in SURFACES
            for m in re.finditer(rf"(?<!\w){re.escape(surface)}(?!\w)", text)
        ]
        for text in texts
    ]


def resolved(url: str, *steps: list[tuple[str, int, list[str]]]) -> None:
    """Each step's documents (name, version, texts) sealed as one batch, extracted with the planted model, resolved."""
    for step in steps:
        for name, version, texts in step:
            document(url, name, texts, version)
        sealed(url)
        settle(url, holding(planted))


def counts(url: str) -> dict[str, int]:
    return {table: rows(url, f"SELECT count(*) FROM entity.{table}")[0][0] for table in TABLES}


def test_incremental_links_equal_the_projection_of_the_registry_onto_the_current_chunks(url: str) -> None:
    bound(url)
    steps = [
        [("a", 1, ["Ada Ito met Bo Lund.", "Ito walked home."]), ("b", 1, ["The Oslo Fjord is cold.", "di fo waits."])],
        [("c", 1, ["bo lund and ada ito sail the oslo fjord.", "Cy Dee arrives."])],  # names only; Cy Dee's one mention
        [("c", 2, ["bo lund and ada ito sail the oslo fjord.", "Nobody arrives."]), ("d", 1, ["Ito's boat; cy dee."])],
        [("e", 1, ["Cy Dee returns.", "Di Fo's cat met Di Fo."])],  # a retired form's mention returns; two new entities
        # of one form
    ]
    retired: set[resolve.Change] = set()
    for seq, step in enumerate(steps, start=1):
        before = links(url)
        resolved(url, step)
        assert links(url) == replayed(url) == projection(url), seq  # criterion 4 of 03 §10, batch by batch
        gone = {chunk for (chunk,) in rows(url, RETIRED, seq)}
        removed = rows(url, REMOVED, seq)
        assert set(removed) == {link for link in before if link[0] in gone}  # criterion 5: exactly its links
        retired |= set(removed)
        result, ops = rows(url, RESULTS)[seq - 1][0], [op for batch, op, *_ in feed(url) if batch == seq]
        assert (result["links_added"], result["links_removed"]) == (ops.count("add"), ops.count("remove"))
        assert result["through_change_seq"] == len(feed(url))
    assert retired  # the third batch retired two chunks
    keys = dict(rows(url, "SELECT canonical_key, entity_id FROM entity.entities"))
    assert sorted(keys) == ["ada ito", "bo lund", "cy dee", "di fo", "di fo's", "ito", "ito's", "oslo fjord"]
    exact = CONFIGS["exact"]
    assert set(rows(url, REGISTERED)) == {(k, words(k), resolve.projectable(words(k), exact)) for k in keys}
    named = {(text, key) for _, op, text, key, kind in feed(url) if (op, kind) == ("add", "name")}
    assert ("Ito walked home.", "ito's") in named  # a new entity whose form was known reaches the earlier chunk
    assert ("Ito's boat; cy dee.", "cy dee") in named  # the form outlives its only mention, which retired
    assert {key for text, key in named if text == "di fo waits."} == {"di fo", "di fo's"}  # both, retro-projected
    assert rows(url, "SELECT form_words FROM entity.forms WHERE entity_id = %s", keys["ito's"]) == [("ito",)]


def test_the_examples_of_03_3_2_hold_for_the_key_by_label_and_the_word_forms() -> None:
    table = EXAMPLES.read_text(encoding="utf-8").split("| Surface (label) |", 1)[1].split("\n\n", 1)[0]
    examples = [[cell.strip() for cell in line.strip("|").split("|")] for line in table.splitlines()[2:]]
    assert len(examples) == 14
    for surface_label, *columns in examples:
        match = re.fullmatch(r"(.+) \((.+)\)", surface_label)
        assert match, surface_label
        surface, label = match.groups()
        key = resolve.key(surface, label)
        assert [canon(surface), key, words(key), words(surface)] == columns, surface


def test_case_forms_of_one_name_in_two_documents_are_one_entity_with_both_chunks(url: str) -> None:
    bound(url)

    def named(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        return [
            [
                {"text": m.group(), "label": labels[0], "score": 0.9, "start": m.start(), "end": m.end()}
                for m in re.finditer(r"Остап\w+ Вербицьк\w+", text)
            ]
            for text in texts
        ]

    document(url, "a", ["Лист Остапа Вербицького."])
    document(url, "b", ["Розмова з Остапом Вербицьким."])
    sealed(url)
    settle(url, holding(named))
    [(entity, key, shown)] = rows(url, "SELECT entity_id, canonical_key, canonical_form FROM entity.entities")
    assert (key, shown) == ("остап вербицький", "Остапа Вербицького")  # the key's lemmas; the first mention's surface
    assert rows(url, "SELECT form_words FROM entity.forms") == [("остап вербицький",)]
    chunks = [chunk for (chunk,) in rows(url, "SELECT chunk_id FROM ingestion.chunks")]
    assert links(url) == {(chunk, entity, kind) for chunk in chunks for kind in ("mention", "name")} == projection(url)


def test_spans_that_resolve_to_one_entity_give_a_chunk_one_link_with_the_first_best_span(url: str) -> None:
    bound(url, "parity")
    parity = CONFIGS["parity"]
    header = {"config": {"model": parity["models"]["default"]["name"], "labels": parity["labels"], "threshold": 0.5}}
    first, second = "Ada Ito and ADA ITO and ada ito, 1990.", "Ada Ito again."
    spans = {
        first: [["Ada Ito", "person", 0.6], ["ADA ITO", "organization", 0.9], ["ada ito", "person", 0.9]],
        second: [["Ada Ito", "location", 0.95]],
    }
    spans[first] += [["1990", "date", 0.8], ['"', "event", 0.7]]  # a number; a quote mark, whose key is empty
    with connect(url, "entity") as conn:
        mentions.load(conn, header | {"gliner": "0.2.29"}, spans)
    document(url, "a", [first, second])
    sealed(url)
    settle(url)  # every text imported: the `stub` worker completes the extraction
    changes = rows(url, "SELECT op, link_type, label, score FROM entity.link_changes ORDER BY change_seq")
    assert changes == [
        ("add", "mention", "organization", 0.9),  # the first of the chunk's two best spans
        ("add", "mention", "date", 0.8),
        ("add", "mention", "location", 0.95),
        ("add", "name", None, None),
        ("add", "name", None, None),  # a number is registered, but not projected
    ]
    entities = "SELECT canonical_key, canonical_form, label, created_change_seq FROM entity.entities ORDER BY 4"
    assert rows(url, entities) == [("ada ito", "ada ito", "organization", 1), ("1990", "1990", "date", 2)]
    assert rows(url, "SELECT form_words, projectable FROM entity.forms ORDER BY entity_id") == [
        ("ada ito", True),
        ("1990", False),
    ]
    assert rows(url, RESULTS)[0][0]["entities_created"] == 2


def test_a_resolver_that_lags_behind_later_seals_appends_the_same_feed(url: str) -> None:
    steps = [
        [("a", 1, ["the oslo fjord is far."])],
        [("b", 1, ["The Oslo Fjord."])],  # a new form, projected onto the earlier chunk
        [("a", 2, ["elsewhere."])],  # which this batch retires
    ]
    for corpus in ("c", "d"):
        bound(url, corpus=corpus)
    for step in steps:  # `c` resolves each batch before the next seal; `d` seals all three first
        for corpus in ("c", "d"):
            for name, version, texts in step:
                document(url, name, texts, version, corpus)
        sealed(url, "c")
        settle(url, holding(planted), ("c",))
        sealed(url, "d")
    settle(url, holding(planted), ("d",))
    assert feed(url, "c") == feed(url, "d")
    assert [op for _, op, *_ in feed(url, "d")] == ["add", "add", "add", "remove"]


def test_a_resolver_that_stops_mid_batch_leaves_nothing_and_a_rerun_resolves_it_once(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound(url)
    resolved(url, [("a", 1, ["Ada Ito met Bo Lund."])])
    document(url, "b", ["Bo Lund and Cy Dee."])
    sealed(url)
    before = counts(url)

    def stopped(*args: Any) -> None:
        raise Crash  # the process dies after the entities and forms are written

    monkeypatch.setattr(resolve, "_retro", stopped)
    with pytest.raises(Crash):
        settle(url, holding(planted))
    assert counts(url) == before
    monkeypatch.undo()
    with connect(url) as admin:
        [(job,)] = admin.execute("SELECT job_id FROM pipeline.jobs WHERE status = 'running'").fetchall()
        reclaim(admin, str(job))
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    settle(url, holding(planted))
    assert links(url) == replayed(url) == projection(url)
    assert counts(url)["applied"] == 2


def test_a_repeated_job_completes_with_its_first_result_and_writes_nothing(url: str) -> None:
    bound(url)
    resolved(url, [("a", 1, ["Ada Ito met Bo Lund."])], [("a", 2, ["Cy Dee."])])  # the second retires the first chunk
    first = rows(url, RESULTS)
    before = counts(url)
    with connect(url) as admin:
        admin.execute(
            "UPDATE pipeline.jobs SET status = 'queued', available_at = now() WHERE job_type = %s", (resolve.JOB,)
        )
    assert settle(url) == 2
    assert counts(url) == before
    assert rows(url, RESULTS) == first  # its creations, adds and removes, read again from its batch's rows
    assert [r["through_change_seq"] for (r,) in first] == [6, 14]  # mentions with "Ito" in "Ada Ito"; 2 adds, 6 removes
    assert [(r["entities_created"], r["links_removed"]) for (r,) in first] == [(3, 0), (1, 6)]


def test_a_batch_whose_predecessor_is_not_resolved_fails_as_a_retryable_conflict(url: str) -> None:
    bound(url)
    for name in ("a", "b"):
        document(url, name, [f"{name.upper()}x Here."])
        sealed(url)
    with Worker(role_url(url, "entity"), "entity", {extract.JOB: extract.handler(STUB, 16)}) as extractor:
        while extractor.run_once():
            pass
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")
    with connect(url) as admin:  # the queue counts batch 1 as done, though its resolver never ran (09 §3.1 rule 3)
        done = "UPDATE pipeline.jobs SET status = 'succeeded', finished_at = now(), lease_expires_at = NULL"
        admin.execute(done + " WHERE job_type = %s AND input->>'batch_seq' = '1'", (resolve.JOB,))
    with Worker(role_url(url, "entity"), "entity", {resolve.JOB: resolve.resolve}, validate=validate) as resolver:
        assert resolver.run_once()
    assert rows(url, STATES, resolve.JOB) == [("1", "succeeded", None, None), ("2", "queued", "conflict", "true")]
    assert rows(url, "SELECT count(*) FROM entity.link_changes") == [(0,)]


@pytest.mark.parametrize("change", [{"type": "normalised"}, {"retro_projection": "lexical"}])
def test_a_profile_that_keys_or_projects_otherwise_is_refused(url: str, change: dict[str, Any]) -> None:
    bound(url, resolution=CONFIGS["exact"] | change)
    document(url, "a", ["Ada Ito."])
    sealed(url)
    settle(url)
    assert rows(url, STATES, resolve.JOB) == [("1", "dead", "profile_mismatch", "false")]
    assert counts(url) == dict.fromkeys(TABLES, 0)


def extracted(url: str, texts: list[str]) -> None:
    """A document of `texts` sealed as batch 1 of corpus `c`, its extraction run, its resolution queued."""
    document(url, "a", texts)
    sealed(url)
    with Worker(role_url(url, "entity"), "entity", {extract.JOB: extract.handler(STUB, 16)}) as extractor:
        assert extractor.run_once()
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")


@pytest.mark.parametrize("failed", [False, True])
def test_a_text_without_mentions_is_refused_unless_its_extraction_failed(url: str, failed: bool) -> None:
    extractor = bound(url)
    extracted(url, ["Ada Ito.", "Bo Lund."])
    with connect(url) as admin:
        admin.execute("DELETE FROM entity.mentions WHERE spans->0->>'surface' = 'Bo Lund'")
        if failed:  # its extraction failed, for good (PL-28): it resolves without spans
            admin.execute(FAILED, (extractor, "Bo Lund."))
    settle(url, holding(lambda texts, labels, threshold: pytest.fail("no extraction is left")))
    if failed:
        assert rows(url, STATES, resolve.JOB) == [("1", "succeeded", None, None)]
        assert len(links(url)) == 2 and links(url) == projection(url)  # Ada Ito's mention and name
    else:
        assert rows(url, STATES, resolve.JOB) == [("1", "dead", "profile_mismatch", "false")]


def test_a_text_that_failed_extraction_resolves_without_spans_in_every_batch_and_corpus(url: str) -> None:
    broken = [True]

    def model(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        if broken[0] and "Bo Lund." in texts:
            raise RuntimeError("the model cannot read it")
        return planted(texts, labels, threshold)

    for corpus in ("c", "d"):
        bound(url, corpus=corpus)
    steps = [[("a", 1, ["Ada Ito.", "Bo Lund."])], [("b", 1, ["Bo Lund.", "Cy Dee."])]]
    for step in steps:  # `c` extracts first and fails on "Bo Lund."; `d` reads both batches after the model is mended
        for corpus in ("c", "d"):
            for name, version, texts in step:
                document(url, name, texts, version, corpus)
        sealed(url, "c")
        settle(url, holding(model), ("c",))
        broken[0] = False
        sealed(url, "d")
    settle(url, holding(model), ("d",))
    assert feed(url, "c") == feed(url, "d")  # the failure is final for every batch and corpus (PL-28)
    assert "bo lund" not in {key for *_, key, _ in feed(url, "c")}
    for corpus in ("c", "d"):
        assert links(url, corpus) == projection(url, corpus)


def test_retro_projection_reaches_the_earliest_retro_max_chunks_of_a_form(url: str) -> None:
    bound(url, resolution=CONFIGS["exact"] | {"retro_max": 1})
    resolved(url, [("a", 1, ["the oslo fjord is far.", "the oslo fjord is near."])], [("b", 1, ["The Oslo Fjord."])])
    named = [text for _, _, text, _, kind in feed(url) if kind == "name"]
    assert named == ["The Oslo Fjord.", "the oslo fjord is near."]  # the earlier batch's lower chunk id, not "far"


def test_a_batch_is_resolved_under_the_corpus_s_lock(url: str) -> None:
    bound(url)
    extracted(url, ["Ada Ito."])
    lock = "SELECT pg_advisory_xact_lock(hashtext('entity.links'), hashtext('c'))"  # every writer of the corpus's feed
    with Worker(role_url(url, "entity"), "entity", {resolve.JOB: resolve.resolve}) as resolver:
        assert held(url, [lock], resolver.run_once) == [True]
    assert links(url) == replayed(url) == projection(url)


def test_the_projectable_forms_are_long_enough_short_enough_and_not_numbers() -> None:
    exact = CONFIGS["exact"]
    assert [resolve.projectable(f, exact) for f in ("ada", "ab", "one two three four five six", "1990", "a 1")] == [
        True,
        False,
        True,
        False,
        True,
    ]
    assert not resolve.projectable("one two three four five six seven", exact)
    assert resolve.projectable("1990", exact | {"numeric_forms": True})


def test_the_reference_corpus_resolves_to_the_fixture_s_entities_and_mention_links(url: str) -> None:
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    reference_corpus(url)
    settle(url)
    assert [r["batch_seq"] for (r,) in rows(url, RESULTS)] == list(range(1, 9))
    assert rows(url, "SELECT count(*) FROM entity.entities")[0][0] == recorded["forms"] == 2396  # criterion 1
    keys = dict(rows(url, "SELECT entity_id, canonical_key FROM entity.entities"))
    held: dict[int, set[str]] = {}
    for chunk, entity, kind in links(url):
        if kind == "mention":
            held.setdefault(chunk, set()).add(keys[entity])
    ordered = [chunk for (chunk,) in rows(url, IN_ORDER)]
    assert [held.get(chunk, set()) for chunk in ordered] == [
        {mentions.placeholder(ordinal) for ordinal, _, _ in chunk} for chunk in recorded["chunks"]
    ]
    assert links(url) == replayed(url) == projection(url)


@pytest.mark.skipif(not JOURNAL, reason="IG_REFERENCE_JOURNAL is not set: the texts are local only")
def test_the_reference_corpus_s_name_layer_equals_the_prototype_s(url: str) -> None:
    recorded = json.loads((FIXTURE / "entities.json").read_text(encoding="utf-8"))["names"]
    reference_corpus(url, texts=True)
    settle(url)
    assert links(url) == replayed(url) == projection(url)  # criterion 4 on the reference corpus
    assert rows(url, "SELECT count(*) FROM entity.entities")[0][0] == 2396
    ordered = [chunk for (chunk,) in rows(url, IN_ORDER)]
    row = {chunk: n for n, chunk in enumerate(ordered)}
    form_of = dict(rows(url, "SELECT entity_id, form_words FROM entity.forms"))
    ordinal: dict[str, int] = {}  # canonical forms numbered by first appearance, as the fixture numbers them
    for (spans,) in rows(url, SPANS_IN_ORDER):
        for span in spans:
            ordinal.setdefault(canon(span["surface"]), len(ordinal))
    name_id: dict[str, int] = {}
    for form, number in ordinal.items():
        name_id.setdefault(words(form), number)
    chunks_of: dict[str, set[int]] = {}
    for chunk, entity, kind in links(url):
        if kind == "name":
            chunks_of.setdefault(form_of[entity], set()).add(row[chunk])
    degree = {form: len(chunks) for form, chunks in chunks_of.items()}
    bridging = {form for form, d in degree.items() if 2 <= d <= 100}
    pairs = [(r, name_id[form]) for form in bridging for r in chunks_of[form]]
    layer = {
        "anchors": len(degree),
        "singleton_anchors": sum(d < 2 for d in degree.values()),
        "hub_anchors": sum(d > 100 for d in degree.values()),
        "bridging_anchors": len(bridging),
        "attachments": len(pairs),
        "names_bridging": sum(form_of[e] in bridging for e in form_of),
        "incidence_sha256": pairs_sha256(pairs),
    }
    assert layer == recorded  # the 815 of criterion 3 of 04 §10 among them
