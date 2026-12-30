"""Search (07 §7.3, §8; plan WP4.6): the `hybrid`, `bridge` and `lexical` modes. On a generated corpus written into the
contracts' tables: every mode against the prototype's ranking on the service's candidates, over the corpus and inside a
scope (plan A3.5), the bridge's reach, the guards, the fallback to `lexical`, the response. On the reference corpus
built through the service path: the bridge step's chunks for the 200 recorded seed sets, and the ranking of their
stand-in queries (criterion 1 of 07 §10)."""

import json
import random
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
import yaml
from entitytest import IN_ORDER, reference_corpus, settle
from fastapi.testclient import TestClient
from graphtest import ABSOLUTE
from ig_common import gateway
from ig_common.forms import word_grams
from ig_navigation import api, preview, search
from ig_navigation.scope import Scope, compiled
from ingestiontest import DIMENSIONS, EMBEDDING, FIXTURE, JOURNAL, READER, ROUTED, Gateway, add
from jsonschema import Draft202012Validator
from navigationtest import planned
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import PROFILE, bind
from psycopg.rows import dict_row
from scopetest import grown, holding

C = "/v1/corpora/c"
WORDS = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"]
SENTENCE = {"sentences": 1, "step": 1, "least": 40, "most": 400}
FORMS = ["kappa", "lambda mu", "nu", "xi omicron", "pi"]  # name forms; `nu` is two entities' form, `pi` a hub's
RESOLUTION = {"type": "exact", "max_form_words": 6, "min_form_chars": 3, "numeric_forms": False}
_contract = yaml.safe_load((Path(__file__).parents[1] / "docs/ssd/contracts/navigation.openapi.yaml").read_text())
RESPONSE = Draft202012Validator({"$ref": "#/components/schemas/SearchResponse", "components": _contract["components"]})


def generated(url: str, size: int = 40, seed: int = 0) -> SimpleNamespace:
    """Corpus `c`: `size` current chunks of words and name forms, each with a random unit vector under a bound
    uncentred embedding profile, and a bound resolution profile. An entity per form and a second one for `nu`; their
    name links where a text holds the form, bridging at two chunks or more but `pi`'s, a hub's; mention links, which
    bridge nothing. Beside them a retired chunk and a chunk of corpus `d`, each holding every form and linked to it."""
    pick = random.Random(seed)
    texts = []
    for _ in range(size):
        words = pick.choices(WORDS, k=pick.randint(2, 8))
        for form in pick.sample(FORMS, pick.randint(0, 2)):
            words.insert(pick.randint(0, len(words)), form.title())
        texts.append(" ".join(words))
    profiles = bind(url, embedding=ROUTED, resolution=RESOLUTION)
    with connect(url, "ingestion") as conn:
        chunks = add(conn, "a", [0] * size, texts=texts)
        [retired] = add(conn, "r", [0], texts=[" ".join(FORMS)])
        [elsewhere] = add(conn, "o", [0], corpus="d", texts=[" ".join(FORMS)])
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (retired,))
    drawn = np.random.default_rng(seed).normal(size=(size + 2, DIMENSIONS))
    drawn /= np.linalg.norm(drawn, axis=1, keepdims=True)
    every = [*chunks, retired, elsewhere]
    with connect(url) as admin:
        admin.cursor().executemany(
            "UPDATE ingestion.chunk_vectors SET embedding_profile = %s, vector = %s WHERE chunk_id = %s",
            [(profiles["embedding"], str(v.tolist()), chunk) for v, chunk in zip(drawn, every, strict=True)],
        )
        stored = dict(admin.execute("SELECT chunk_id, vector::text FROM ingestion.chunk_vectors").fetchall())
        admin.execute(  # and of another profile, each chunk the vector of another, which no search reads
            "INSERT INTO ingestion.chunk_vectors (corpus_id, chunk_id, embedding_profile, vector)"
            " SELECT v.corpus_id, v.chunk_id, 'embedding:other', w.vector FROM ingestion.chunk_vectors v"
            " JOIN ingestion.chunk_vectors w ON w.chunk_id = %s - v.chunk_id",
            (chunks[0] + chunks[-1],),
        )
        x = np.array([json.loads(stored[chunk]) for chunk in chunks])  # as stored, in single precision

        def entity(corpus: str, key: str, form: str) -> int:
            [(number,)] = admin.execute(
                "INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, status,"
                " resolution_profile, created_change_seq) VALUES (%s, %s, %s, 'kind', 'active', 'resolution:x', 1)"
                " RETURNING entity_id",
                (corpus, key, form.title()),
            ).fetchall()
            admin.execute(
                "INSERT INTO entity.forms (corpus_id, form_words, entity_id, origin, projectable, resolution_profile)"
                " VALUES (%s, %s, %s, 'canonical', true, 'resolution:x')",
                (corpus, form, number),
            )
            return int(number)

        entities = [(entity("c", form, form), form) for form in FORMS] + [(entity("c", "nu again", "nu"), "nu")]
        held = np.array([[form in word_grams(text) for _, form in entities] for text in texts])
        degree = held.sum(axis=0)
        status = [
            "hub" if form == "pi" else "bridging" if d >= 2 else "singleton"
            for (_, form), d in zip(entities, degree, strict=True)
        ]
        others = [(entity("d", form, form), form) for form in FORMS]
        admin.cursor().executemany(  # `entity_nodes_v1` shows a corpus's nodes once it has a structural state
            "INSERT INTO graph.structural_state (corpus_id, structural_profile, max_degree, link_degree, bridge_degree,"
            " current_chunks) VALUES (%s, 'structural:x', 50, 10, 100, %s)",
            [("c", size), ("d", 1)],
        )
        admin.cursor().executemany(
            "INSERT INTO graph.entity_nodes (entity_id, corpus_id, mention_degree, name_degree, any_degree,"
            " anchor_status, name_status, status) VALUES (%s, %s, 2, %s, %s, 'bridging', %s, 'active')",
            [(e, "c", int(d), int(d) + 2, s) for (e, _), d, s in zip(entities, degree, status, strict=True)]
            + [(e, "d", 1, 3, "bridging") for e, _ in others],
        )
        links = [("c", chunks[row], entities[j][0], "name") for row, j in np.argwhere(held)]
        links += [("c", retired, e, "name") for e, _ in entities]
        links += [("d", elsewhere, e, "name") for e, _ in others]
        links += [("c", pick.choice(chunks), e, "mention") for e, _ in entities for _ in range(2)]
        admin.cursor().executemany(
            "INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, label, score)"
            " VALUES (%s, %s, %s, %s, 'kind', NULL) ON CONFLICT DO NOTHING",
            links,
        )
    bridging = held & np.array([s == "bridging" for s in status])
    return SimpleNamespace(chunks=chunks, texts=texts, x=x, entities=entities, held=held, bridging=bridging,
                           retired=retired, profile=profiles["embedding"], status=status)  # fmt: skip


