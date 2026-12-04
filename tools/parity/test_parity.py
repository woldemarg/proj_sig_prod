import dataclasses

import numpy as np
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


def test_boundaries_follow_first_appearance_and_close_the_last_batch() -> None:
    assert boundaries(["a", "a", "b", "c", "c", "d", "e"], 2) == ([2, 3, 5, 6, 7], [3, 6, 7])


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
