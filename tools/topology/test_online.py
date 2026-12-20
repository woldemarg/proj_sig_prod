import dataclasses
from typing import Any

import geometry
import numpy as np
import online
import pytest
import topology
from geometry import unit
from ig_graph import engine
from test_topology import PARITY, labelled, multi, quiet, scored, toy
from topology import config, grow, run_arm

NONE: dict[str, Any] = {"rho": None, "values": {}}
STATIC = {"centre": "static", "by": "script"}
PRIOR = {"latin": np.array([0.5, 0.1, 0.0, 0.0]), "cyrillic": np.array([0.1, 0.5, 0.0, 0.0])}
PRIOR_16 = {"latin": 0.5 * unit(np.eye(16)[:1] * 5 + 1)[0], "cyrillic": 0.5 * unit(np.eye(16)[1:2] * 5 + 1)[0]}


def rows() -> dict[str, np.ndarray]:
    """Three batches of six rows in 4 dimensions: Latin and Cyrillic rows about their own directions, the second batch
    without Cyrillic, the third with a row without letters and one of a script the prior lacks."""
    scripts = np.array([*["LATIN", "CYRILLIC"] * 3, *["LATIN"] * 6, "LATIN", "CYRILLIC", "", "CJK", "LATIN", "LATIN"])
    base = {"LATIN": [3.0, 0, 0, 0], "CYRILLIC": [0, 3.0, 0, 0], "": [0, 0, 3.0, 0], "CJK": [0, 0, 0, 3.0]}
    x = unit(np.array([base[s] for s in scripts]) + np.random.default_rng(5).normal(size=(18, 4)))
    groups = np.array(["uk" if s == "CYRILLIC" else "en" for s in scripts])
    return {"x": x, "scripts": scripts, "groups": groups, "ends": np.array([6, 12, 18])}


def walked(rows_to_freeze: int, shift: str = "none", data: dict[str, np.ndarray] | None = None) -> online.Walk:
    data = rows() if data is None else data
    arm = STATIC | {"online": {"rows": rows_to_freeze, "shift": shift}}
    return online.walk(data, data["ends"], arm, PRIOR | {"global": np.zeros(4)})


def test_a_script_adapts_from_the_prior_until_it_has_taken_n_rows_then_stays_frozen() -> None:
    data, found = rows(), walked(6)
    x, latin, cyrillic = data["x"].astype(np.float64), data["scripts"] == "LATIN", data["scripts"] == "CYRILLIC"
    assert found.names == ["cyrillic", "latin"]  # the prior's scripts, less its average
    np.testing.assert_allclose(found.means[0][1], 0.5 * PRIOR["latin"] + 0.5 * x[:6][latin[:6]].mean(axis=0))
    np.testing.assert_allclose(found.means[1][1], x[:12][latin[:12]].mean(axis=0))  # 9 rows, the batch whole: w = 1
    np.testing.assert_array_equal(found.means[2][1], found.means[1][1])  # frozen: the third batch's rows left out
    np.testing.assert_array_equal(found.means[1][0], found.means[0][0])  # a batch without the script moves nothing
    np.testing.assert_allclose(found.means[2][0], PRIOR["cyrillic"] / 3 + 2 / 3 * x[cyrillic].mean(axis=0))
    assert (found.summary["latin"]["frozen_after"], found.summary["latin"]["rows"]) == (2, 9)
    assert (found.summary["cyrillic"]["frozen_after"], found.summary["cyrillic"]["rows"]) == (None, 4)
    exact = walked(3)  # three Latin rows in the first batch: frozen at exactly `N`
    assert exact.summary["latin"]["rows"] == 3 and np.array_equal(exact.means[1][1], exact.means[0][1])


def test_the_radius_is_the_rows_root_mean_square_distance_from_the_mean() -> None:
    data, found = rows(), walked(100)
    held, mean = data["x"].astype(np.float64)[data["scripts"] == "CYRILLIC"], found.means[2][0]
    assert found.radii[2][0] == pytest.approx(float(np.sqrt(np.mean(np.sum((held - mean) ** 2, axis=1)))))
    unseen = walked(100, data=data | {"scripts": np.where(data["scripts"] == "CYRILLIC", "", data["scripts"])})
    assert unseen.radii[2][0] == 1.0 and np.array_equal(unseen.means[2][0], PRIOR["cyrillic"])


