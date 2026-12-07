import os

import numpy as np
import psycopg
import pytest
from spike import BEST, SCORES, best, choice, index, passes, service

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


def test_ties_fall_in_passage_id_order_not_in_row_order() -> None:
    assert best(np.array([[1.0, 1.0, 0.5, 1.0]]), np.array([3, 1, 0, 2]), 3).tolist() == [[1, 3, 0]]


def test_a_point_passes_when_its_interval_reaches_zero_and_its_bridge_beats_its_hybrid() -> None:
    def point(ci_high: float, bridge: float, hybrid: float) -> dict[str, object]:
        return {"bridge_vs_reference": {"ci_high": ci_high}, "bridge": bridge, "hybrid": hybrid}

    assert passes(point(0.0, 0.6, 0.5))
    assert not passes(point(-1e-9, 0.6, 0.5)) and not passes(point(0.01, 0.5, 0.5))


def test_the_choice_is_the_best_passing_bridge_then_the_cheapest() -> None:
    def point(scorer: str, n: int, h: str, b: str, bridge: float, passes: bool = True) -> dict[str, object]:
        return {"scorer": scorer, "n": n, "h": h, "b": b, "bridge": bridge, "passes": passes}

    grid = [
        point("bm25", 500, "zero", "zero", 0.9),  # the reference's scorer is no choice
        point("r0", 100, "zero", "zero", 0.8, passes=False),
        point("r2", 100, "exact", "exact", 0.6),
        point("r1", 200, "zero", "zero", 0.6),
        point("r0", 200, "zero", "zero", 0.6),
        point("r0", 100, "exact", "zero", 0.6),
        point("r0", 100, "zero", "exact", 0.6),
    ]
    assert choice(grid) == grid[4]  # zero before exact (b, then h) before the smaller n; then the lower r
    assert choice(grid[5:]) == grid[5] and choice(grid[:2]) is None
    smaller = point("r2", 100, "zero", "zero", 0.6)
    assert choice([grid[4], smaller]) == smaller  # the smaller n before the lower r


@pytest.mark.skipif(not URL, reason="IG_TEST_DATABASE_URL is not set")
def test_the_query_is_the_or_of_the_questions_lexemes() -> None:
    with psycopg.connect(URL) as conn:  # one transaction, rolled back: the table never outlives the test
        index(conn, ["Alpha beta", "gamma delta", "Beta's beta gamma", "zeta"])
        found = {row: ranks for row, *ranks in conn.execute(SCORES, {"q": "Who is beta?"}).fetchall()}
        assert set(found) == {0, 2} and found[2][0] > found[0][0]  # beta twice against once
        assert found[2][2] == found[2][0] / 4 and found[0][2] == found[0][0] / 2  # normalisation 2: by length
        assert conn.execute(BEST, {"q": "Who is beta?", "r": 0, "n": 1}).fetchall() == [(2,)]
        assert conn.execute(SCORES, {"q": "?!"}).fetchall() == []  # no lexeme: no match, no error
        assert conn.execute(SCORES, {"q": r"O'Beta & a|b: (c)! \ zeta"}).fetchall()  # quotes and operators are words
        conn.rollback()
