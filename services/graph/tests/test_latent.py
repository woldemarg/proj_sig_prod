"""The parts of `graph.grow_latent` that the test corpora never reach (04 §7.2 step 9; 10 §8 pending changes)."""

import numpy as np
from ig_graph import latent


def test_a_weight_is_its_share_of_its_chunks_activations_times_its_cosine_floored_at_zero() -> None:
    members = [(7, 0, 0.25, 1, [1, 0]), (7, 1, 0.75, 1, [1, 0]), (9, 2, 0.0, 1, [0, 1])]
    centroids = np.array([[1, 0], [-1, 0], [0, 1]], dtype=np.float32)  # the second member is opposite its concept
    assert latent._weights(members, centroids) == [0.25, 0.0, 0.0]  # chunk 9's activations are all 0
    assert latent._weights([], centroids) == []


def test_a_touched_concept_left_without_members_or_given_some_again_changes_status() -> None:
    before, after = np.array([3, 0, 2]), np.array([0, 1, 1, 4])
    changes = [latent._change(ordinal, before, after) for ordinal in range(4)]
    assert changes == ["status_changed", "status_changed", "members_changed", "created"]