def test_each_batch_is_centred_on_its_means_as_a_static_arm_and_an_export_without_scripts_keys_by_group() -> None:
    data, found = rows(), walked(6)

    def static(x: np.ndarray, means: np.ndarray, groups: np.ndarray, scripts: np.ndarray | None) -> np.ndarray:
        named = {name: means[found.names.index(name)] for name in PRIOR} | {"global": np.zeros(4)}  # the prior's order
        return geometry.transform(x, data["ends"], STATIC, None, groups, named, scripts)

    for batch, (start, end) in enumerate([(0, 6), (6, 12), (12, 18)]):
        cut = slice(start, end)  # a row without letters, or of a script without a mean, on the means' average
        assert np.array_equal(
            found.rows[cut], static(data["x"][cut], found.means[batch], data["groups"][cut], data["scripts"][cut])
        )
    assert np.array_equal(found.final, static(data["x"], found.means[-1], data["groups"], data["scripts"]))
    keyed = walked(6, data={key: value for key, value in data.items() if key != "scripts"})
    assert keyed.keys.tolist() == [0 if g == "uk" else 1 for g in data["groups"].tolist()]
    assert np.array_equal(keyed.final, static(data["x"], keyed.means[-1], data["groups"], None))
    assert "residual_final" in found.summary and "residual_final" not in keyed.summary


def store_of() -> tuple[engine.ConceptStore, list[dict[str, Any]]]:
    """Three concepts: one of two Latin rows, one of a Cyrillic row, one of a Latin row and the row without letters."""
    store = engine.ConceptStore()
    store.append_concepts(unit(np.eye(4)[:3] + 0.1), np.array([2, 1, 2]), 0)
    acts = [{"chunk_id": r, "concept_id": c, "weight": 1.0} for r, c in [(0, 0), (2, 0), (1, 1), (4, 2), (14, 2)]]
    return store, acts


@pytest.mark.parametrize("shift", online.SHIFTS)
def test_a_concept_moves_by_each_script_s_change_of_mean_by_its_share_of_the_concept(shift: str) -> None:
    found = walked(100, shift)
    store, acts = store_of()
    before = store.embeddings.copy()
    found.move(store, 0, acts)  # the first batch: nothing grown yet
    assert np.array_equal(store.embeddings, before)
    found.move(store, 2, acts)  # both scripts and two rows of none arrive in the third batch
    change = found.means[2] - found.means[1]
    scale = 1.0 if shift == "raw" else found.radii[2][:, None]
    shares = np.array([[0, 1], [1, 0], [0.25, 0.75]])  # (cyrillic, latin); the row of none counts half to each
    step = shares @ (change / scale)
    if shift == "resultant":  # the length of the members' mean, as their batches centred them
        members = ([0, 2], [1], [4, 14])
        step /= np.array([max(0.1, float(np.linalg.norm(found.rows[m].mean(axis=0)))) for m in members])[:, None]
    expected = before if shift == "none" else unit(before.astype(np.float64) - step)
    np.testing.assert_allclose(store.embeddings, expected, atol=1e-6)
    assert shift == "none" or not np.allclose(store.embeddings, before)


@pytest.mark.parametrize("length", [0.6, 0.8, 1.0])
def test_resultant_follows_the_members_mean_where_scaled_moves_a_centroid_by_its_length(length: float) -> None:
    """Two members at `±θ` about a unit centroid, their mean `cos θ` long, both moved by a mean's change across them:
    `resultant` turns the centroid as the members' mean turns, `scaled` by `length` times as much."""
    side = float(np.sqrt(1 - length**2))
    members = np.array([[length, side, 0, 0], [length, -side, 0, 0]], dtype=np.float32)
    change = np.array([[0, 0, 0.05, 0]])
    turned = {}
    for shift in ("scaled", "resultant"):
        found = online.Walk(
            ["latin"],
            np.zeros(2, dtype=np.int64),
            [np.zeros((1, 4)), change],
            [np.ones(1)] * 2,
            members,
            members,
            shift,
            {},
        )
        store = engine.ConceptStore()
        store.append_concepts(np.array([[1, 0, 0, 0]], dtype=np.float32), np.array([2]), 0)
        found.move(store, 1, [{"chunk_id": r, "concept_id": 0, "weight": 1.0} for r in (0, 1)])
        turned[shift] = store.embeddings[0].astype(np.float64)
    true = unit(unit(members.astype(np.float64) - change).mean(axis=0, keepdims=True))[0]  # the members' new mean

    def angle(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.degrees(np.arccos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))

    assert angle(turned["resultant"], true) < 0.1
    assert angle(turned["scaled"], true) == pytest.approx(
        (1 - length) * angle(np.array([1.0, 0, 0, 0]), true), abs=0.15
    )


