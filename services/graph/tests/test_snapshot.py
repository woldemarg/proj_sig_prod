"""Step 9's weights (04 §7.2): the prototype's `concept_weights`, copied with `GraphSnapshot` and with its test."""

import numpy as np
from ig_graph.snapshot import GraphSnapshot, concept_weights


def test_a_weight_is_the_chunks_share_of_its_activations_times_its_cosine_and_a_negative_cosine_is_clipped() -> None:
    """4 concepts on the axes; 5 passages with two concepts each; passage 4 points away from concept 3."""
    passages = np.array([[0.8, 0.6, 0, 0], [0.6, 0.8, 0, 0], [0, 0.6, 0.8, 0], [0, 0, 0.6, 0.8], [0, 0, 0.8, -0.6]])
    snapshot = GraphSnapshot(
        centroids=np.eye(4, dtype=np.float32),
        act_chunk=np.array([0, 0, 1, 1, 2, 2, 3, 3, 4, 4]),
        act_concept=np.array([0, 1, 0, 1, 1, 2, 2, 3, 2, 3]),
        act_weight=np.array([3, 1, 1, 3, 1, 1, 1, 1, 1, 1], dtype=np.float32),
        edge_src=np.array([0, 2]),
        edge_tgt=np.array([1, 3]),
        edge_weight=np.full(2, 0.5, dtype=np.float32),
    )
    weights, clipped = concept_weights(snapshot, passages)
    assert clipped == 1 and weights[4, 3] == 0.0  # the negative cosine is clipped, not negated
    np.testing.assert_allclose(weights[0], [0.75 * 0.8, 0.25 * 0.6, 0, 0])  # alpha_hat 3:1 times cosine
    assert weights[0, 0] != weights[1, 0]  # continuous weights: the two members of concept 0 do not tie
