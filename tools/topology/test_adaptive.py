"""Adaptive centring's harness on a synthetic stream: three waves of two topics in two scripts, forked into the last
wave and into a retirement then the last wave."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import adaptive
import geometry
import numpy as np
import pytest
import topology
from geometry import unit
from ig_common import centring
from ig_graph.snapshot import GraphSnapshot
from test_topology import NONE, PARITY

NAMES = ["cyrillic", "latin"]
DOCUMENT = 10  # rows a document
TOPICS = [f"t0{i}" for i in range(1, 7)]
DESIGN: dict[str, Any] = json.loads((Path(__file__).parent / "design-adaptive.json").read_text(encoding="utf-8"))


def toy_export() -> dict[str, Any]:
    """Six topics, two a wave, each with two documents of ten rows in English and two in Ukrainian; a row is its
    script's direction, its topic's and noise; batches of 40 rows, so a wave ends on a batch."""
    rng = np.random.default_rng(5)
    titles: list[str] = []
    rows: list[np.ndarray] = []
    scripts: list[str] = []
    for topic in TOPICS:
        for _ in range(2):
            for language, axis in (("en", 0), ("uk", 1)):
                titles.append(f"{len(titles) + 1:03d}-{topic}-{language}")
                center = 3 * np.eye(16)[axis] + 2 * np.eye(16)[2 + TOPICS.index(topic)]
                rows.append(center + rng.normal(size=(DOCUMENT, 16)))
                scripts += [("LATIN", "CYRILLIC")[axis]] * DOCUMENT
    x = unit(np.vstack(rows))
    documents = np.repeat(np.arange(len(titles)), DOCUMENT)
    groups = np.array([t[-2:] for t in titles])[documents]
    ends = np.arange(40, len(x) + 1, 40)
    found = {"x": x, "ends": ends, "documents": documents, "titles": np.array(titles), "scripts": np.array(scripts)}
    return found | {"groups": groups}


def toy_design() -> dict[str, Any]:
    design, pattern = DESIGN, DESIGN["labels"]["mg"]
    return design | {
        "seeds": [42, 7],
        "new_seeds": [],
        "detections": [42, 7],
        "labels": {"toy": pattern},
        "sets": {"all": {"corpus": "toy"}, "two": {"corpus": "toy", "topics": TOPICS[:2]}},
        "streams": {
            "two-interleaved": {"set": "two", "order": "interleaved", "batch_size": 20},
            "mg": {"set": "all", "tails": ["plain", "retired"]},
            "mgf": {"set": "all", "tails": ["retired"], "prior": "w1"},
        },
        "waves": {"w1": TOPICS[:2], "w2": TOPICS[2:4], "w3": TOPICS[4:]},
        "reuse": {},
        "rule": design["rule"] | {"grouping": design["rule"]["grouping"] | {"l2_range": {"two": [1, 10]}}},
        "stage0": design["stage0"] | {"rows": 40, "moves": 1, "carry_moves": 1},
        "cascade": design["cascade"]
        | {
            "n0": [20, 50],
            "eps": [0.02, 0.05],
            "path": design["cascade"]["path"] | {"n0": 50, "eps": [0.05, 0.02], "moves": 2},
        },
    }


@pytest.fixture
def toy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path, Path]:
    return toyed(tmp_path, monkeypatch)


def toyed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path, Path]:
    """The toy export in a results folder, the design file beside it; the prior is the scripts' directions at half
    length, the engine the parity profile's (a toy of 16 dimensions)."""
    np.savez(tmp_path / "toy-qwen3.npz", **toy_export())
    prior = np.zeros((2, 16))
    prior[0, 1] = prior[1, 0] = 0.5  # cyrillic, latin
    monkeypatch.setattr(adaptive, "prior_of", lambda design: (NAMES, prior.copy()))
    monkeypatch.setattr(adaptive, "config", lambda design, seed: topology.config(PARITY, {}, 1.0, 3, seed, NONE))
    design = toy_design()
    path = tmp_path / "design.json"
    path.write_text(json.dumps(design), encoding="utf-8")
    return design, path, tmp_path