def test_a_concept_whose_members_cancel_moves_as_if_their_mean_were_a_tenth_long() -> None:
    members = np.array([[0, 1, 0, 0], [0, -1, 0, 0]], dtype=np.float32)
    change = [np.zeros((1, 4)), np.array([[0, 0, 0.01, 0]])]
    found = online.Walk(
        ["latin"], np.zeros(2, dtype=np.int64), change, [np.ones(1)] * 2, members, members, "resultant", {}
    )
    store = engine.ConceptStore()
    store.append_concepts(np.array([[1, 0, 0, 0]], dtype=np.float32), np.array([2]), 0)
    found.move(store, 1, [{"chunk_id": r, "concept_id": 0, "weight": 1.0} for r in (0, 1)])
    np.testing.assert_allclose(store.embeddings[0], unit(np.array([[1, 0, -0.1, 0]]))[0], atol=1e-6)


def test_no_concept_moves_once_every_script_is_frozen() -> None:
    found = walked(2, "scaled")  # both scripts take three rows in the first batch
    store, acts = store_of()
    before = store.embeddings
    found.move(store, 2, acts)
    assert store.embeddings is before  # not even brought back to unit length: a frozen run is one static space


@pytest.mark.parametrize(
    ("arm", "prior"),
    [
        (STATIC | {"online": {"rows": 6, "shift": "half"}}, PRIOR),
        (STATIC | {"online": {"rows": 0, "shift": "none"}}, PRIOR),
        (STATIC | {"online": {"rows": 6, "shift": "none"}}, None),
        ({"online": {"rows": 6, "shift": "none"}}, PRIOR),
    ],
)
def test_an_unknown_shift_no_rows_no_prior_or_an_arm_not_centred_stops_the_arm(arm: dict[str, Any], prior: Any) -> None:
    with pytest.raises(SystemExit, match="online centring"):
        online.walk(rows(), rows()["ends"], arm, prior)


def test_the_growth_moves_the_concepts_before_each_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    data, found = rows(), walked(100, "scaled")
    seen: list[tuple[int, int]] = []
    real = online.Walk.move

    def move(self: online.Walk, store: engine.ConceptStore, batch: int, acts: list[Any]) -> None:
        seen.append((batch, len(store.chunk_counts)))
        real(self, store, batch, acts)

    monkeypatch.setattr(online.Walk, "move", move)
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    growth = grow(found.rows, data["ends"], cfg, walk=found)
    assert seen == [(0, 0), (1, growth.sizes[0]), (2, growth.sizes[1])]  # the store as the batch before left it
    assert not np.array_equal(growth.final.centroids, grow(found.rows, data["ends"], cfg).final.centroids)


def scripted() -> dict[str, Any]:
    """`labelled`, its entity links scored, every third row Cyrillic and one row without letters."""
    scripts = np.where(np.arange(120) % 3 == 0, "CYRILLIC", "LATIN")
    scripts[7] = ""
    return scored(labelled()) | {"scripts": scripts}


def curves(result: dict[str, Any]) -> list[dict[str, Any]]:
    """A result's panels, seed by seed: its traces hold wall times."""
    return [run["curve"] for run in result["runs"]]