def windowed(url: str, g: SimpleNamespace, seed: int = 3) -> None:
    """Up to three windows of a random unit vector for each of the corpus's chunks but the last, which has none yet, and
    beside them such as no search may read: of the retired chunk and of a profile that is not bound."""
    profile, pick = bind(url, windows=SENTENCE)["windows"], np.random.default_rng(seed)
    held = [(chunk, n) for chunk in [*g.chunks[:-1], g.retired] for n in range(int(pick.integers(1, 4)))]
    drawn = pick.normal(size=(len(held), DIMENSIONS))
    of = [(profile, chunk, n, n, n + 1, str(v.tolist())) for (chunk, n), v in zip(held, drawn, strict=True)]
    of += [("windows:other@000000000000", chunk, 0, 0, 1, "[0,0,0,1]") for chunk in g.chunks]
    with connect(url) as admin:
        admin.cursor().executemany(
            "INSERT INTO ingestion.chunk_windows (corpus_id, windows_profile, chunk_id, ordinal, char_start, char_end,"
            " vector) VALUES ('c', %s, %s, %s, %s, %s, public.l2_normalize(%s::public.halfvec))",
            of,
        )
    stored = rows(
        url, "SELECT chunk_id, vector::real[] FROM ingestion.chunk_windows WHERE windows_profile = %s", profile
    )
    g.windows = [np.array([v for chunk, v in stored if chunk == one]).reshape(-1, DIMENSIONS) for one in g.chunks]


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def nearest(g: SimpleNamespace, q: np.ndarray) -> np.ndarray:
    """Each chunk's best window to a question, both in half precision; the least number for a chunk without one."""
    near = q.astype(np.float16).astype(float)
    return np.array([(of @ near).max() if len(of) else -np.inf for of in g.windows])


def expected(
    g: SimpleNamespace,
    text: str,
    q: np.ndarray,
    lex: dict[int, float],
    mode: str,
    n: int,
    inside: np.ndarray | None = None,
    anywhere: bool = False,
) -> list[Any]:
    """The prototype's ranking on the service's candidates, the lexical spike's model with zeros outside the list:
    `bm25_fusion` and the bridge query (`residual_ranking` of `EntityGraph.bridges`); `(chunk, score, role, via)` of
    every chunk ranked, ties by chunk id. Of a scope, the rows `inside`: the same over them alone, with their corpus's
    lexical scores, and its bridges among them or `anywhere`. Where the corpus has windows a third list brings
    candidates in, by the best window of each, and a chunk's base is the greater of the two cosines (N1)."""
    chunk = np.array(g.chunks)
    kept = np.ones(len(chunk), dtype=bool) if inside is None else inside

    def order(scores: np.ndarray) -> list[int]:
        return sorted(np.flatnonzero(np.isfinite(scores)), key=lambda i: (-scores[i], chunk[i]))

    lexical = np.array([lex.get(c, 0.0) for c in g.chunks]) * kept
    listed = order(np.where(lexical > 0, lexical, -np.inf))[:n]
    if mode == "lexical":
        return [(chunk[i], lexical[i], "base", None) for i in listed]
    dense = g.x @ q
    candidates = np.zeros(len(chunk), dtype=bool)
    candidates[listed + order(np.where(kept, dense, -np.inf))[:n]] = True
    near = nearest(g, q) if hasattr(g, "windows") else None
    if near is not None:
        candidates[order(np.where(kept, near, -np.inf))[:n]] = True
        dense = np.maximum(dense, near)
    inside = np.zeros(len(chunk))
    inside[listed] = lexical[listed] / lexical.max() if listed else 0.0
    weight = np.full(len(chunk), 0.3 if mode == "hybrid" else 0.1)
    if near is not None:
        weight[np.isfinite(near)] = 0  # a chunk that has no window yet is scored as before
    base = np.where(candidates, dense + weight * inside, -np.inf)
    if mode == "hybrid":
        return [(chunk[i], base[i], "base", None) for i in order(base)]
    seeds = order(base)[:2]
    asked = np.array([form in word_grams(text) for _, form in g.entities])
    names = g.bridging[seeds].any(axis=0) & ~asked
    bridged = g.bridging[:, names].any(axis=1) & (kept | anywhere)
    bridged[seeds] = True
    base = np.where(candidates, base, np.where(bridged, dense, -np.inf))
    residual = q - (g.x[seeds] @ q)[:, None] * g.x[seeds]
    norm = np.linalg.norm(residual, axis=1, keepdims=True)
    bonus = (np.divide(residual, norm, out=np.zeros_like(residual), where=norm > 0) @ g.x.T).max(axis=0)
    seed = np.isin(np.arange(len(chunk)), seeds)
    score = base + np.where(seed, 0.2 + 1, 0.2 * bonus * bridged)
    role = np.where(seed, "seed", np.where(bridged, "bridge", "base"))
    via = [[e for j, (e, _) in enumerate(g.entities) if names[j] and g.bridging[i, j]] for i in range(len(chunk))]
    return [(chunk[i], score[i], role[i], via[i] if role[i] == "bridge" else None) for i in order(score)]