def state(directory: Path, stem: str) -> dict[str, np.ndarray]:
    with np.load(directory / f"{stem}.state.npz") as saved:
        return dict(saved)


def test_profile_through_the_loop_grows_as_the_static_arm(toy: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = toy
    found = adaptive.grow(design, path, directory, "profile@two-interleaved", 42)
    data = topology.prepare(topology.load(directory, "toy-qwen3"), design["streams"]["two-interleaved"], design)
    means = dict(zip(NAMES, adaptive.prior_of(design)[1], strict=True))
    means["global"] = np.mean(list(means.values()), axis=0)
    arm = {"centre": "static", "by": "script"}
    x = geometry.transform(data["x"], data["ends"], arm, None, data["groups"], means, data["scripts"])
    static = topology.grow(x, data["ends"], adaptive.config(design, 42)).final
    saved = state(directory, "profile@two-interleaved.42.final")
    assert all(np.array_equal(saved[key], getattr(static, key)) for key in topology.SAVED)
    assert found["marks"].keys() == {"final"} and found["carry"] is None  # a static form carries nothing
    assert len(found["marks"]["final"]["panels"]) == 2 and found["marks"]["final"]["recount"]


def test_a_retirement_leaves_the_rows_memberships_and_the_concepts_shares_and_the_statistics_recount(
    toy: tuple[dict[str, Any], Path, Path],
) -> None:
    design, path, directory = toy
    found = adaptive.grow(design, path, directory, "adaptive-50-0.05@mg", 42)
    assert found["fork"] is True and set(found["marks"]) == {"w1", "w2", "w3", "r", "w3r"}
    stream = adaptive.stream_of(design, directory, "mg")
    gone = np.flatnonzero(stream.current("w2") & ~stream.current("r"))
    assert len(gone) == 2 * 2 * DOCUMENT  # one of the two documents of each first-wave topic in each language
    before, after = state(directory, "adaptive-50-0.05@mg.42.w2"), state(directory, "adaptive-50-0.05@mg.42.r")
    assert not np.isin(after["act_chunk"], gone).any() and np.isin(before["act_chunk"], gone).any()
    assert after["chunk_counts"].sum() < before["chunk_counts"].sum()
    assert np.array_equal(after["shares"], before["shares"])  # and the scales, unless the retirement moved the means
    assert np.array_equal(after["scales"], before["scales"]) or after["shifts"] > before["shifts"]
    keys = stream.keys[stream.current("w3r")]
    assert np.array_equal(state(directory, "adaptive-50-0.05@mg.42.w3r")["count"], np.bincount(keys, minlength=2))
    assert all(m["recount"] and m["tracking"] for m in found["marks"].values())
    counted = centring.Frame.start(stream.prior).counted(stream.data["x"], stream.keys)  # the retired rows still in it
    assert not adaptive.recounted(counted, stream, stream.current("w3r"), design["rule"])
    assert found["marks"]["w3"]["shifts"] > 0 and all(c["holds"] and c["moves"] for c in found["carry"].values())


def test_a_cold_batch_mints_its_concepts_with_their_activations_shares_of_the_scripts(
    toy: tuple[dict[str, Any], Path, Path],
) -> None:
    design, _, directory = toy
    stream = adaptive.stream_of(design, directory, "mg")
    state = adaptive.State.start(stream.prior)
    adaptive.step(
        state, stream, adaptive.form_of("adaptive-50-0.05"), stream.segments[0].events[0], adaptive.config(design, 42)
    )
    weights = np.zeros(state.shares.shape)
    for a in state.acts:
        weights[a["concept_id"], stream.keys[a["chunk_id"]]] += a["weight"]
    assert len(state.shares) > 1 and state.shares.shape == (len(state.store.chunk_counts), len(NAMES))
    np.testing.assert_allclose(state.shares, weights / weights.sum(axis=1, keepdims=True), rtol=1e-6)
    static = adaptive.State.start(stream.prior)
    adaptive.step(
        static, stream, adaptive.form_of("profile"), stream.segments[0].events[0], adaptive.config(design, 42)
    )
    assert static.acts and not static.shares.size and not static.scales.size  # a static form keeps none, as S2.1 saved


def test_own_and_regrown_grow_the_current_rows_on_their_own_means_or_the_target(
    toy: tuple[dict[str, Any], Path, Path],
) -> None:
    design, path, directory = toy
    stream = adaptive.stream_of(design, directory, "mg")
    own = adaptive.grow(design, path, directory, "own@mg", 42)
    regrown = adaptive.grow(design, path, directory, "regrown-50@mg", 42)
    assert set(own["marks"]) == {"w3", "w3r"} and set(regrown["marks"]) == {"w3"}
    for mark in ("w3", "w3r"):
        held = np.flatnonzero(stream.current(mark))
        saved = state(directory, f"own@mg.42.{mark}")
        np.testing.assert_allclose(
            saved["active"], adaptive.own_means(stream.data["x"], stream.keys, held, stream.prior)
        )
        assert np.isin(saved["act_chunk"], held).all()
    target = centring.Frame.start(stream.prior).counted(stream.data["x"], stream.keys).target(50.0)
    np.testing.assert_allclose(state(directory, "regrown-50@mg.42.w3")["active"], target)


def test_the_foreign_prior_is_the_first_waves_own_means(toy: tuple[dict[str, Any], Path, Path]) -> None:
    design, _, directory = toy
    plain, foreign = (adaptive.stream_of(design, directory, name) for name in ("mg", "mgf"))
    first = np.flatnonzero(plain.current("w1"))
    np.testing.assert_allclose(foreign.prior, adaptive.own_means(plain.data["x"], plain.keys, first, plain.prior))
    assert foreign.finals == ["w3r"] and foreign.cells == ["w1", "w2", "w3r"]


def test_the_view_leaves_out_concepts_without_a_member_and_their_pairs() -> None:
    graph = GraphSnapshot(
        np.eye(3, dtype=np.float32),
        np.array([0, 1, 2]),
        np.array([0, 2, 2]),
        np.ones(3, np.float32),
        *[np.empty(0)] * 3,
    )
    shown, pairs = adaptive.view(graph, [(0, 1, 0.5), (0, 2, 0.4), (1, 2, 0.3)])
    assert np.array_equal(shown.centroids, np.eye(3, dtype=np.float32)[[0, 2]])
    assert shown.act_concept.tolist() == [0, 1, 1] and pairs == [(0, 1, 0.4)]
    x = np.array([[2.0, 0, 0], [0, 0, 1], [0, 1, 1]])  # the members' means: along the first, (0, 1, 2)/√5
    assert adaptive.alignment(shown, x) == pytest.approx((1 + 2 / np.sqrt(5)) / 2)


def test_the_tolerance_is_the_null_of_the_median_difference_over_the_seeds_pairings() -> None:
    assert len(adaptive.derangements(5)) == 44 and len(adaptive.derangements(3)) == 2
    assert adaptive.tolerance([0.5, 0.5, 0.5], 0.02, 0.95) == 0.02  # no spread: the floor
    values = [0.1, 0.2, 0.4]  # the two pairings' medians of the differences: 0.1 and -0.1
    assert adaptive.tolerance(values, 0.02, 0.95) == pytest.approx(0.1)
    assert adaptive.tolerance([0.3], 0.05, 0.95) == 0.05  # one seed has no pairing
    five = [0.0, 0.1, 0.2, 0.3, 0.6]  # 44 pairings: the quantile, linear between the ordered values
    assert adaptive.tolerance(five, 0.0, 0.95) == pytest.approx(0.2) and adaptive.tolerance(five, 0.0, 0.5) < 0.2


def point(**changes: float) -> dict[str, Any]:
    healthy = {"concepts": 100, "ami_topic_l1": 0.5, "ami_language_l1": 0.1, "ami_topic_l2": 0.5}
    healthy |= {"ami_language_l2": 0.1, "communities_l2": 10, "giant_share": 0.9, "isolated_share": 0.05}
    healthy |= {"top10_share": 0.2, "single_member_share": 0.05, "latent_isolated_share": 0.05, "l1_l2_ratio": 2.0}
    healthy |= {"l2_largest_share": 0.3}
    return healthy | changes


def test_readiness_is_read_seed_by_seed_in_the_parts_the_base_passes_at_most_of_its_seeds() -> None:
    rule = DESIGN["rule"]
    bases = [point(), point(), point(single_member_share=0.02)]
    one = adaptive.ready([point(giant_share=0.5), point(), point()], bases, None, rule, "cal")
    two = adaptive.ready([point(giant_share=0.5), point(giant_share=0.5), point()], bases, None, rule, "cal")
    assert one["ready"] and one["core"] and not two["ready"] and not two["core"]  # a floor missed at two seeds of three
    failing = [point(ami_language_l1=0.4)] * 2 + [point()]  # the base not by topic at most of its seeds
    assert "grouping.l1" not in adaptive.ready(bases, failing, None, rule, "cal")["parts"]
    merged = [point(single_member_share=0.12)] * 3  # above the base's bound, within the healthy level
    assert adaptive.ready(merged, bases, None, rule, "cal")["parts"]["holds.single_member_share"]
    lower, owns = [point(giant_share=0.75)] * 3, [point(giant_share=0.7)] * 3  # below the base's bound, within own's
    assert not adaptive.ready(lower, bases, None, rule, "cal")["parts"]["holds.giant_share"]
    assert adaptive.ready(lower, bases, owns, rule, "cal")["parts"]["holds.giant_share"]


def test_a_cell_holds_each_rule_on_its_own_side_within_its_tolerance() -> None:
    """Rules 2 to 6 at a final mark of the thin wave stream: each the median paired difference from `profile`, on its
    own side of the tolerance (here the floor: the base's seeds agree)."""
    design: dict[str, Any] = toy_design() | {"own": {}}
    design["cascade"] = design["cascade"] | {"thin": "mg"}

    def arm(alignment: float = 0.9, recount: bool = True, **changes: float) -> dict[int, dict[str, Any]]:
        shown = {"median": point(**{"language_purity_l2": 0.5} | changes), "alignment": alignment, "topics": 6}
        shown["recount"] = recount
        return {s: {"finals": ["w3"], "carry": {"w3": {"holds": True}}, "marks": {"w3": shown}} for s in range(3)}

    def cell(**changes: Any) -> dict[str, Any]:
        found = {"profile@mg": arm(), "adaptive-1500-0.015@mg": arm(**changes)}
        return adaptive.cell(design, found, "adaptive-1500-0.015@mg", "w3", [0, 1, 2])

    assert cell()["core"] and set(cell()["rules"]) == {"ready", "topic", "share", "aligned", "purity", "balance"} | {
        "recount",
        "carry",
    }
    for changes, missed in (
        ({}, []),
        ({"ami_topic_l2": 0.49}, []),  # within the floor
        ({"ami_topic_l2": 0.47, "ami_language_l2": 0.07}, ["topic"]),  # topic less language as it was
        ({"l2_largest_share": 0.36}, ["share"]),
        ({"l2_largest_share": 0.2}, []),
        ({"alignment": 0.885}, ["aligned"]),
        ({"language_purity_l2": 0.53}, ["purity"]),
        ({"ami_language_l2": 0.13}, ["balance"]),
    ):
        assert [rule for rule, ok in cell(**changes)["rules"].items() if not ok] == missed, changes
    for changes, read, number in (  # each rule's median paired difference and its tolerance, kept beside the rule
        ({"ami_topic_l2": 0.47, "ami_language_l2": 0.07}, "topic_l2", (-0.03, 0.02)),
        ({"l2_largest_share": 0.36}, "share", (0.06, 0.05)),
        ({"alignment": 0.885}, "aligned", (-0.015, 0.01)),
        ({"language_purity_l2": 0.53}, "purity", (0.03, 0.02)),
        ({"ami_language_l2": 0.13}, "balance", (-0.03, 0.02)),
    ):
        assert cell(**changes)["reads"][read] == pytest.approx(number), changes
    assert not cell(recount=False)["core"] and not cell(communities_l2=20)["core"]  # level 2's range: [2, 12]
    cells = {
        "cal/final": {"core": False, "rules": {"topic": False}},
        "mg/w3": {"core": True, "rules": {"share": False}},
    }
    assert adaptive.broken(cells, "mg") and not adaptive.broken(cells, "cal")
    assert adaptive.missed(cells, ["topic", "share", "carry"]) == 2 and adaptive.missed(cells, ["carry"]) == 0


def results(values: dict[str, list[float]], marker: str = "ami_topic_l2") -> adaptive.Found:
    """Arms on the stream `mg` at the mark `w3`, one value of `marker` a seed (the rest healthy)."""
    return {
        arm: {
            seed: {"marks": {"w3": {"median": point(**{marker: v}), "alignment": 0.9}}} for seed, v in enumerate(seen)
        }
        for arm, seen in values.items()
    }


def test_a_form_gains_on_a_level_the_ceiling_judges() -> None:
    design = toy_design()
    found = results({"form@mg": [0.6, 0.62, 0.61], "profile@mg": [0.5, 0.5, 0.5], "own@mg": [0.65, 0.66, 0.64]})
    gained = adaptive.gain(design, found, "form@mg", "w3", [0, 1, 2])
    assert gained["gains"] and gained["levels"]["l2"]["judges"] and not gained["levels"]["l1"]["judges"]
    assert gained["weakest"] == {"share": pytest.approx(0.11 / 0.15, abs=1e-4), "slack": pytest.approx(0.02 / 0.15)}
    flat = results({"form@mg": [0.6] * 3, "profile@mg": [0.5] * 3, "own@mg": [0.52] * 3})
    assert adaptive.gain(design, flat, "form@mg", "w3", [0, 1, 2])["gains"] is None  # no level judges
    seeds = [0, 1, 2, 3, 4]  # below the tolerance, above half the ceiling: above zero at every seed but one at most
    once = results({"form@mg": [0.518] * 4 + [0.49], "profile@mg": [0.5] * 5, "own@mg": [0.535] * 5})
    twice = results({"form@mg": [0.518] * 3 + [0.49] * 2, "profile@mg": [0.5] * 5, "own@mg": [0.535] * 5})
    assert adaptive.gain(design, once, "form@mg", "w3", seeds)["gains"] is True
    assert adaptive.gain(design, twice, "form@mg", "w3", seeds)["gains"] is False
    for fall, gains in ((0.1, True), (0.02, False)):  # no level gains: the largest share lower beyond its tolerance
        flat = results({"form@mg": [0.5] * 3, "profile@mg": [0.5] * 3, "own@mg": [0.6] * 3})
        for seen in flat["form@mg"].values():
            seen["marks"]["w3"]["median"][adaptive.SHARE] -= fall
        assert adaptive.gain(design, flat, "form@mg", "w3", [0, 1, 2])["gains"] is gains
    both = results({"form@mg": [0.6] * 3, "profile@mg": [0.5] * 3, "own@mg": [0.7] * 3})  # level 2: half the ceiling
    for arm, value in (("form@mg", 0.58), ("profile@mg", 0.5), ("own@mg", 0.6)):  # level 1: 0.8 of it
        for seen in both[arm].values():
            seen["marks"]["w3"]["median"]["ami_topic_l1"] = value
    assert adaptive.gain(design, both, "form@mg", "w3", [0, 1, 2])["weakest"]["share"] == pytest.approx(0.8)


def test_the_verdict_is_one_of_three_as_the_plan_partitions_them() -> None:
    assert adaptive.outcome(True, True, [True, None]) == "build"
    assert adaptive.outcome(True, True, [True, False]) == "review"  # rule 7 missed on the other stream
    assert adaptive.outcome(True, False, [True, True]) == "review"  # a cell missed elsewhere
    assert adaptive.outcome(True, True, [None, None]) == "review"  # no stream can show a gain
    assert adaptive.outcome(True, True, [False, None]) == "leave"  # a stream judges and no gain
    assert adaptive.outcome(False, True, [True, True]) == "leave"  # the core broken outside the oracle


def test_stage_a_sends_the_grids_careful_and_adaptive_ends_on_a_tie() -> None:
    grid = [f"adaptive-{n0}-{eps}" for n0 in (1500, 3000) for eps in (0.015, 0.025)]
    assert adaptive.picks(grid, dict.fromkeys(grid, 0)) == ["adaptive-3000-0.025", "adaptive-1500-0.015"]
    count = dict.fromkeys(grid, 1) | {"adaptive-1500-0.025": 0}
    assert adaptive.picks(grid, count) == ["adaptive-1500-0.025", "adaptive-1500-0.015"]
    assert adaptive.picks(grid[:1], count) == grid[:1] and adaptive.picks([], count) == []
    crossed = ["adaptive-3000-0.015", "adaptive-1500-0.025", "adaptive-3000-0.025"]  # N0 and eps disagree
    assert adaptive.picks(crossed[:2], dict.fromkeys(grid, 0)) == crossed[1::-1]
    assert adaptive.picks(crossed, dict.fromkeys(grid, 0)) == ["adaptive-3000-0.025", "adaptive-1500-0.025"]


def test_the_finalist_takes_the_larger_share_beyond_its_slack_else_the_careful_end() -> None:
    forms, count = ["adaptive-1500-0.015", "adaptive-3000-0.025"], {"adaptive-1500-0.015": 0, "adaptive-3000-0.025": 0}
    near: dict[str, dict[str, float] | None] = {"adaptive-1500-0.015": {"share": 0.6, "slack": 0.1}}
    near["adaptive-3000-0.025"] = {"share": 0.55, "slack": 0.1}
    assert adaptive.finalist(forms, count, near) == "adaptive-3000-0.025"  # within the slack: the larger eps
    apart = near | {"adaptive-3000-0.025": {"share": 0.4, "slack": 0.1}}
    assert adaptive.finalist(forms, count, apart) == "adaptive-1500-0.015"
    assert adaptive.finalist(forms, count | {"adaptive-1500-0.015": 1}, apart) == "adaptive-3000-0.025"
    assert adaptive.finalist(forms, count, dict.fromkeys(forms)) == "adaptive-3000-0.025"  # no judging stream


def test_stage_0_counts_the_moves_and_the_rows_and_writes_the_retirement(
    toy: tuple[dict[str, Any], Path, Path],
) -> None:
    design, _, directory = toy
    found = adaptive.stage0(design, directory)
    assert found["ok"], found["failed"]
    mg, path = adaptive.stream_of(design, directory, "mg"), design["cascade"]["path"]
    moves = {e: sum(adaptive.walk(mg, path["n0"], e)[m]["moves"] for m in ("w1", "w2", "w3")) for e in path["eps"]}
    assert min(moves.values()) >= path["moves"] and found["path_eps"] == max(path["eps"])  # both move: the larger
    titles = json.loads((directory / "retired.json").read_text(encoding="utf-8"))
    assert len(titles) == 4 and {t[4:7] for t in titles} == {"t01", "t02"}  # one of two documents a topic and language
    mg = found["streams"]["mg"]
    assert mg["rows"]["w1/LATIN/en"] == 40 and set(mg["ami"]) == {"w1", "w2", "w3", "w3r", "r"}
    strict = design | {"stage0": design["stage0"] | {"rows": 400}}
    assert any("holds 40" in failure for failure in adaptive.stage0(strict, directory)["failed"])
    # the carry's demand asks no more moves than the batches after the first wave: met by a move at every one
    many = design | {"stage0": design["stage0"] | {"carry_moves": 1000}}
    assert adaptive.stage0(many, directory)["ok"]
    still = design | {"rule": design["rule"] | {"carry": design["rule"]["carry"] | {"eps": 10.0}}}
    failed = adaptive.stage0(still | {"stage0": many["stage0"]}, directory)["failed"]
    carried = sorted(f.split(": ", 1)[1] for f in failed if "moves after the first wave" in f)
    # two batches each in w2 and w3, and the retirement's: 4 to w3 and 5 to w3r, for each of the two N0
    assert carried == [
        f"fewer than {n} moves after the first wave to {final}"
        for n, final in ((4, "w3"), (5, "w3r"))
        for _ in range(2)
    ]


def test_stage_0_and_the_decision_record_their_provenance(
    toy: tuple[dict[str, Any], Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, path, directory = toy
    for command in ("stage0", "decide"):
        monkeypatch.setattr("sys.argv", ["adaptive.py", command, str(path), str(directory)])
        assert adaptive.main() == 0
        written = json.loads((directory / f"{command}.json").read_text(encoding="utf-8"))
        assert written["provenance"]["design_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest(), command


def test_the_cascade_asks_for_its_arms_stage_by_stage_and_ends_in_one_verdict(
    toy: tuple[dict[str, Any], Path, Path],
) -> None:
    """Stage 0, then each stage's arm seeds as `need` lists them, the controls with a reused graph among them, until
    the verdict."""
    design, path, directory = toy
    for seed, stem in ((42, "saved"), (7, "saved.7")):  # an earlier round's graphs, a seed each
        adaptive.grow(design, path, directory, "profile@two-interleaved", seed)
        with np.load(directory / f"profile@two-interleaved.{seed}.final.state.npz") as grown:
            np.savez(directory / f"{stem}.snapshot.npz", **{key: grown[key] for key in topology.SAVED})
        for name in (f"profile@two-interleaved.{seed}.json", f"profile@two-interleaved.{seed}.final.state.npz"):
            (directory / name).unlink()
    sha = hashlib.sha256((directory / "toy-qwen3.npz").read_bytes()).hexdigest()
    design |= {"new_seeds": [1], "reuse": {"profile@two-interleaved": "saved"}}
    design["cascade"] = design["cascade"] | {"A": ["two-interleaved"], "oracle": "none", "thin": "two-interleaved"}
    design["controls"] = {
        "exports": {"toy-qwen3": sha},
        "regrow": {"ctl.profile@two-interleaved": "saved"},
        "repeat": {"rep.adaptive-20-0.05@two-interleaved": "adaptive-20-0.05@two-interleaved"},
    }
    (directory / "stage0.json").write_text(json.dumps(adaptive.stage0(design, directory)), encoding="utf-8")
    stages = []
    while (found := adaptive.decide(design, directory))["need"]:
        stages.append(found["stage"])
        for arm, seed in found["need"]:
            adaptive.grow(design, path, directory, arm, seed)
    assert stages == ["A", "B1", "B2"] and found["stage"] == "verdict", found.get("controls")
    assert found["controls"]["passed"] and found["outcome"] in ("build", "review", "leave")
    assert found["finalist"] in found["stage_a"]["picks"] and len(found["stage_a"]["picks"]) == 2
    assert json.loads((directory / "profile@two-interleaved.42.json").read_text(encoding="utf-8"))["reused"] == "saved"
    cells = found["verdict"]["cells"]
    assert {"purity", "balance", "carry", "recount", "aligned"} <= set(cells["two-interleaved/final"]["rules"])
    assert set(cells) == {"two-interleaved/final", "mg/w1", "mg/w2", "mg/w3", "mg/w3r", "mgf/w1", "mgf/w2", "mgf/w3r"}
    for exports in ({"toy-qwen3": "0" * 64}, {}):  # a hash that differs; a set without one
        design["controls"] = design["controls"] | {"exports": exports}
        assert adaptive.decide(design, directory)["stage"] == "controls"
