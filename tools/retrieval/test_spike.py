import os

import numpy as np
import psycopg
import pytest
from spike import BEST, SCORES, index, service

URL = os.environ.get("IG_TEST_DATABASE_URL", "")

ORDER = np.arange(7)
DENSE = np.array([[0.9, 0.1, 0.2, 0.8, 0.3, 0.0, 0.05]])
LEX = np.array([[0.0, 4.0, 2.0, 1.0, 0.0, 0.0, 0.5]])  # chunks 1, 2, 3 and 6 match the query
INF = -np.inf


def run(n: int, exact_h: bool, exact_b: bool, seen: list[np.ndarray] | None = None) -> tuple[np.ndarray, ...]:
    def bridges(seeds: np.ndarray) -> np.ndarray:
        (seen if seen is not None else []).append(seeds)
        out = np.zeros(DENSE.shape, dtype=bool)
        out[0, [*seeds[0], 6]] = True  # the seeds and chunk 6, which no list holds
        return out

    return service(DENSE, LEX, ORDER, n, exact_h, exact_b, bridges, lambda base, seeds, bridged: base + bridged)


def test_candidates_are_both_lists_and_only_they_and_the_bridged_chunks_are_ranked() -> None:
    hybrid, bridge, ranked = run(2, False, False)  # lexical list 1, 2; dense list 0, 3
    np.testing.assert_allclose(hybrid, [[0.9, 0.1 + 0.3, 0.2 + 0.3 * 0.5, 0.8, INF, INF, INF]])
    np.testing.assert_allclose(bridge, [[0.9 + 1, 0.1 + 0.1, 0.2 + 0.05, 0.8 + 1, INF, INF, 0.05 + 1]])
    assert ranked.tolist() == [[True, True, True, True, False, False, True]]


def test_a_chunk_outside_the_list_keeps_its_exact_score_only_in_the_exact_variants() -> None:
    hybrid, bridge, _ = run(2, True, True)
    assert hybrid[0, 3] == 0.8 + 0.3 * 0.25  # a dense candidate the lexical list missed
    assert bridge[0, 6] == 0.05 + 0.1 * 0.125 + 1  # a bridged chunk that is no candidate
    hybrid, bridge, _ = run(2, True, False)
    assert hybrid[0, 3] == 0.8 + 0.3 * 0.25 and bridge[0, 6] == 0.05 + 1


def test_the_seeds_are_the_best_candidates_not_the_best_chunks() -> None:
    seen: list[np.ndarray] = []
    run(1, True, True, seen)  # chunk 3 (0.8 + 0.025) is in neither top-1 list
    assert seen[0].tolist() == [[0, 1]]


def test_a_chunk_without_a_query_word_never_enters_the_lexical_list() -> None:
    dense, lex = np.array([[0.0, 0.9, 0.8]]), np.array([[0.0, 0.0, 1.0]])  # chunk 0 would tie its way into a list of 2

    def seeds_only(seeds: np.ndarray) -> np.ndarray:
        out = np.zeros(dense.shape, dtype=bool)
        np.put_along_axis(out, seeds, True, axis=1)
        return out

    hybrid, _, ranked = service(dense, lex, np.arange(3), 2, True, True, seeds_only, lambda base, seeds, bridged: base)
    np.testing.assert_allclose(hybrid, [[INF, 0.9, 0.8 + 0.3]])
    assert ranked.tolist() == [[False, True, True]]


@pytest.mark.skipif(not URL, reason="IG_TEST_DATABASE_URL is not set")
def test_the_query_is_the_or_of_the_questions_lexemes() -> None:
    with psycopg.connect(URL) as conn:  # one transaction, rolled back: the table never outlives the test
        index(conn, ["Alpha beta", "gamma delta", "Beta's beta gamma", "zeta"])
        found: dict[int, float] = dict(conn.execute(SCORES, {"q": "Who is beta?", "r": 0}).fetchall())
        assert set(found) == {0, 2} and found[2] > found[0]
        assert conn.execute(BEST, {"q": "Who is beta?", "r": 0, "n": 1}).fetchall() == [(2,)]
        assert conn.execute(SCORES, {"q": "?!", "r": 0}).fetchall() == []  # no lexeme: no match, no error
        conn.rollback()