def test_a_none_arm_whose_rows_the_prior_does_not_know_grows_today_s_graph() -> None:
    """No mean moves without a row of the prior's scripts, so `none` grows the static arm's graph; at any finite `N`
    a script's mean moves from its first row (`w = n / N`), so this is the only exact equality."""
    data = scripted() | {"scripts": np.full(120, "CJK")}
    arm: dict[str, Any] = {"name": "toy", "embedder": "toy", "set": "all", "batch_size": 40, "order": "interleaved"}
    arm |= {"factor": 1.0, "peers": 3} | STATIC
    static, before = run_arm(arm, multi(), data, data, quiet, means=PRIOR_16)
    moved, after = run_arm(arm | {"online": {"rows": 30, "shift": "none"}}, multi(), data, data, quiet, means=PRIOR_16)
    assert curves(moved) == curves(static) and moved["online"]["latin"]["rows"] == 0
    for seed, grown in before.items():
        assert all(np.array_equal(getattr(after[seed].final, key), getattr(grown.final, key)) for key in topology.SAVED)


def test_an_online_arm_grows_on_its_batches_rows_and_records_its_means() -> None:
    data = scripted()
    arm: dict[str, Any] = {"name": "toy", "embedder": "toy", "set": "all", "batch_size": 40, "order": "interleaved"}
    arm |= {"factor": 1.0, "peers": 3} | STATIC | {"online": {"rows": 30, "shift": "scaled"}}
    result, _ = run_arm(arm, multi(), data, data, quiet, means=PRIOR_16)
    ordered = topology.prepare(data, arm, multi())
    expected = online.walk(ordered, ordered["ends"], arm, PRIOR_16)
    assert result["online"] == expected.summary and result["online"]["latin"]["frozen_after"] == 2
    assert result["residual"] == geometry.residual(expected.rows, ordered["scripts"])
    static, _ = run_arm({k: v for k, v in arm.items() if k != "online"}, multi(), data, data, quiet, means=PRIOR_16)
    assert static["online"] is None and curves(static) != curves(result)
    again, _ = run_arm(arm, multi(), data, data, quiet, means=PRIOR_16)
    assert curves(again) == curves(result)  # the means depend on the rows alone, so the growth repeats


# S2 (`docs/plans/adaptive-centring.md`): means that follow the current rows, a deadband, centroids from an anchor.
NAMES = ["cyrillic", "latin"]
SORTED = np.stack([PRIOR["cyrillic"], PRIOR["latin"]])  # the prior's means in the scripts' sorted order


def counted() -> tuple[online.Frame, np.ndarray, np.ndarray]:
    data = rows()
    keys, x = online.keys_of(data, NAMES), data["x"].astype(np.float64)
    return online.Frame.start(SORTED).counted(x, keys), x, keys


def test_the_frame_counts_the_current_rows_by_script_and_a_retired_row_leaves_it_as_if_never_added() -> None:
    frame, x, keys = counted()
    assert frame.count.tolist() == [4.0, 12.0] and keys.tolist().count(2) == 2  # a row of none is counted nowhere
    np.testing.assert_allclose(frame.total[1], x[keys == 1].sum(axis=0))
    back, never = frame.counted(x[12:], keys[12:], -1), online.Frame.start(SORTED).counted(x[:12], keys[:12])
    assert back.count.tolist() == never.count.tolist()
    np.testing.assert_allclose(back.total, never.total, rtol=1e-9, atol=1e-12)
    np.testing.assert_allclose(frame.target(3.0)[1], (3 * SORTED[1] + x[keys == 1].sum(axis=0)) / 15)
    assert np.array_equal(online.Frame.start(SORTED).target(3.0), SORTED)  # no row: the prior


def test_the_radius_is_unit_rows_rms_distance_from_the_active_mean_and_needs_no_row() -> None:
    frame, x, keys = counted()
    held = x[keys == 1]
    assert frame.radii(0.0)[1] == pytest.approx(float(np.sqrt(np.mean(np.sum((held - SORTED[1]) ** 2, axis=1)))))
    empty = online.Frame.start(SORTED)
    np.testing.assert_allclose(empty.radii(1500.0), np.sqrt(1 - np.sum(SORTED**2, axis=1)))
    moved = dataclasses.replace(empty, active=SORTED[::-1].copy())  # a mean moved while the script has no row
    expected = np.sqrt(1 - 2 * np.sum(SORTED * SORTED[::-1], axis=1) + np.sum(SORTED**2, axis=1))
    np.testing.assert_allclose(moved.radii(1500.0), expected)
    assert np.all(np.isfinite(dataclasses.replace(empty, active=2 * SORTED).radii(0.0)))


