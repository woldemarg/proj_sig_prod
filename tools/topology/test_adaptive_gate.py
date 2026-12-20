"""S2.3's live gate on the toy stream: the stack's retirement read beside its export, a step held to the harness's
mark bit for bit, the live reads, and the replay's readings held to the finalist's seed range."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import adaptive
import adaptive_gate
import gate
import numpy as np
import pytest
import topology
from ig_analytics import detect
from ig_common import centring
from test_adaptive import toyed

ARM, SEED = "adaptive-50-0.05", 42
STEPS = {"wave-1": "w1", "wave-2": "w2", "retirement": "r", "wave-3": "w3r"}


def gated(design: dict[str, Any]) -> dict[str, Any]:
    """The toy design with the gate's section: the live export `toylive`, grown as the stream of that name."""
    gate = {"arm": ARM, "seed": SEED, "seeds": [SEED], "base": "mg", "live": "toylive", "steps": STEPS}
    return design | {"gate": gate | {"readings": {"ami_topic_l1": "topic", "l2_largest_share": "share"}}}


def drawn(design: dict[str, Any], directory: Path) -> tuple[int, np.ndarray]:
    """The second wave's end row and the harness's draw on the toy."""
    stream = adaptive.stream_of(design, directory, "mg")
    return adaptive.wave_ends(stream.data, design["waves"])["w2"], adaptive.retired(stream.data, design)


def companion(directory: Path, bound: int, gone: np.ndarray, seq: int | None = None) -> None:
    """Each row's add batch (a seq from 1, the third wave's one later for the retirement's own) and retire batch."""
    data = topology.load(directory, "toy-qwen3")
    seqs = np.searchsorted(data["ends"], np.arange(len(data["x"])), side="right") + 1
    seqs[bound:] += 1
    retiring = np.full(len(seqs), -1)
    retiring[gone] = seqs[bound - 1] + 1 if seq is None else seq
    np.savez(directory / "toylive-qwen3.retiring.npz", seqs=seqs, retiring=retiring)


def snapshot_of(
    design: dict[str, Any], state: dict[str, np.ndarray], panel: dict[str, Any], prior: np.ndarray, seed: int
) -> dict[str, Any]:
    """A step as the stack would read it, were it the harness's mark: its arrays and its served run's replay."""
    frame = centring.Frame(prior, state["count"], state["total"], state["active"], int(state["shifts"]))
    n0 = adaptive.form_of(ARM).n0
    weight = max(n0 / (n0 + n) for n in frame.count.tolist())
    latent = {"centring_shift_count": frame.shifts, "centring_pending_drift": frame.drift(n0)}
    latent["centring_prior_weight"] = weight
    report = [{"layer": "latent", "marker": marker, "value": value} for marker, value in latent.items()]
    factors = detect.scaled(adaptive.analytics_of(design), panel["concepts"])[:2]
    report += [
        {"layer": "supergraph", "marker": f"resolution_factor_l{level}", "value": factor}
        for level, factor in zip((1, 2), factors, strict=True)
    ]
    replay = {key: panel[gate.RUN[key]] for key in adaptive_gate.MARKERS}
    stack = {"graph": {key: panel[key] for key in gate.GRAPH}, "replay": replay, "report": report}
    stack["run"] = {"seed": seed}  # the served run's analytics seed
    return {
        "prior": prior,
        "count": frame.count,
        "total": frame.total,
        "active": frame.active,
        "shifts": frame.shifts,
        "centroids": state["centroids"],
        "counts": state["chunk_counts"],
        "shares": state["shares"],
        "scales": state["scales"],
        "rows": state["act_chunk"],
        "ordinals": state["act_concept"],
        "activation": state["act_weight"].astype(np.float64),
        "stack": stack,
        "passports": {"checked": 1, "differ": []},
    }


def written(directory: Path, design: dict[str, Any], arm: str, seed: int = SEED) -> None:
    """Each step's snapshot from the harness's states of `arm`, the stack equal to it, detected at `seed`; a step's
    batch is its number, a membership is assigned at the step it first shows, and a concept is stamped at a step where
    it gains or loses one, as the growth job stamps a pull, a mint and a retirement."""
    grown = json.loads((directory / f"{arm}.{SEED}.json").read_text(encoding="utf-8"))
    panel = design["detections"].index(seed)
    prior = adaptive.stream_of(design, directory, "mg").prior
    held: set[tuple[int, int]] = set()
    assigned: dict[tuple[int, int], int] = {}
    updated = np.zeros(0, dtype=np.int64)
    for applied, (step, mark) in enumerate(STEPS.items(), start=1):
        with np.load(directory / f"{arm}.{SEED}.{mark}.state.npz") as saved:
            state = dict(saved)
        pairs = list(zip(state["act_chunk"].tolist(), state["act_concept"].tolist(), strict=True))
        assigned |= {pair: applied for pair in pairs if pair not in held}
        touched = [concept for _, concept in held.symmetric_difference(pairs)]
        updated = np.r_[updated, np.zeros(len(state["chunk_counts"]) - len(updated), dtype=np.int64)]
        updated[touched] = applied
        found = snapshot_of(design, state, grown["marks"][mark]["panels"][panel], prior, seed)
        found |= {"applied": applied, "updated": updated.copy(), "assigned": np.array([assigned[p] for p in pairs])}
        adaptive_gate.save(found, directory, step)
        held = set(pairs)


