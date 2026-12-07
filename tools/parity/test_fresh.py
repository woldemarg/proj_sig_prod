import pytest
from fresh import compare
from ig_common.forms import canon


def test_a_fresh_run_is_compared_with_the_cache_per_chunk_by_canonical_form() -> None:
    cached = [
        [["The Xq Vlk", "location", 0.9], ["Brn", "person", 0.55], ["Zzk Tmq", "person", 0.95]],
        [["Wq", "person", 0.8]],
        [["Wq", "person", 0.8]],
    ]
    fresh = [
        [{"surface": "xq vlk", "label": "event", "score": 0.85}],
        [{"surface": "Qzq Rr", "label": "person", "score": 0.58}],
        [{"surface": "Wq", "label": "person", "score": 0.9}],
    ]
    assert compare(cached, fresh, canon) == {
        "chunks": 3,
        "chunks_differing": 2,  # the second chunk keeps its count of forms
        "forms_cached": 5,
        "forms_fresh": 3,
        "forms_lost": 3,
        "forms_gained": 1,
        "labels_changed": 1,
        "scores_changed": 2,
        "score_delta_max": pytest.approx(0.1),  # the third chunk's score rose
    }