def anchored(seed: int = 3, count: int = 12) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    centroids = unit(rng.normal(size=(count, 4)))
    shares = rng.dirichlet([1.0, 1.0], size=count).astype(np.float32)
    return centroids, shares, rng.uniform(0.5, 1.0, count)


def test_many_moves_equal_one_direct_move_because_each_keeps_the_concepts_anchor() -> None:
    centroids, shares, scales = anchored()
    steps = np.random.default_rng(4).normal(scale=0.01, size=(25, 2, 4))
    means = np.cumsum(np.vstack([SORTED[None], steps]), axis=0)  # 26 means, 25 moves
    carried, k = centroids, scales
    for old, new in zip(means[:-1], means[1:], strict=True):
        carried, k = online.move(carried, shares, k, old, new)
    direct, kd = online.move(centroids, shares, scales, means[0], means[-1])
    assert np.abs(carried - direct).max() <= 25e-6 and np.allclose(k, kd, rtol=1e-5)
    anchor = scales[:, None] * centroids + shares @ means[0]
    np.testing.assert_allclose(k[:, None] * carried + shares @ means[-1], anchor, atol=25e-6)


def test_a_concept_whose_anchor_meets_the_new_mean_keeps_its_centroid() -> None:
    centroid, shares, scale = (
        unit(np.array([[1.0, 0, 0, 0]])),
        np.array([[1.0, 0.0]], dtype=np.float32),
        np.array([0.1]),
    )
    new = SORTED + np.array([[0.1, 0, 0, 0], [0, 0, 0, 0]])  # v = k·c + (old - new) = 0
    moved, k = online.move(centroid, shares, scale, SORTED, new)
    assert np.array_equal(moved, centroid) and k[0] == online.TINY


def test_below_eps_nothing_moves_at_eps_every_concept_moves_once_and_a_replay_never_moves() -> None:
    frame, x, keys = counted()
    drift = float(np.linalg.norm(frame.target(10.0) - frame.active, axis=1).max())
    centroids, shares, scales = anchored(count=3)
    still = online.before(frame, centroids, shares, scales, 10.0, np.nextafter(drift, np.inf))
    assert still[0] is frame and still[1] is centroids and still[2] is scales and not still[3]
    moved = online.before(frame, centroids, shares, scales, 10.0, drift)
    assert moved[3] and moved[0].shifts == 1 and np.array_equal(moved[0].active, frame.target(10.0))
    expected = online.move(centroids, shares, scales, frame.active, frame.target(10.0))
    assert np.array_equal(moved[1], expected[0]) and np.array_equal(moved[2], expected[1])
    assert not online.before(frame, centroids, shares, scales, 10.0, drift, replay=True)[3]
    anew = online.before(frame, centroids, shares, scales, 10.0, drift, anew=True)  # `step`: k from the radii
    radii = shares.astype(np.float64) @ frame.radii(10.0)
    assert np.array_equal(anew[1], online.move(centroids, shares, radii, frame.active, frame.target(10.0))[0])


def test_rows_are_centred_on_the_active_means_as_a_static_arm_on_those_means() -> None:
    data = rows()
    keys = online.keys_of(data, NAMES)
    named = {"cyrillic": SORTED[0], "latin": SORTED[1], "global": np.zeros(4)}
    static = geometry.transform(data["x"], data["ends"], STATIC, None, data["groups"], named, data["scripts"])
    assert np.array_equal(online.centre(data["x"], keys, SORTED), static)