def navigation(fake: Gateway, timeout: float = 5.0) -> httpx.Client:
    fake.caller, fake.input_type = "navigation", "query"
    return gateway.client("http://gateway", "token", "navigation", httpx.MockTransport(fake), timeout)


def client(url: str, fake: Gateway | None = None, candidates: int = 200) -> TestClient:
    embedder = navigation(fake) if fake else None
    return TestClient(api.create(role_url(url, "navigation_reader"), 50, 50, 5.0, embedder, candidates))


def asked(c: TestClient, query: str, mode: str, k: int = 100, **body: Any) -> dict[str, Any]:
    answer = c.post(f"{C}/search", json={"query": query, "mode": mode, "k": k, **body}, headers=READER)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()
    RESPONSE.validate(found)
    return found


def once(c: TestClient, query: str, mode: str, **body: Any) -> dict[str, Any]:
    with c:  # its pool opens with the application
        return asked(c, query, mode, **body)


def lexical_scores(url: str, text: str) -> dict[int, float]:
    return dict(rows(url, "SELECT * FROM ingestion_api.lexical_search_v1('c', %s, 10000)", (text,)))


# Pure.


def test_a_residual_query_of_zero_length_stays_zero_and_ties_break_by_chunk() -> None:
    seeds = np.array([[1.0, 0.0], [0.6, 0.8]])
    assert search.probes(np.array([1.0, 0.0]), seeds).ravel() == pytest.approx([0.0, 0.0, 0.8, -0.6])
    hits = {c: search.Hit(c, s) for c, s in [(3, 0.5), (1, 0.5), (2, 0.9)]}
    assert [hit.chunk_id for hit in search.best(hits, 3)] == [2, 1, 3]


# The generated corpus.


def test_a_bridge_from_outside_the_candidates_is_told_by_its_name_and_not_by_its_window() -> None:
    near = {"near": 0.9, "char_start": 3, "char_end": 8}
    hits = {1: search.Hit(1, 0.5, dense=0.4, bonus=0.1), 2: search.Hit(2, 0.5, dense=0.4, bonus=0.1, via=[7])}
    found = search.raised(hits, {1: near, 2: near, 3: near})
    assert [(one.score, one.window, one.told) for one in found.values()] == [(1.0, 0.9, (3, 8)), (1.0, 0.9, None)]


@needs_database
@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("n", [3, 200])
def test_every_mode_ranks_as_the_prototype_on_the_service_s_candidates(url: str, n: int, windows: bool) -> None:
    """Questions with and without names and lexical matches, and one whose vector is a bridging chunk's, exactly, so
    that its residual query is zero; at a candidate list shorter than the corpus and at one that holds it; of a corpus
    without windows and with them."""
    g = generated(url)
    if windows:
        windowed(url, g)
    exact = next(row for row in range(len(g.chunks)) if g.bridging[row].any())
    g.x[exact] = [0.0, 1.0, 0.0, 0.0]  # exact in single precision too
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.chunk_vectors SET vector = '[0,1,0,0]' WHERE chunk_id = %s", (g.chunks[exact],))
    draw = np.random.default_rng(1)
    questions = [(text, unit(draw.normal(size=DIMENSIONS))) for text in ["alpha kappa", "Lambda Mu beta nu", "omega"]]
    questions += [("theta xi omicron", unit(draw.normal(size=DIMENSIONS))), ("omega", g.x[exact].copy())]
    fake = Gateway()
    with client(url, fake, n) as c:
        for text, q in questions:
            fake.vector = lambda _, q=q: q.tolist()
            for mode in ("hybrid", "bridge", "lexical"):
                fake.requests.clear()
                found = asked(c, text, mode, explain=True)
                assert found["mode_used"] == mode and found["basis"] == {"epoch": None, "run_id": None}
                assert fake.requests == ([] if mode == "lexical" else [[text]])  # the question, as asked
                want = expected(g, text, q, lexical_scores(url, text), mode, n)
                assert [r["chunk_id"] for r in found["results"]] == [w[0] for w in want], (text, mode)
                assert [r["score"] for r in found["results"]] == pytest.approx([w[1] for w in want], abs=1e-6)
                assert [r["role"] for r in found["results"]] == [w[2] for w in want], (text, mode)
                near = dict(zip(g.chunks, nearest(g, q), strict=True)) if windows and mode != "lexical" else {}
                for r in found["results"]:
                    held = near.get(r["chunk_id"], -np.inf)
                    assert r["scores"].get("window", -np.inf) == pytest.approx(held, abs=1e-6)
                assert [r.get("via") for r in found["results"]] == [
                    None if w[3] is None else [f"entity:{e}" for e in w[3]] for w in want
                ]
    if windows:
        return
    seeded = once(client(url, fake, n), "omega", "bridge")["results"]
    assert seeded[0]["chunk_id"] == g.chunks[exact] and seeded[0]["role"] == "seed"  # the chunk the query equals
    assert "bridge" in {r["role"] for r in seeded}  # bridged, each by the other seed's residual query or by zero


