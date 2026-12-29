"""The windows of a corpus's passages (02 §3.3, §7.8): the command that writes them, as role `ingestion` against a fake
gateway, and the search over them."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import psycopg
import pytest
from ig_common.worker import JobFailed
from ig_ingestion import windows
from ig_ingestion.windows import NoWindows, write
from ingestiontest import ROUTED, Gateway, add, client_of, embedded, seal, supersede, unit
from pgtest import connect, needs_database, rows
from pipelinetest import bind

pytestmark = needs_database

SENTENCE = {"sentences": 1, "step": 1, "least": 10, "most": 400}
TEXTS = ["The first came late. The second did not.", "One sentence alone."]
STORED = (
    "SELECT chunk_id, ordinal, char_start, char_end, vector::real[] FROM ingestion.chunk_windows"
    " WHERE windows_profile = %s ORDER BY 1, 2"
)


@pytest.fixture
def fake() -> Gateway:
    return Gateway()


@pytest.fixture
def bound(url: str) -> dict[str, str]:
    return bind(url, embedding=ROUTED, windows=SENTENCE)


def filled(url: str, *texts: str, external_id: str = "a") -> list[int]:
    """A sealed document's chunks."""
    with connect(url, "ingestion") as conn:
        chunks = add(conn, external_id, [0] * len(texts), texts=texts)
        seal(conn, "c")
    return chunks


def run(url: str, fake: Gateway) -> dict[str, int]:
    with connect(url, "ingestion") as conn:
        return write(conn, client_of(fake), "c")


def stored(url: str, bound: dict[str, str]) -> list[tuple[Any, ...]]:
    return rows(url, STORED, bound["windows"])


def test_every_current_chunk_has_a_vector_for_each_of_its_sentences(
    url: str, fake: Gateway, bound: dict[str, str]
) -> None:
    first, second = filled(url, *TEXTS)
    with connect(url, "ingestion") as conn:
        add(conn, "unsealed", [0], texts=["Not current yet."])
    assert run(url, fake) == {"chunks": 2, "windows": 3, "refused": 0, "removed": 0}
    told = {(chunk, ordinal): (start, end, vector) for chunk, ordinal, start, end, vector in stored(url, bound)}
    assert [(key, at[:2]) for key, at in sorted(told.items())] == sorted(
        [((first, 0), (0, 20)), ((first, 1), (21, 40)), ((second, 0), (0, 19))]
    )
    assert told[first, 1][2] == pytest.approx(embedded("The second did not."), abs=1e-3)  # half precision


def test_a_second_run_changes_nothing_and_a_new_batch_is_added_to(
    url: str, fake: Gateway, bound: dict[str, str]
) -> None:
    filled(url, *TEXTS)
    run(url, fake)
    before, asked = rows(url, "SELECT ctid, xmin, * FROM ingestion.chunk_windows"), len(fake.requests)
    assert run(url, fake) == {"chunks": 0, "windows": 0, "refused": 0, "removed": 0}
    assert rows(url, "SELECT ctid, xmin, * FROM ingestion.chunk_windows") == before and len(fake.requests) == asked
    [new] = filled(url, "Another document came.", external_id="b")
    assert run(url, fake) == {"chunks": 1, "windows": 1, "refused": 0, "removed": 0}
    assert [row[0] for row in stored(url, bound)].count(new) == 1


def test_the_profile_tells_how_a_passage_is_cut(url: str, fake: Gateway) -> None:
    said = {"sentences": 2, "step": 2, "least": 5, "most": 12}
    bound = bind(url, embedding=ROUTED, windows=said)
    text = "Yes. It came. It went. It was seen again."
    filled(url, text)
    run(url, fake)
    kept = [text[start:end] for _, _, start, end, _ in stored(url, bound)]
    assert kept == ["Yes. It came. It went.", "It was seen again."]


def test_a_vector_is_kept_of_unit_length(url: str, fake: Gateway, bound: dict[str, str]) -> None:
    filled(url, TEXTS[1])
    fake.vector = lambda text: [2 * value for value in embedded(text)]
    run(url, fake)
    [(*_, vector)] = stored(url, bound)
    assert vector == pytest.approx(embedded(TEXTS[1]), abs=1e-3)


def test_the_planner_knows_what_a_run_wrote(url: str, fake: Gateway, bound: dict[str, str]) -> None:
    filled(url, *TEXTS)
    run(url, fake)
    known = "SELECT reltuples FROM pg_class WHERE oid = 'ingestion.chunk_windows_default'::regclass"
    assert rows(url, known) == [(3,)]