@pytest.fixture
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path, Path]:
    """The toy as both exports, the live one retired by the harness's draw after wave 2, its steps' snapshots taken
    from the harness's arm, and the draw's titles."""
    design, path, directory = toyed(tmp_path, monkeypatch)
    design = gated(design)
    path.write_text(json.dumps(design), encoding="utf-8")
    data: dict[str, Any] = topology.load(directory, "toy-qwen3")
    data["hashes"] = np.array([f"h{row}" for row in range(len(data["x"]))])  # as an export has them
    for name in ("toy", "toylive"):
        np.savez(directory / f"{name}-qwen3.npz", **data)
    bound, gone = drawn(design, directory)
    companion(directory, bound, gone)
    titles = data["titles"][np.unique(data["documents"][gone])]
    (directory / "retired.json").write_text(json.dumps(titles.tolist()), encoding="utf-8")
    adaptive.grow(design, path, directory, f"{ARM}@mg", SEED)
    written(directory, design, f"{ARM}@mg")
    return design, path, directory


def test_the_stack_s_retirement_is_read_beside_its_export(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, _, directory = live
    companion(directory, drawn(design, directory)[0], np.array([0, 1, 2]))
    stream = adaptive.stream_of(adaptive_gate.live_of(design), directory, "toylive")
    [gone] = [rows for s in stream.segments for kind, rows in s.events if kind == "retire"]
    assert gone.tolist() == [0, 1, 2] and [s.mark for s in stream.segments] == ["w1", "w2", "r", "w3r"]


def test_the_draw_s_titles_are_its_documents(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, _, directory = live
    titles = adaptive_gate.draw(design, directory)
    assert titles == json.loads((directory / "retired.json").read_text(encoding="utf-8"))
    assert len(titles) == 2 * 2  # one of the two documents of each first-wave topic in each language


def test_a_stack_equal_to_the_harness_passes_without_a_replay(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = live
    found = adaptive_gate.control(design, path, directory, directory)
    exports = found["exports"]
    assert exports["equal"] and exports["draw"] and exports["placed"] and exports["titles"]
    assert all(exports["rows"].values()) and exports["vectors"]["largest"] == 0
    assert found["reference"] == f"{ARM}@mg" and found["readings"] is None
    assert all(all(checks.values()) for checks in found["steps"].values()) and found["passed"]
    assert not (directory / f"{ARM}@toylive.{SEED}.json").exists()


@pytest.mark.parametrize(
    ("step", "key", "check"),
    [
        ("wave-2", "total", "frame"),
        ("retirement", "centroids", "concepts"),
        ("wave-3", "shares", "anchors"),
        ("wave-1", "activation", "members"),
    ],
)
def test_one_bit_off_in_a_step_fails_its_check(
    live: tuple[dict[str, Any], Path, Path], step: str, key: str, check: str
) -> None:
    design, path, directory = live
    found = adaptive_gate.loaded(directory, step)
    at = 0  # a centroid's flipped where its concept was stamped, so no live read sees it move unstamped
    if key == "centroids":
        at = int(np.flatnonzero(found["updated"] == found["applied"])[0]) * found["centroids"].shape[1]
    flipped = found[key].copy()
    flipped.reshape(-1)[at : at + 1].view(np.uint8)[0] ^= 1
    adaptive_gate.save(found | {key: flipped}, directory, step)
    result = adaptive_gate.control(design, path, directory, directory)
    assert not result["steps"][step][check] and not result["passed"]
    assert all(v for name, v in result["steps"][step].items() if name != check)


def test_a_step_is_read_at_its_served_run_s_detection_seed(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = live
    written(directory, design, f"{ARM}@mg", seed=7)  # an analytics profile whose seed is not the growth's
    found = adaptive_gate.control(design, path, directory, directory)
    assert all(checks["detection"] for checks in found["steps"].values()) and found["passed"]


def test_a_detection_or_a_factor_off_fails(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = live
    found = adaptive_gate.loaded(directory, "wave-3")
    stack = json.loads(json.dumps(found["stack"]))
    stack["replay"]["communities_l2"] += 1
    stack["report"][-1]["value"] += 1
    adaptive_gate.save(found | {"stack": stack}, directory, "wave-3")
    checks = adaptive_gate.control(design, path, directory, directory)["steps"]["wave-3"]
    assert not checks["detection"] and not checks["factors"] and checks["graph"]


def test_a_live_export_cut_elsewhere_is_replayed_once_and_held_to_the_finalists_range(
    live: tuple[dict[str, Any], Path, Path],
) -> None:
    design, path, directory = live
    adaptive.grow(design, path, directory, "profile@mg", SEED)  # the tolerance's base
    data: dict[str, Any] = topology.load(directory, "toylive-qwen3")
    np.savez(directory / "toylive-qwen3.npz", **data | {"x": data["x"] + np.float32(1e-7)})
    first = adaptive_gate.control(design, path, directory, directory)
    assert not first["exports"]["equal"] and first["reference"] == f"{ARM}@toylive" and not first["passed"]
    written(directory, design, f"{ARM}@toylive")  # the stack as the replay grew it
    stamp = (directory / f"{ARM}@toylive.{SEED}.json").stat().st_mtime_ns
    again = adaptive_gate.control(design, path, directory, directory)
    assert (directory / f"{ARM}@toylive.{SEED}.json").stat().st_mtime_ns == stamp  # grown once
    readings = again["readings"]
    assert set(readings) == {"ami_topic_l1", "l2_largest_share"}
    for read in readings.values():  # one seed: the range is the finalist's own reading, widened by the floor
        low, high = read["range"]
        assert low == high and read["holds"] == (low - read["tolerance"] <= read["value"] <= high + read["tolerance"])
    assert all(all(checks.values()) for checks in again["steps"].values())
    assert again["passed"] == all(read["holds"] for read in readings.values())
    assert again["exports"]["vectors"] == {"equal": 0, "largest": pytest.approx(1e-7, rel=0.5)}
    later = (directory / f"{ARM}@toylive.{SEED}.json").stat().st_mtime + 1
    os.utime(directory / "toylive-qwen3.npz", (later, later))  # an export taken after the replay
    adaptive_gate.control(design, path, directory, directory)
    assert (directory / f"{ARM}@toylive.{SEED}.json").stat().st_mtime_ns != stamp  # grown again


def replayed(design: dict[str, Any], path: Path, directory: Path, data: dict[str, Any]) -> dict[str, Any]:
    """The control on the live export `data`, its vectors a step off the harness's so that it is replayed, read again
    once the stack's steps are the replay's."""
    adaptive.grow(design, path, directory, "profile@mg", SEED)  # the tolerance's base
    np.savez(directory / "toylive-qwen3.npz", **data | {"x": data["x"] + np.float32(1e-7)})
    adaptive_gate.control(design, path, directory, directory)
    written(directory, design, f"{ARM}@toylive")
    return adaptive_gate.control(design, path, directory, directory)


def test_a_replayed_stack_on_rows_that_are_not_the_harness_s_does_not_pass(
    live: tuple[dict[str, Any], Path, Path],
) -> None:
    design, path, directory = live
    data: dict[str, Any] = topology.load(directory, "toylive-qwen3")
    drawn_documents = set(np.unique(data["documents"][drawn(design, directory)[1]]).tolist())
    a, b = [d for d in range(len(data["titles"])) if d not in drawn_documents][-2:]
    titles = data["titles"].copy()
    titles[[a, b]] = titles[[b, a]]  # two documents the draw leaves, their titles swapped
    found = replayed(design, path, directory, data | {"titles": titles})
    assert all(read["holds"] for read in found["readings"].values())
    assert all(all(checks.values()) for checks in found["steps"].values())
    assert found["exports"]["placed"] and found["exports"]["titles"] and not found["passed"]


def test_a_replayed_stack_that_retired_other_rows_than_the_draw_does_not_pass(
    live: tuple[dict[str, Any], Path, Path],
) -> None:
    design, path, directory = live
    data: dict[str, Any] = topology.load(directory, "toylive-qwen3")
    bound, gone = drawn(design, directory)
    kept = next(row for row in gone if np.sum(data["documents"][gone] == data["documents"][row]) > 1)
    companion(directory, bound, gone[gone != kept])  # one row of a drawn document left in
    found = replayed(design, path, directory, data)
    assert all(read["holds"] for read in found["readings"].values())
    assert all(all(checks.values()) for checks in found["steps"].values())
    assert found["exports"]["placed"] and found["exports"]["titles"] and not found["passed"]


def test_a_retirement_placed_off_the_second_wave_fails_the_exports(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = live
    bound, gone = drawn(design, directory)
    companion(directory, bound, gone, seq=1)
    assert not adaptive_gate.control(design, path, directory, directory)["exports"]["placed"]


def frames(**changes: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two steps of three concepts: in the second, concept 0 pulled (a membership after the first's batch), concept 1
    lost a member, concept 2 untouched, a fourth minted."""
    before = {
        "applied": 3,
        "updated": np.array([1, 2, 3]),
        "centroids": np.eye(3, dtype=np.float32),
        "rows": np.array([0, 1, 2]),
        "ordinals": np.array([0, 1, 1]),
        "assigned": np.array([1, 2, 2]),
        "shifts": 1,
    }
    after = {
        "applied": 5,
        "updated": np.array([5, 4, 3, 5]),
        "centroids": np.vstack([np.eye(3, dtype=np.float32), np.ones((1, 3), dtype=np.float32)]),
        "rows": np.array([0, 1, 7, 8]),
        "ordinals": np.array([0, 1, 0, 3]),
        "assigned": np.array([1, 2, 5, 5]),
        "shifts": 1,
    }
    return before, after | changes


def test_a_stamp_moves_only_with_a_pull_a_mint_or_a_lost_member() -> None:
    before, after = frames()
    found = adaptive_gate.stamped(before, after)
    assert found == {"restamped": 2, "unexplained": 0, "drifted": 0, "moves": 0, "holds": True}
    before, after = frames(updated=np.array([5, 4, 4, 5]))  # concept 2 restamped with no pull and no loss
    assert adaptive_gate.stamped(before, after)["unexplained"] == 1
    centroids = np.vstack([np.eye(3, dtype=np.float32)[[0, 1]], np.full((2, 3), 0.5, dtype=np.float32)])
    before, after = frames(centroids=centroids)  # concept 2's centroid moved without its stamp
    assert not adaptive_gate.stamped(before, after)["holds"]
    assert adaptive_gate.stamped(before, after | {"shifts": 2})["holds"]  # in a move


def test_the_health_markers_must_be_the_frame_s(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = live
    found = adaptive_gate.loaded(directory, "wave-2")
    stack = json.loads(json.dumps(found["stack"]))
    stack["report"] = [r for r in stack["report"] if r["marker"] != "centring_pending_drift"]
    adaptive_gate.save(found | {"stack": stack}, directory, "wave-2")
    result = adaptive_gate.control(design, path, directory, directory)
    assert not result["steps"]["wave-2"]["health"] and not result["passed"]


def test_a_step_with_another_count_of_moves_fails_its_frame(live: tuple[dict[str, Any], Path, Path]) -> None:
    design, path, directory = live
    found = adaptive_gate.loaded(directory, "retirement")
    adaptive_gate.save(found | {"shifts": found["shifts"] + 1}, directory, "retirement")
    assert not adaptive_gate.control(design, path, directory, directory)["steps"]["retirement"]["frame"]


def test_a_passport_off_its_frame_fails_and_a_gate_that_checked_none_does_not_pass(
    live: tuple[dict[str, Any], Path, Path],
) -> None:
    design, path, directory = live
    found = adaptive_gate.loaded(directory, "wave-2")
    adaptive_gate.save(found | {"passports": {"checked": 3, "differ": ["concept:1"]}}, directory, "wave-2")
    result = adaptive_gate.control(design, path, directory, directory)
    assert not result["steps"]["wave-2"]["passports"] and not result["passed"]
    for step in STEPS:
        adaptive_gate.save(
            adaptive_gate.loaded(directory, step) | {"passports": {"checked": 0, "differ": []}}, directory, step
        )
    result = adaptive_gate.control(design, path, directory, directory)
    assert all(all(checks.values()) for checks in result["steps"].values()) and not result["passed"]


def test_a_scale_a_platform_s_rounding_off_holds_and_one_further_off_fails(
    live: tuple[dict[str, Any], Path, Path],
) -> None:
    """A two-term sum fused on one machine and not on another differs in its last bit: the scales are held to the
    gate's float tolerance (`gate.same`), the shares bit for bit."""
    design, path, directory = live
    found = adaptive_gate.loaded(directory, "wave-3")
    scales = np.nextafter(found["scales"], np.inf)
    adaptive_gate.save(found | {"scales": scales}, directory, "wave-3")
    result = adaptive_gate.control(design, path, directory, directory)
    assert result["steps"]["wave-3"]["anchors"] and result["passed"]
    assert result["details"]["wave-3"]["scales"]["differ"] == len(scales)
    adaptive_gate.save(found | {"scales": found["scales"] * (1 + 1e-6)}, directory, "wave-3")
    assert not adaptive_gate.control(design, path, directory, directory)["steps"]["wave-3"]["anchors"]
