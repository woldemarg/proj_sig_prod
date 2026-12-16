"""The parts of `graph.grow_latent` that the test corpora never reach (04 §7.2 step 9; 10 §8 pending changes), and a
centred profile's rows (04 §3.3, step 3c)."""

import math

import numpy as np
import pytest
from ig_common.worker import JobFailed
from ig_graph import latent


def test_a_weight_is_its_share_of_its_chunks_activations_times_its_cosine_floored_at_zero() -> None:
    members = [(7, 0, 0.25, 1, [1, 0]), (7, 1, 0.75, 1, [1, 0]), (9, 2, 0.0, 1, [0, 1])]
    centroids = np.array([[1, 0], [-1, 0], [0, 1]], dtype=np.float32)  # the second member is opposite its concept
    assert latent._weights(members, centroids) == [0.25, 0.0, 0.0]  # chunk 9's activations are all 0
    assert latent._weights([], centroids) == []


def test_a_centred_profile_s_rows_are_the_stored_ones_less_their_scripts_means_at_unit_length() -> None:
    script_means = {"LATIN": [1.0, 0.0], "CYRILLIC": [0.0, 1.0]}
    stored = [[1, 1], [1, 1], [0, 3], [0, 1]]
    rows = latent._rows(stored, ["abc", "абв", "abc", "абв"], script_means)
    third = [-math.sqrt(0.1), 3 * math.sqrt(0.1)]
    np.testing.assert_allclose(rows, [[0, 1], [1, 0], third, [0, 0]], atol=1e-7)  # a row at its mean stays zero
    assert rows.dtype == np.float32
    assert latent._rows(stored, ["abc"] * 4, None).tolist() == stored
    assert len(latent._rows([], [], script_means)) == 0
    with pytest.raises(JobFailed, match="do not fit"):  # means of another model's width
        latent._rows([[1, 1, 1]], ["abc"], script_means)
    with pytest.raises(JobFailed, match="do not fit"):  # means of unequal widths
        latent._rows([[1, 1]], ["abc"], {"LATIN": [1.0, 0.0], "CYRILLIC": [1.0, 0.0, 0.0]})
    with pytest.raises(JobFailed, match="do not fit"):  # no mean
        latent._rows([[1, 1]], ["abc"], {})


def test_a_touched_concept_left_without_members_or_given_some_again_changes_status() -> None:
    before, after = np.array([3, 0, 2]), np.array([0, 1, 1, 4])
    changes = [latent._change(ordinal, before, after) for ordinal in range(4)]
    assert changes == ["status_changed", "status_changed", "members_changed", "created"]