def test_a_run_keeps_to_its_corpus(url: str, fake: Gateway, bound: dict[str, str]) -> None:
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'test')")
    other = bind(url, "d", name="other", embedding=ROUTED, windows=SENTENCE | {"least": 5})
    filled(url, *TEXTS)
    with connect(url, "ingestion") as conn:
        [elsewhere] = add(conn, "a", [0], corpus="d", texts=["It is of another corpus."])
        seal(conn, "d")
        assert write(conn, client_of(fake), "d") == {"chunks": 1, "windows": 1, "refused": 0, "removed": 0}
    assert run(url, fake) == {"chunks": 2, "windows": 3, "refused": 0, "removed": 0}
    assert [row[0] for row in stored(url, other)] == [elsewhere]


def test_a_second_run_waits_for_the_first(url: str, fake: Gateway, bound: dict[str, str]) -> None:
    filled(url, *TEXTS)
    with ThreadPoolExecutor() as pool:
        with connect(url, "ingestion") as conn:
            conn.execute(windows.LOCK, ("c",))
            second = pool.submit(run, url, fake)
            waiting = (
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event = 'advisory'"
            )
            while rows(url, waiting) != [(1,)]:
                assert not second.done()
            assert fake.requests == []
        assert second.result(10)["windows"] == 3


def test_a_page_is_written_whole_or_not_at_all(url: str, fake: Gateway, bound: dict[str, str]) -> None:
    filled(url, *TEXTS)
    fake.vector = lambda text: [1e300, 0, 0, 0] if text == "The second did not." else embedded(text)
    with pytest.raises(psycopg.DataError):
        run(url, fake)
    assert stored(url, bound) == []  # a chunk with a part of its windows would pass for one that is done