@needs_database
def test_the_bridge_reaches_current_chunks_through_bridging_names_the_question_does_not_hold(url: str) -> None:
    g = generated(url)
    nu, nu_again = (e for e, form in g.entities if form == "nu")
    by_form = {form: [g.chunks[i] for i in np.flatnonzero(g.bridging[:, j])] for j, (_, form) in enumerate(g.entities)}
    holder = by_form["nu"][0]
    q = g.x[g.chunks.index(holder)].tolist()
    named = {"corpus": "c", "profile": g.profile, "query": str(q), "seeds": [holder], "probes": [str(q)]}
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # as the API reads
        found = {row["chunk_id"]: row for row in conn.execute(search.BRIDGE, named | {"grams": []})}
        held = {form for form, chunks in by_form.items() if holder in chunks}
        assert set(found) == {holder}.union(*(by_form[form] for form in held))  # not the retired chunk
        assert all(set(row["via"]) <= {e for e, form in g.entities if form in held} for row in found.values())
        assert found[holder]["via"] == sorted(e for e, form in g.entities if form in held)
        assert {nu, nu_again} <= set(found[holder]["via"])  # a form's every entity
        assert found[holder]["cosine"] == pytest.approx(1.0) and found[holder]["bonus"] == pytest.approx(1.0)
        without = {row["chunk_id"] for row in conn.execute(search.BRIDGE, named | {"grams": ["nu", "omega"]})}
        assert without == {holder}.union(*(by_form[form] for form in held - {"nu"}))  # an asked name bridges nothing
        with connect(url) as admin:  # `nu` as the form of a Cyrillic name, as the resolver registers it
            admin.execute("UPDATE entity.forms SET form_words = 'остап вербицький' WHERE form_words = 'nu'")
        asked = sorted(word_grams("Що відомо про розмову з Остапом Вербицьким?"))  # in another case
        assert {row["chunk_id"] for row in conn.execute(search.BRIDGE, named | {"grams": asked})} == without
        pi = [form for _, form in g.entities].index("pi")
        hub = g.chunks[int(np.flatnonzero(g.held[:, pi])[0])]
        reached = conn.execute(search.BRIDGE, named | {"grams": [], "seeds": [hub]}).fetchall()
        assert all(g.entities[pi][0] not in row["via"] for row in reached)  # a hub's name bridges nothing
        bare = g.chunks[next(row for row in range(len(g.chunks)) if not g.held[row].any())]
        bridging = next(e for (e, _), s in zip(g.entities, g.status, strict=True) if s == "bridging")
        with connect(url) as admin:
            admin.execute(
                "INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, label, score)"
                " VALUES ('c', %s, %s, 'mention', 'kind', NULL) ON CONFLICT DO NOTHING",
                (bare, bridging),
            )
        assert conn.execute(search.BRIDGE, named | {"grams": [], "seeds": [bare]}).fetchall() == []  # nor a mention
        conn.execute("SET enable_seqscan = off")  # every statement reads through its indexes
        named |= {"grams": ["nu"], "chunks": [holder], "entities": [bridging], "windows": "w", "n": 5}
        names = ("PROFILES", "VECTORS", "WINDOWED", "WINDOWS", "BRIDGE", "PASSAGES")
        statements = {name: getattr(search, name) for name in names}
        for name, statement in (statements | {"NAMES": preview.NAMES}).items():
            plan = "\n".join(row["QUERY PLAN"] for row in conn.execute("EXPLAIN " + statement, named))
            assert "Seq Scan" not in plan and "Function Scan on window" not in plan, (name, plan)
            lines = plan.splitlines()
            for at, line in enumerate(lines):
                assert "Index Scan using" not in line or "Index Cond" in lines[at + 1], (name, plan)


@needs_database
def test_a_resolution_profile_rebound_while_the_question_is_embedded_decides_its_names(url: str) -> None:
    """A `reresolve` rebinds the resolution profile after the corpus's seals; one that commits while the gateway
    embeds the question decides which of the question's names count as asked, as the forms read with it."""
    g = generated(url)
    lam = [form for _, form in g.entities].index("lambda mu")
    fake = Gateway()
    fake.vector = lambda _: g.x[int(np.flatnonzero(g.bridging[:, lam])[0])].tolist()  # a holder of the name: a seed

    def rebound() -> None:
        with connect(url) as admin:
            admin.execute("UPDATE pipeline.profiles SET config = config || '{\"max_form_words\": 1}'"
                          " WHERE kind = 'resolution'")  # fmt: skip

    with client(url, fake) as c:
        before = asked(c, "Lambda Mu", "bridge")  # two words: the name is asked, and bridges nothing
        fake.during = rebound
        during = asked(c, "Lambda Mu", "bridge")
        assert during == asked(c, "Lambda Mu", "bridge") != before  # one word at most: the name bridges
    assert any(f"entity:{g.entities[lam][0]}" in r.get("via", []) for r in during["results"])


