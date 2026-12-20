"""A growth profile's per-script centring (04 §3.3, step 3c): a text's script, from its letters, and the mean its
vector loses; under adaptive centring, the frame's counts and target, the radius, the move from the anchor, the
deadband, the rows' centring and the shares."""

import dataclasses
import itertools

import numpy as np
import pytest
from ig_common.centring import TINY, Frame, after, before, centre, centred, keys, move, script


def test_a_text_s_script_is_the_one_most_of_its_letters_are_written_in() -> None:
    assert script("abc déf") == "LATIN" and script("абв ґії") == "CYRILLIC" and script("αβγ") == "GREEK"
    assert script("abcd ааа і") == "LATIN" and script("abc аааі") == "CYRILLIC"  # by count
    assert script("ab аб") == "LATIN" and script("аб ab") == "CYRILLIC"  # a tie: the script met first
    assert script("12, 3.4 — %") == "" and script("") == ""  # no letters


def test_a_vector_loses_its_script_s_mean_or_else_the_means_average_and_comes_back_to_unit_length() -> None:
    held = {"LATIN": [1.0, 0.0], "CYRILLIC": [0.0, 3.0]}
    vectors = np.array([[2.0, 0.0], [0.0, 5.0], [0.5, 2.5], [1.5, 1.5], [1.0, 0.0]])
    texts = ["abc", "абв", "αβγ", "12", "xyz"]  # another script and no letters lose the average [0.5, 1.5]
    assert centred(vectors, texts, held).tolist() == [[1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [1.0, 0.0], [0.0, 0.0]]
    assert centred(vectors, texts, None) is vectors and centred(vectors[:0], [], held).shape == (0, 2)  # as given


# Adaptive centring (`docs/plans/adaptive-centring.md`): means that follow the current rows, a deadband, centroids
# re-projected from an anchor.
PRIOR = np.array([[0.1, 0.2, 0.0, 0.0], [0.0, -0.1, 0.2, 0.1]])  # two scripts' means, in their sorted order


def unit(x: np.ndarray) -> np.ndarray:
    return np.asarray(x / np.linalg.norm(x, axis=1, keepdims=True), dtype=np.float32)


def counted() -> tuple[Frame, np.ndarray, np.ndarray]:
    """18 unit rows: 4 of the first script, 12 of the second, 2 of none, interleaved."""
    x = unit(np.random.default_rng(0).normal(size=(18, 4))).astype(np.float64)
    order = np.array([1, 0, 1, 1, 2, 1, 0, 1, 1, 1, 0, 1, 2, 1, 1, 0, 1, 1])
    return Frame.start(PRIOR).counted(x, order), x, order


def test_texts_are_keyed_by_their_script_among_the_prior_s_sorted_scripts() -> None:
    names = ["CYRILLIC", "LATIN"]
    assert keys(["abc", "абв", "αβγ", "12", ""], names).tolist() == [1, 0, 2, 2, 2]


def test_the_frame_counts_the_current_rows_by_script_and_a_retired_row_leaves_it_as_if_never_added() -> None:
    frame, x, k = counted()
    assert frame.count.tolist() == [4.0, 12.0]  # a row of none is counted nowhere
    np.testing.assert_allclose(frame.total[1], x[k == 1].sum(axis=0))
    back, never = frame.counted(x[12:], k[12:], -1), Frame.start(PRIOR).counted(x[:12], k[:12])
    assert back.count.tolist() == never.count.tolist()
    np.testing.assert_allclose(back.total, never.total, rtol=1e-9, atol=1e-12)
    np.testing.assert_allclose(frame.target(3.0)[1], (3 * PRIOR[1] + x[k == 1].sum(axis=0)) / 15)
    assert np.array_equal(Frame.start(PRIOR).target(3.0), PRIOR)  # no row: the prior
    assert frame.drift(3.0) == float(np.linalg.norm(frame.target(3.0) - PRIOR, axis=1).max())


def test_the_radius_is_unit_rows_rms_distance_from_the_active_mean_and_finite_without_a_row() -> None:
    frame, x, k = counted()
    held = x[k == 1]
    assert frame.radii(0.0)[1] == pytest.approx(float(np.sqrt(np.mean(np.sum((held - PRIOR[1]) ** 2, axis=1)))))
    empty = Frame.start(PRIOR)  # a script without rows: the prior's rows alone, `sqrt(1 - |prior|²)`
    np.testing.assert_allclose(empty.radii(1500.0), np.sqrt(1 - np.sum(PRIOR**2, axis=1)))
    letterless = Frame.start(PRIOR).counted(x[:2], np.array([2, 2]))  # a corpus of rows of no script of the prior
    np.testing.assert_allclose(letterless.radii(0.0), empty.radii(0.0))
    moved = dataclasses.replace(frame, active=frame.target(0.0))  # then every row of the script retired
    gone = moved.counted(x[k == 1], k[k == 1], -1)
    assert gone.count[1] == 0 and np.all(np.isfinite(gone.radii(0.0)))
    far = Frame.start(2 * np.eye(2, 4))  # a prior longer than a row: `1 - 2<prior, prior> + |prior|²` is -3
    assert np.array_equal(far.radii(0.0), np.full(2, np.sqrt(TINY)))  # the least squared radius, not its size


def anchored(seed: int = 3, count: int = 12) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    return (
        unit(rng.normal(size=(count, 4))),
        rng.dirichlet([1.0, 1.0], count).astype(np.float32),
        rng.uniform(0.5, 1.0, count),
    )


def test_many_moves_equal_one_direct_move_because_each_keeps_the_concepts_anchor() -> None:
    centroids, shares, scales = anchored()
    steps = np.random.default_rng(4).normal(scale=0.01, size=(25, 2, 4))
    means = np.cumsum(np.vstack([PRIOR[None], steps]), axis=0)  # 26 means, 25 moves
    carried, k = centroids, scales
    for old, new in itertools.pairwise(means):
        carried, k = move(carried, shares, k, old, new)
    direct, kd = move(centroids, shares, scales, means[0], means[-1])
    assert np.abs(carried - direct).max() <= 25e-6 and np.allclose(k, kd, rtol=1e-5)  # 1e-6 a move
    anchor = scales[:, None] * centroids + shares @ means[0]
    np.testing.assert_allclose(k[:, None] * carried + shares @ means[-1], anchor, atol=25e-6)
    same, kept = move(centroids, shares, scales, PRIOR, PRIOR)  # no change of means: the centroid as it was
    assert np.abs(same - centroids).max() <= 1e-7 and np.allclose(kept, scales)


def test_a_concept_whose_anchor_meets_the_new_mean_keeps_its_centroid() -> None:
    centroid, shares, scale = unit(np.array([[1.0, 0, 0, 0]])), np.array([[1.0, 0.0]], np.float32), np.array([0.1])
    new = PRIOR + np.array([[0.1, 0, 0, 0], [0, 0, 0, 0]])  # v = k·c + (old - new) = 0
    moved, k = move(centroid, shares, scale, PRIOR, new)
    assert np.array_equal(moved, centroid) and k[0] == TINY


def test_below_eps_nothing_moves_at_eps_every_concept_moves_once_and_a_replay_never_moves() -> None:
    frame, _, _ = counted()
    drift = frame.drift(10.0)
    centroids, shares, scales = anchored(count=3)
    still = before(frame, centroids, shares, scales, 10.0, np.nextafter(drift, np.inf))
    assert still[0] is frame and still[1] is centroids and still[2] is scales and not still[3]
    moved = before(frame, centroids, shares, scales, 10.0, drift)
    assert moved[3] and moved[0].shifts == 1 and np.array_equal(moved[0].active, frame.target(10.0))
    expected = move(centroids, shares, scales, frame.active, frame.target(10.0))
    assert np.array_equal(moved[1], expected[0]) and np.array_equal(moved[2], expected[1])
    assert not before(frame, centroids, shares, scales, 10.0, drift, replay=True)[3]
    anew = before(frame, centroids, shares, scales, 10.0, drift, anew=True)  # the harness's `step`: k from the radii
    radii = shares.astype(np.float64) @ frame.radii(10.0)
    assert np.array_equal(anew[1], move(centroids, shares, radii, frame.active, frame.target(10.0))[0])


def test_rows_are_centred_on_their_script_s_active_mean_as_a_profile_s_means_centre_them() -> None:
    frame, x, k = counted()
    texts = [("абв", "abc", "12")[key] for key in k]
    named = {"CYRILLIC": frame.active[0].tolist(), "LATIN": frame.active[1].tolist()}
    rows = centre(x, k, frame.active)
    assert rows.dtype == np.float32
    assert np.array_equal(rows, centred(x, texts, named).astype(np.float32))  # a row of none: the means' average


def test_the_means_key_order_changes_no_row() -> None:
    """A run's means come back from `jsonb` in its own key order; a row of no named script loses one average whatever
    that order: the sorted scripts', as the growth's `centre` takes it."""
    rng = np.random.default_rng(3)
    means = {name: rng.normal(size=64).tolist() for name in ("LATIN", "CYRILLIC", "GREEK")}
    texts, x = ["12", "", "\u0561\u0562", "abc"] * 25, rng.normal(size=(100, 64)).astype(np.float32)
    held = [centred(x, texts, {name: means[name] for name in order}) for order in itertools.permutations(means)]
    assert all(np.array_equal(rows, held[0]) for rows in held)


def test_a_minted_concepts_shares_follow_its_weights_evenly_where_they_sum_to_zero_and_set_its_scale() -> None:
    frame, _, _ = counted()
    minted = [(0, 1, 0.5), (0, 0, 0.25), (1, 2, 0.0), (1, 1, 0.0)]  # (concept, script key, weight); key 2: none
    empty = np.empty(0)
    shares, scales = after(frame, 10.0, np.empty((0, 2), np.float32), empty, 0, [], minted, 0.05, empty, empty, 2)
    np.testing.assert_allclose(shares, [[1 / 3, 2 / 3], [0.25, 0.75]], rtol=1e-6)
    np.testing.assert_allclose(scales, shares.astype(np.float64) @ frame.radii(10.0))


def test_a_cut_step_cuts_the_shares_and_an_untouched_concept_keeps_its_own() -> None:
    frame, _, _ = counted()
    start, counts = np.array([[1.0, 0.0], [0.5, 0.5]], dtype=np.float32), np.array([0, 4])
    whole, _ = after(frame, 10.0, start, np.ones(2), 2, [(0, 1)], [], 0.05, counts, np.ones(2), 2)
    cut, scales = after(frame, 10.0, start, np.full(2, 0.7), 2, [(0, 1)], [], 0.05, counts, np.array([0.25, 1.0]), 2)
    np.testing.assert_allclose(cut[0], start[0] + 0.25 * (whole[0] - start[0]), rtol=1e-6)
    assert np.array_equal(cut[1], start[1]) and scales[1] == 0.7  # not pulled, not minted: untouched
    one = after(frame, 10.0, start, np.ones(2), 2, [(1, 2)], [], 0.05, counts, np.ones(2), 2)[0]  # a row of none
    a = 0.05 / np.sqrt(5)
    np.testing.assert_allclose(one[1], (1 - a) * start[1] + a * np.array([0.5, 0.5]), rtol=1e-6)