def test_a_run_that_was_stopped_goes_on_from_the_last_page_it_wrote(
    url: str, fake: Gateway, bound: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("ig_ingestion.windows.PAGE", 1)
    later, first = filled(url, *TEXTS)  # a page is of the least ids, and these descend
    fake.vector = lambda text: embedded(text) if text == TEXTS[1] else [1.0]
    with pytest.raises(JobFailed, match="dimension"):
        run(url, fake)
    assert {row[0] for row in stored(url, bound)} == {first}
    fake.vector = embedded
    assert run(url, fake) == {"chunks": 1, "windows": 2, "refused": 0, "removed": 0}
    assert {row[0] for row in stored(url, bound)} == {first, later}


def test_the_rows_of_a_retired_chunk_and_of_a_profile_no_longer_bound_go(
    url: str, fake: Gateway, bound: dict[str, str]
) -> None:
    [old] = filled(url, "It was written so.")
    run(url, fake)
    with connect(url, "ingestion") as conn:
        [new] = supersede(conn, "a", [0], 2, texts=["Then it was written over."])
        seal(conn, "c")
    assert run(url, fake) == {"chunks": 1, "windows": 1, "refused": 0, "removed": 1}
    assert [row[0] for row in stored(url, bound)] == [new] != [old]
    with connect(url) as admin:
        admin.execute("DELETE FROM pipeline.corpus_profiles WHERE kind = 'windows'")
    other = bind(url, name="other", windows=SENTENCE | {"least": 5})
    assert run(url, fake) == {"chunks": 1, "windows": 1, "refused": 0, "removed": 1}
    assert stored(url, bound) == [] and len(stored(url, other)) == 1


def test_a_window_that_the_provider_refuses_is_left_out_and_counted(
    url: str, fake: Gateway, bound: dict[str, str]
) -> None:
    [first, second] = filled(url, *TEXTS)
    answer = client_of(fake)

    def refusing(request: httpx.Request) -> httpx.Response:
        if b"The second" in request.content:
            error = {"code": "upstream_error", "message": "m", "retryable": False}
            return httpx.Response(502, json={"error": error})
        return fake(request)

    answer = httpx.Client(
        base_url="http://gateway", headers=dict(answer.headers), transport=httpx.MockTransport(refusing)
    )
    with connect(url, "ingestion") as conn:
        assert write(conn, answer, "c") == {"chunks": 2, "windows": 2, "refused": 1, "removed": 0}
        assert sorted(row[:2] for row in stored(url, bound)) == sorted([(first, 0), (second, 0)])
        filled(url, "The second again.", "The second once more.", external_id="b")
        for _ in range(2):  # each is asked for again, and that is no failure
            assert write(conn, answer, "c") == {"chunks": 2, "windows": 0, "refused": 2, "removed": 0}


def test_a_profile_that_would_leave_sentences_out_is_refused_before_a_row_goes(
    url: str, fake: Gateway, bound: dict[str, str]
) -> None:
    filled(url, *TEXTS)
    run(url, fake)
    with connect(url) as admin:
        admin.execute("DELETE FROM pipeline.corpus_profiles WHERE kind = 'windows'")
    bind(url, name="wide", windows=SENTENCE | {"step": 2})
    with pytest.raises(NoWindows, match="not one that this release applies"):
        run(url, fake)
    assert len(stored(url, bound)) == 3


def test_a_corpus_is_refused_that_binds_no_windows_or_embeds_nothing_by_itself(url: str, fake: Gateway) -> None:
    with pytest.raises(NoWindows, match="binds no profile"):
        run(url, fake)
    bind(url, embedding=ROUTED | {"centring": "running_mean"}, windows=SENTENCE)
    filled(url, *TEXTS)
    with pytest.raises(NoWindows, match="embedding profile"):
        run(url, fake)
    assert fake.requests == []


def test_the_search_gives_the_current_chunks_by_their_best_window(url: str, bound: dict[str, str]) -> None:
    near, far, retired = filled(url, "One.", "Two.", "Three.")
    window = (
        "INSERT INTO ingestion.chunk_windows (corpus_id, windows_profile, chunk_id, ordinal, char_start, char_end,"
        " vector) VALUES (%s, %s, %s, %s, %s, %s, %s)"
    )
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'test')")
    bind(url, "d", windows=SENTENCE)
    with connect(url, "ingestion") as conn:
        [unsealed] = add(conn, "b", [0], texts=["Four."])
        [other] = add(conn, "a", [0], corpus="d", texts=["Five."])
        seal(conn, "d")
        of = [(near, 0, 2), (near, 1, 0), (far, 0, 1), (far, 1, 1), (retired, 0, 0), (unsealed, 0, 0)]
        for chunk, ordinal, axis in of:
            conn.execute(window, ("c", bound["windows"], chunk, ordinal, ordinal, ordinal + 3, unit(axis)))
        conn.execute(window, ("c", "windows:other@000000000000", far, 0, 0, 3, unit(0)))  # not the bound profile's
        conn.execute(window, ("d", bound["windows"], other, 0, 0, 3, unit(0)))
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (retired,))
    query, most = "[0.8, 0.6, 0.0, 0.0]", "SELECT * FROM ingestion_api.window_search_v1('c', %s, %s)"
    for role in ("navigation", "navigation_reader"):
        with connect(url, role) as conn, conn.cursor() as cur:
            found = cur.execute(most, (query, 9)).fetchall()
            assert [column.name for column in cur.description or ()] == ["chunk_id", "cosine", "char_start", "char_end"]
            assert found == [(near, pytest.approx(0.8, abs=1e-3), 1, 4), (far, pytest.approx(0.6, abs=1e-3), 0, 3)]
            assert cur.execute(most, (query, 1)).fetchall() == found[:1]


def test_a_plan_without_its_values_reads_the_vector_that_is_sought_once(url: str) -> None:
    call = "SELECT * FROM ingestion_api.window_search_v1($1, $2::real[]::public.halfvec, 5)"
    plan = "\n".join(line for (line,) in rows(url, f"EXPLAIN (GENERIC_PLAN, VERBOSE) {call}"))
    assert plan.count("::real[]") + plan.count("$2") <= 2 and "<#> (InitPlan" in plan, plan


def test_all_that_a_scan_reads_lies_in_the_row(url: str) -> None:
    """At a real vector's length, over which PostgreSQL moves out of a row what it may and cannot make shorter."""
    corpus, profile = "abcdefghijklmnopqrstuvwxyz0123456789", f"windows:{'n' * 40}@{'0' * 12}"
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES (%s, 'test')", (corpus,))
        with connect(url, "ingestion") as conn:
            [chunk] = add(conn, "a", [0], corpus=corpus, texts=["One."])
        admin.execute(
            "INSERT INTO ingestion.chunk_windows VALUES (%s, %s, %s, 0, 0, 4, %s)",
            (corpus, profile, chunk, str([0.5] * 1024)),
        )
        beside = "SELECT reltoastrelid::regclass::text FROM pg_class WHERE relname = 'chunk_windows_default'"
        [(table,)] = admin.execute(beside).fetchall()
        assert table == "-" or admin.execute(f"SELECT count(*) FROM {table}").fetchall() == [(0,)]