@needs_database
def test_a_corpus_of_one_chunk_has_one_seed(url: str) -> None:
    profiles = bind(url, embedding=ROUTED)
    with connect(url, "ingestion") as conn:
        [chunk] = add(conn, "a", [0], texts=["alpha beta"])
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.chunk_vectors SET embedding_profile = %s", (profiles["embedding"],))
    fake = Gateway()
    fake.vector = lambda _: [0.6, 0.8, 0.0, 0.0]
    with client(url, fake) as c:
        [only] = asked(c, "beta", "bridge", explain=True)["results"]
        assert (only["chunk_id"], only["role"]) == (chunk, "seed")
        assert only["score"] == pytest.approx(0.6 + 0.1 + 0.2 + 1)  # its cosine, its whole lexical share, the pin
        lexical = lexical_scores(url, "beta")[chunk]
        assert only["scores"] == {"dense": pytest.approx(0.6), "lexical": lexical, "bonus": pytest.approx(1.2)}


@needs_database
def test_search_falls_back_to_lexical_when_the_query_cannot_be_embedded_as_the_vectors_were(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = generated(url)
    fake = Gateway()
    fake.vector = lambda _: g.x[0].tolist()
    lexical = [r["chunk_id"] for r in once(client(url, fake), "alpha kappa", "lexical")["results"]]
    assert fake.heard == []  # lexical asks the gateway nothing
    assert lexical == [c for c, _ in sorted(lexical_scores(url, "alpha kappa").items(), key=lambda s: (-s[1], s[0]))]

    def fallback(fake: Gateway | None, mode: str = "bridge") -> list[int]:
        found = once(client(url, fake), "alpha kappa", mode)
        assert found["mode_used"] == "lexical" and {r["role"] for r in found["results"]} == {"base"}
        return [r["chunk_id"] for r in found["results"]]

    in_use: list[int] = []
    monkeypatch.setattr(api, "POOL_SIZE", 1)  # one connection, which a pool that grows does not count twice
    with client(url, fake) as c:  # the gateway is asked with no database connection held
        stats = c.app.state.pool.get_stats  # type: ignore[attr-defined]
        fake.during = lambda: in_use.append(stats()["pool_size"] - stats()["pool_available"])
        assert asked(c, "alpha kappa", "bridge")["mode_used"] == "bridge"
    assert in_use == [0]
    monkeypatch.undo()
    down = Gateway()
    down.down = 2
    assert fallback(down) == lexical
    down.down = 2
    assert fallback(down, "hybrid") == lexical
    assert fallback(None, "hybrid") == lexical  # no gateway client
    answer = {"object": "list", "data": [{"index": 0, "embedding": [float("nan"), 0.0, 0.0, 0.0]}]}
    for body in ("<html>", json.dumps({"object": "list"}), json.dumps(answer)):  # not the gateway's contract
        malformed = Gateway()
        malformed.failures = [httpx.Response(200, text=body)]
        assert fallback(malformed) == lexical
    slow = Gateway()
    slow.failures = [httpx.ReadTimeout("past the deadline")]
    slow.vector = fake.vector
    assert fallback(slow) == lexical
    other = Gateway()
    other.route |= {"model": "provider/model-b"}  # the route does not report the profile
    assert fallback(other) == lexical and other.requests == []  # the route is checked first
    for vector in ([1.0, 0.0], [0.0] * 4):  # of another dimension; of no direction
        odd = Gateway()
        odd.vector = lambda _, vector=vector: vector  # type: ignore[misc]
        assert fallback(odd) == lexical
    with connect(url) as admin:
        admin.execute(
            'UPDATE pipeline.profiles SET config = config || \'{"centring": "running_mean"}\''
            " WHERE kind = 'embedding'"
        )
    centred = Gateway()
    assert fallback(centred) == lexical and centred.heard == []  # refused before the gateway is asked
    with connect(url) as admin:
        admin.execute("DELETE FROM pipeline.corpus_profiles WHERE kind = 'embedding'")
    assert fallback(Gateway()) == lexical


@needs_database
def test_a_search_names_its_basis_and_its_parts_on_request(url: str) -> None:
    g = generated(url)
    fake = Gateway()
    fake.vector = lambda _: g.x[3].tolist()
    with connect(url) as admin:
        [(run,)] = admin.execute(
            "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state)"
            " VALUES ('c', %s, %s, 'active') RETURNING growth_run",
            (PROFILE, g.profile),
        ).fetchall()
        admin.execute(
            "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
            " documents) VALUES ('c', 1, 'sealed', now(), 0, 0, 0)"
        )
        admin.execute(
            "INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)"
            " VALUES ('c', 1, 'batch', 1, %s, '{}', '{}')",
            (run,),
        )
    with client(url, fake) as c:
        plain = asked(c, "gamma kappa", "bridge", k=5)
        assert plain["basis"] == {"epoch": 1, "run_id": None} and len(plain["results"]) == 5
        assert [r["rank"] for r in plain["results"]] == [1, 2, 3, 4, 5]
        assert all("scores" not in r for r in plain["results"])
        explained = asked(c, "gamma kappa", "bridge", explain=True)["results"]
        lexical = lexical_scores(url, "gamma kappa")
        for r in explained:
            parts = r["scores"]
            share = (parts["lexical"] or 0.0) / max(lexical.values())
            assert r["score"] == pytest.approx(parts["dense"] + 0.1 * share + (parts["bonus"] or 0.0))
            assert parts["lexical"] == lexical.get(r["chunk_id"]) or r["role"] == "bridge"
        for refused in [
            {"k": 0},
            {"k": 101},
            {"query": ""},
            {"query": "a" * 2001},
            {"query": "a\0"},
            {"mode": "dense"},
        ]:
            body = {"query": "alpha", "mode": "hybrid"} | refused
            answer = c.post(f"{C}/search", json=body, headers=READER)
            assert answer.status_code == 400 and answer.json()["error"]["code"] == "invalid_request", refused
        assert c.post(f"{C}/search", json={"query": "alpha", "mode": "hybrid"}).status_code == 401
        assert (
            c.post("/v1/corpora/none/search", json={"query": "a", "mode": "hybrid"}, headers=READER).status_code == 404
        )


@needs_database
def test_a_bridge_shows_the_name_it_came_by_and_shows_it_for_itself_alone(url: str) -> None:
    g = generated(url)
    fake = Gateway()
    fake.vector = lambda _: g.x[3].tolist()
    names = {f"entity:{number}": form for number, form in g.entities}
    with client(url, fake) as c:
        bridged = [r for r in asked(c, "omega", "bridge")["results"] if r["role"] == "bridge"]
        behind = "Nothing of use is said in this sentence. " * 6
        with connect(url) as admin:
            admin.execute("UPDATE ingestion.chunks SET text = %s || text", (behind,))
        after = {r["chunk_id"]: r for r in asked(c, "omega", "bridge")["results"]}
        texts = {chunk: behind + text for chunk, text in zip(g.chunks, g.texts, strict=True)}
        for one in (after[r["chunk_id"]] for r in bridged):
            assert one["role"] == "bridge" and any(names[ref] in one["snippet"].lower() for ref in one["via"])
        rest = [r for r in after.values() if r["role"] != "bridge" and "omega" not in texts[r["chunk_id"]]]
        assert bridged and rest and all(r["snippet"] == texts[r["chunk_id"]][:200] for r in rest)


@needs_database
def test_a_passage_shows_the_sentence_that_it_was_found_by_and_is_ranked_as_before_until_it_has_any(url: str) -> None:
    g = generated(url)
    q, behind, said = g.x[3], "Nothing of use is said in this sentence. " * 6, "The water is let in by a gate."
    text = f"{behind}{said} {behind}"
    fake = Gateway()
    fake.vector = lambda _: (2 * q).tolist()  # a question's vector may be of any length
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.chunks SET text = text || %s", (text,))
    with client(url, fake) as c:
        before = {mode: asked(c, "alpha", mode, explain=True) for mode in ("hybrid", "bridge")}
        profile = bind(url, windows=SENTENCE)["windows"]
        assert before == {mode: asked(c, "alpha", mode, explain=True) for mode in before}  # none is written yet
        found, nearer, alike = (g.chunks[row] for row in np.argsort(g.x @ q)[:3])  # the furthest passages
        with connect(url) as admin:
            shift = {chunk: len(g.texts[g.chunks.index(chunk)]) + len(behind) for chunk in (found, nearer, alike)}
            of = [(profile, chunk, n, shift[chunk], shift[chunk] + len(said), str((sign * unit(v)).tolist()))
                  for chunk, n, sign, v in ((found, 0, -1, q), (found, 1, 1, q), (nearer, 0, -1, q))]  # fmt: skip
            of += [(profile, alike, n, at, at + 9, str(unit(q).tolist())) for n, at in ((0, shift[alike]), (1, 0))]
            admin.cursor().executemany(
                "INSERT INTO ingestion.chunk_windows (corpus_id, windows_profile, chunk_id, ordinal, char_start,"
                " char_end, vector) VALUES ('c', %s, %s, %s, %s, %s, %s)",
                of,
            )
        everywhere = {"scope": {"all": [{"text": ["use"]}]}}
        for scope in (everywhere, {}):
            after = {r["chunk_id"]: r for r in asked(c, "alpha", "hybrid", explain=True, **scope)["results"]}
            assert after[found]["scores"]["window"] == after[found]["score"] == pytest.approx(1, abs=1e-3)
            assert said in after[found]["snippet"] and said in after[alike]["snippet"]  # of equal ones the first
            low = after[nearer]
            assert low["score"] == low["scores"]["dense"] > low["scores"]["window"] and said not in low["snippet"]
        was = {r["chunk_id"]: r for r in before["hybrid"]["results"]}
        with connect(url, "navigation_reader") as conn:
            keyed = {"corpus": "c", "query": str(q.tolist()), "windows": profile, "chunks": [alike]}
            assert [row[2] for row in conn.execute(search.WINDOWS, keyed)] == [shift[alike]]  # by its key as well
        rest = after.keys() - {found, nearer, alike}
        assert len(rest) > 9 and all(after[one] | {"rank": 0} == was[one] | {"rank": 0} for one in rest)

        def unbound() -> None:
            with connect(url) as admin:
                admin.execute("DELETE FROM pipeline.corpus_profiles WHERE kind = 'windows'")

        fake.during = unbound  # while the question is embedded: what is bound is read with what it is bound to
        assert asked(c, "alpha", "hybrid", explain=True) == before["hybrid"]


# Inside a scope.


@needs_database
@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("n", [2, 200])
def test_a_scope_is_searched_as_a_corpus_of_its_chunks(url: str, n: int, windows: bool) -> None:
    """Criterion 7 of docs/agent/01-toolset-ssd.md §10: scopes of a third of the corpus, of three chunks, of one and of
    all, each in every mode and reach, against the model over the scope's rows; at two candidates a list, where the
    corpus's own two best are mostly outside the scope; without windows and with them."""
    g = generated(url)
    if windows:
        windowed(url, g)
    draw = np.random.default_rng(2)
    fake, seeds_moved, outside, unlisted = Gateway(), 0, 0, 0
    with client(url, fake, n) as c:
        for size in (13, 3, 1, len(g.chunks)):
            inside = np.isin(np.arange(len(g.chunks)), draw.permutation(len(g.chunks))[:size])
            scope = {"all": [{"in": [f"chunk:{g.chunks[i]}" for i in np.flatnonzero(inside)]}]}
            for text in ("alpha kappa", "Lambda Mu beta nu", "omega"):
                q = unit(draw.normal(size=DIMENSIONS))
                fake.vector = lambda _, q=q: q.tolist()
                lex = lexical_scores(url, text)
                for mode, reach in [(m, {}) for m in ("hybrid", "bridge", "lexical")] + [
                    ("bridge", {"reach": "scope"}),
                    ("bridge", {"reach": "corpus"}),
                ]:
                    found = asked(c, text, mode, scope=scope, **reach)
                    want = expected(g, text, q, lex, mode, n, inside, reach == {"reach": "corpus"})
                    got = [(r["chunk_id"], r["role"], r.get("via")) for r in found["results"]]
                    via = [None if w[3] is None else [f"entity:{e}" for e in w[3]] for w in want]
                    assert got == [(w[0], w[2], v) for w, v in zip(want, via, strict=True)], (size, text, mode, reach)
                    assert [r["score"] for r in found["results"]] == pytest.approx([w[1] for w in want], abs=1e-6)
                    held = set(np.array(g.chunks)[inside])
                    assert [r["in_scope"] for r in found["results"]] == [w[0] in held for w in want]
                    assert found["scope_size"] == {"chunks": size, "documents": 1} and found["resolved"] == []
                    outside += sum(not r["in_scope"] for r in found["results"])
                    if mode == "bridge":
                        best = expected(g, text, q, lex, mode, n)
                        seeds_moved += {w[0] for w in best[:2]} != {r["chunk_id"] for r in found["results"][:2]}
                    first = sorted(lex, key=lambda chunk: (-lex[chunk], chunk))[:n]
                    unlisted += mode == "lexical" and any(r["chunk_id"] not in first for r in found["results"])
    assert seeds_moved and outside  # the scope's own two best, and a bridge out of it
    assert unlisted or n > len(g.chunks)  # a hit that the corpus's candidates do not hold


@needs_database
def test_a_result_names_its_document_and_a_scope_only_adds_to_the_answer(url: str) -> None:
    m = holding(url)
    asks = {"query": "alpha beta", "mode": "lexical"}
    with client(url) as c:
        plain = asked(c, "alpha beta", "lexical")
        assert set(plain) == {"results", "mode_used", "basis"}
        assert all("in_scope" not in r for r in plain["results"])
        documents = {r["chunk_id"]: r["document"] for r in plain["results"]}
        assert documents[m.a0] == {"ref": f"document:{m.doc_a}", "title": "t", "date": "2024-01-15", "kind": "report"}
        assert documents[m.b0] == {"ref": f"document:{m.doc_b}", "title": "t", "date": None, "kind": None}

        merged = asked(c, "alpha beta", "bridge", scope={"all": [{"in": [f"concept:{m.k4}"]}]}, reach="corpus")
        assert merged["mode_used"] == "lexical"  # no gateway: the scope's lexical list
        assert {r["chunk_id"] for r in merged["results"]} == {m.a0, m.a1, m.b0}
        assert merged["resolved"] == [{"from": f"concept:{m.k4}", "to": [f"concept:{m.k1}"]}]
        assert merged["scope_size"] == {"chunks": 4, "documents": 2} and merged["basis"]["run_id"] == m.r1
        dated = asked(c, "alpha beta", "lexical", scope={"all": [{"dated": {"from": "2024-01-01"}}]})
        assert dated["scope_size"] == {"chunks": 4, "documents": 2, "undated": 6}
        served = asked(c, "alpha beta", "lexical", scope={"all": [{"in": [f"community:{m.m1}"]}]})
        assert served["scope_size"]["chunks"] == 10  # its community read in the served run
        nothing = asked(c, "alpha beta", "lexical", scope={"all": [{"text": ["absent"]}]})
        assert (nothing["results"], nothing["scope_size"]) == ([], {"chunks": 0, "documents": 0})

        for wrong, status in [
            ({"scop": {"all": []}}, 400),  # a misspelt scope is no search of the corpus
            ({"scope": {"al": []}}, 400),
            ({"scope": {}, "reach": "corpus"}, 400),  # in another mode
            ({"mode": "bridge", "reach": "corpus"}, 400),  # without a scope
            ({"mode": "bridge", "scope": {}, "reach": "all"}, 400),
            ({"scope": {"all": [{"in": ["concept:999"]}]}}, 404),
        ]:
            answer = c.post(f"{C}/search", json=asks | wrong, headers=READER)
            code = {400: "invalid_request", 404: "not_found"}[status]
            assert (answer.status_code, answer.json()["error"]["code"]) == (status, code), wrong


@needs_database
def test_a_scoped_search_reads_by_index_and_a_whole_corpus_in_time(url: str) -> None:
    m = holding(url)
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row
        clauses = {"all": [{"in": [f"community:{m.t1}"]}, {"dated": {"from": "2024-01-01"}}]}
        inside = compiled(conn, "c", m.r1, Scope.model_validate(clauses))
    named = {"text": "alpha", "n": 5, "query": "[1,0,0,0]", "profile": EMBEDDING, "seeds": [m.a0], "grams": []}
    params = inside.params | named | {"probes": ["[1,0,0,0]"], "windows": "windows:x@000000000000"}
    listed = [(f"listed, windows {of}", search.listed(inside, True, of), params) for of in (False, True)]
    planned(url, [*listed, ("bridge", search.bridging(inside), params)])
    bound = bind(url, embedding=ROUTED, resolution=RESOLUTION)["embedding"]
    with connect(url) as admin:
        grown(admin, 6000)
        admin.execute(
            "INSERT INTO ingestion.chunk_vectors (corpus_id, chunk_id, embedding_profile, vector)"
            " SELECT 'c', chunk_id, %s, '[1,0,0,0]' FROM ingestion.chunks WHERE corpus_id = 'c' ON CONFLICT DO NOTHING",
            (bound,),
        )
    fake = Gateway()
    fake.vector = lambda _: [0.6, 0.8, 0.0, 0.0]
    reader = role_url(url, "navigation_reader")
    with TestClient(api.create(reader, 50, 50, 3.0, navigation(fake))) as c:  # 30,000 chunks, tables without statistics
        for scope in ({}, {"all": [{"text": ["common"]}]}):
            found = asked(c, "common text", "bridge", scope=scope, reach="corpus")
            assert found["mode_used"] == "bridge" and len(found["results"]) == 100
    same = [chunk for (chunk,) in rows(url, "SELECT chunk_id FROM ingestion.chunks WHERE text = 'common text'")]
    with TestClient(api.create(reader, 50, 50, 3.0, navigation(fake), 10)) as c:  # ten candidates of one score each
        for query, mode in (("common text", "lexical"), ("absent", "hybrid")):  # of each list alone
            found = asked(c, query, mode, k=5, scope={"all": [{"text": ["common"]}]})
            assert [r["chunk_id"] for r in found["results"]] == sorted(same)[:5]


# The reference corpus.


@needs_database
@pytest.mark.skipif(not JOURNAL, reason="IG_REFERENCE_JOURNAL is not set: the name layer needs the chunk texts")
def test_the_bridge_step_and_its_ranking_equal_the_reference_for_the_200_seed_sets(url: str) -> None:
    """Criterion 1 of 07 §10 and the second half of criterion 3 of 04 §10: from each case's seeds the bridge reaches
    exactly the prototype's chunks, through the names the case's question does not hold. And the ranking of the
    stand-in query `x[s] + x[s + 1]` over every chunk's cosine, with no lexical part, gives the prototype's six best
    and their scores (`tools/parity/entities.py`)."""
    cases = json.loads((FIXTURE / "entities.json").read_text(encoding="utf-8"))["cases"]
    reference_corpus(url, texts=True, structural=ABSOLUTE)
    settle(url)
    chunk = [number for (number,) in rows(url, IN_ORDER)]
    row = {number: at for at, number in enumerate(chunk)}
    texts = dict(rows(url, "SELECT chunk_id, text FROM ingestion.chunks"))
    x = np.load(FIXTURE / "vectors.npy")
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.corpus_profiles WHERE kind = 'embedding'")
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # as the API reads
        for case in cases:
            question = re.split(r"(?<=[.!?])\s", texts[chunk[case["question_chunk"]]])[0]
            grams = sorted(word_grams(question))
            q = x[case["seeds"][0]] + x[(case["seeds"][0] + 1) % len(x)]
            q /= np.linalg.norm(q)
            named = {"corpus": "c", "profile": profile, "query": str(q.tolist()), "grams": grams, "probes": []}
            seeds = [chunk[at] for at in case["seeds"]]
            reached = {row[r["chunk_id"]] for r in conn.execute(search.BRIDGE, named | {"seeds": seeds})}
            assert reached | set(case["seeds"]) == set(case["bridged"]), case
            base = {
                r["chunk_id"]: search.Hit(r["chunk_id"], r["cosine"], dense=r["cosine"])
                for r in conn.execute(search.DENSE, named | {"n": len(chunk)})
            }
            top = [chunk[at] for at in case["top"][:2]]
            if not case["seed_tie"]:
                assert {hit.chunk_id for hit in search.best(base, 2)} == set(top), case
            ranked = search.best(search.pinned(conn, named, base, top, q, grams), len(case["top"]))
            assert {row[hit.chunk_id] for hit in ranked[:2]} == set(case["top"][:2])
            assert [row[hit.chunk_id] for hit in ranked[2:]] == case["top"][2:], case
            assert [hit.score for hit in ranked] == pytest.approx(case["scores"], abs=1e-5)
