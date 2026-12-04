import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import parity
import pytest
from ig_graph.snapshot import GraphSnapshot
from parity import boundaries, check_pinned, digest


def snapshot() -> GraphSnapshot:
    return GraphSnapshot.from_state(
        np.eye(3, dtype=np.float32),
        [{"chunk_id": 0, "concept_id": 1, "weight": 0.5}, {"chunk_id": 1, "concept_id": 2, "weight": 0.25}],
        [{"source": 0, "target": 1, "weight": 0.75}],
    )


def test_the_digest_counts_and_sees_a_one_ulp_change_in_every_array() -> None:
    base = snapshot()
    assert digest(base) == digest(snapshot())
    assert (digest(base)["concepts"], digest(base)["memberships"], digest(base)["relations"]) == (3, 2, 1)
    for field in ("centroids", "act_weight", "edge_weight"):
        values = getattr(base, field).copy()
        values.flat[0] = np.nextafter(values.flat[0], np.float32(2))
        assert digest(dataclasses.replace(base, **{field: values})) != digest(base), field
    for field in ("act_chunk", "act_concept", "edge_src", "edge_tgt"):
        values = getattr(base, field) + 1
        assert digest(dataclasses.replace(base, **{field: values})) != digest(base), field


def test_the_committed_vectors_hash_to_the_journal() -> None:
    fixture = json.loads((parity.FIXTURE / "fixture.json").read_text(encoding="utf-8"))
    vectors = np.load(parity.FIXTURE / "vectors.npy")
    assert hashlib.sha256(vectors.tobytes()).hexdigest() == fixture["journal_sha256"]["embeddings.mmap"]
    assert vectors.shape == (fixture["batch_ends"][-1], 384) and fixture["document_ends"][-1] == len(vectors)


def test_boundaries_follow_first_appearance_and_close_the_last_batch() -> None:
    assert boundaries(["a", "a", "b", "c", "c", "d", "e"], 2) == ([2, 3, 5, 6, 7], [3, 6, 7])
    assert boundaries(["b", "b", "a"], 2) == ([2, 3], [3])


def test_a_replay_stops_at_the_first_differing_batch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = snapshot()
    grown = [digest(dataclasses.replace(base, edge_weight=base.edge_weight * k)) for k in (1, 2, 3)]
    monkeypatch.setattr(parity, "FIXTURE", tmp_path)
    monkeypatch.setattr(parity, "grow", lambda engine: ((n, 0.0, d) for n, d in enumerate(grown, 1)))
    monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)

    def record(batches: list[dict[str, Any]], threads: str | None = None) -> None:
        variables = {"OPENBLAS_NUM_THREADS": threads}
        (tmp_path / "t.json").write_text(json.dumps({"environment": {"variables": variables}, "batches": batches}))

    record(grown)
    assert parity.replay("t") == 0
    record([grown[0], grown[1] | {"relations_sha256": "0"}, grown[2] | {"concepts": 0}])
    assert parity.replay("t") == 1
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["first_difference"] == 2
    record(grown, threads="1")
    with pytest.raises(SystemExit, match="OPENBLAS_NUM_THREADS=1"):
        parity.replay("t")
    record(grown[:1])
    with pytest.raises(ValueError):  # a batch more than the reference
        parity.replay("t")


def test_a_replay_refuses_numeric_settings_other_than_the_recorded_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_CORETYPE": "Haswell"}
    for name, value in recorded.items():
        monkeypatch.setenv(name, value)
    check_pinned(recorded)
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "4")
    with pytest.raises(SystemExit, match="OPENBLAS_NUM_THREADS=1"):
        check_pinned(recorded)
    monkeypatch.delenv("OPENBLAS_CORETYPE")
    with pytest.raises(SystemExit, match="OPENBLAS_CORETYPE=Haswell"):
        check_pinned(recorded)


def test_boundaries_refuse_a_document_split_across_rows() -> None:
    with pytest.raises(SystemExit, match="contiguous"):
        boundaries(["a", "b", "a"], 2)