@pytest.mark.parametrize("members", [0, 1, 3, 24, 40])
def test_one_pull_moves_a_concepts_shares_at_the_engines_own_rate(members: int) -> None:
    store = engine.ConceptStore()
    store.append_concepts(np.array([[1.0, 0, 0, 0]], dtype=np.float32), np.array([members]), 0)
    store.update_concept_centroid(0, np.array([0, 1.0, 0, 0], dtype=np.float32), 0.05, 1)
    frame = online.Frame.start(SORTED)
    shares, _ = online.after(
        frame,
        10.0,
        np.array([[1.0, 0.0]], dtype=np.float32),
        np.ones(1),
        1,
        [(0, 1)],
        [],
        0.05,
        np.array([members]),
        np.ones(1),
        1,
    )
    assert shares[0, 1] / shares[0, 0] == pytest.approx(store.embeddings[0, 1] / store.embeddings[0, 0], rel=1e-5)
    assert shares.sum() == pytest.approx(1.0)


def test_a_minted_concepts_shares_follow_its_weights_evenly_where_they_sum_to_zero_and_set_its_scale() -> None:
    frame, _, _ = counted()
    minted = [(0, 1, 0.5), (0, 0, 0.25), (1, 2, 0.0), (1, 1, 0.0)]  # (concept, script key, weight); key 2: none
    shares, scales = online.after(
        frame,
        10.0,
        np.empty((0, 2), np.float32),
        np.empty(0),
        0,
        [],
        minted,
        0.05,
        np.empty(0, np.int64),
        np.empty(0),
        2,
    )
    np.testing.assert_allclose(shares, [[1 / 3, 2 / 3], [0.25, 0.75]], rtol=1e-6)
    np.testing.assert_allclose(scales, shares.astype(np.float64) @ frame.radii(10.0))


def test_a_cut_step_cuts_the_shares_and_an_untouched_concept_keeps_its_own() -> None:
    frame, _, _ = counted()
    start = np.array([[1.0, 0.0], [0.5, 0.5]], dtype=np.float32)
    whole, _ = online.after(frame, 10.0, start, np.ones(2), 2, [(0, 1)], [], 0.05, np.array([0, 4]), np.ones(2), 2)
    cut, scales = online.after(
        frame, 10.0, start, np.full(2, 0.7), 2, [(0, 1)], [], 0.05, np.array([0, 4]), np.array([0.25, 1.0]), 2
    )
    np.testing.assert_allclose(cut[0], start[0] + 0.25 * (whole[0] - start[0]), rtol=1e-6)
    assert np.array_equal(cut[1], start[1]) and scales[1] == 0.7  # not pulled, not minted: untouched


def test_the_pulls_replayed_through_the_engine_give_its_centroids_and_its_cut() -> None:
    """A growth whose trust region cuts: each batch's pulls (the acts on concepts the batch found), replayed on a copy
    of its starting store, give the store's centroids bit for bit, and `t` is the cut."""
    data = toy()
    cfg = dataclasses.replace(config(PARITY, {}, 1.0, 3, 42, NONE), max_centroid_step=0.02)
    store, start, cut = engine.ConceptStore(), 0, 0
    for batch, end in enumerate(data["ends"].tolist()):
        size, centroids, counts = len(store.chunk_counts), store.embeddings.copy(), store.chunk_counts.copy()
        acts, stats = engine.run_batch(store, data["x"][start:end], list(range(start, end)), cfg, batch)
        pulls = [(a["concept_id"], data["x"][a["chunk_id"]]) for a in acts if a["concept_id"] < size]
        t, replayed = online.trust(cfg, centroids, counts, pulls, batch)
        assert not size or np.array_equal(replayed, store.embeddings[:size])  # an empty store has no width
        assert np.count_nonzero(t < 1) == stats.get("clamped", 0)
        free = engine.ConceptStore()  # the same pulls without the trust region: a cut step is the region's radius
        free.embeddings, free.chunk_counts = centroids.copy(), counts.copy()
        free.last_updated_batch = np.zeros(size, dtype=np.int64)
        for concept, row in pulls:
            free.update_concept_centroid(concept, row, cfg.centroid_alpha, batch)
        steps = np.linalg.norm(free.embeddings.astype(np.float64) - centroids, axis=1) if size else np.zeros(0)
        np.testing.assert_allclose((t * steps)[t < 1], cfg.max_centroid_step, rtol=1e-9)
        cut += stats.get("clamped", 0)
        start = end
    assert cut > 0
