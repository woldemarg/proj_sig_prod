import hashlib
import json

import numpy as np
import pytest
from gate_corpus import by_text, layer, source

SHUFFLED = [7, 2, 19, 0, 11, *(n for n in range(20) if n not in (7, 2, 19, 0, 11))]
PASSAGES = [{"passage_id": f"p{n:02d}", "title": f"Title {n}", "text": f"text {n}"} for n in SHUFFLED]


def test_each_passage_is_one_document_and_one_chunk_in_passage_id_order_in_eight_batches() -> None:
    vectors = np.arange(40, dtype=np.float32).reshape(20, 2)  # the saved file is in passage-id order
    built = source(PASSAGES, vectors)
    assert built.names == [f"p{n:02d}" for n in range(20)]
    assert built.texts == [f"Title {n}\ntext {n}" for n in range(20)]  # as the prototype embedded and extracted them
    assert built.vectors.tobytes() == vectors.tobytes()
    assert built.document_ends == list(range(1, 21))
    assert built.batch_ends == [3, 6, 9, 12, 14, 16, 18, 20]
    with pytest.raises(ValueError, match="20 passages, 19 vectors"):
        source(PASSAGES, vectors[:19])


def test_the_mentions_are_keyed_by_their_passage_s_text() -> None:
    rows = {p["passage_id"]: [["Title", "label", 0.9]] for p in PASSAGES}
    assert by_text(PASSAGES, rows)["Title 7\ntext 7"] == [["Title", "label", 0.9]]
    del rows["p07"]
    with pytest.raises(ValueError, match="1 passages have no mention row"):
        by_text(PASSAGES, rows)


def test_the_name_layer_counts_names_by_their_passages_and_digests_the_bridging_pairs() -> None:
    hub = [(f"p{n:03d}", "hub") for n in range(101)]  # 101 passages: above the bridge degree
    pairs = [("p1", "pair"), ("p2", "pair"), ("p1", "once"), ("p1", "once"), ("p3", "edge"), *hub]
    pairs += [(f"q{n:03d}", "edge") for n in range(99)]  # 100 passages: still bridging
    bridging = sorted([["p1", "pair"], ["p2", "pair"], ["p3", "edge"]] + [[f"q{n:03d}", "edge"] for n in range(99)])
    every = sorted(bridging + [["p1", "once"]] + [list(pair) for pair in hub])
    expected = {
        "anchors": 4,
        "singleton_anchors": 1,
        "hub_anchors": 1,
        "bridging_anchors": 2,
        "attachments": 102,
        "projected": 2 + 1 + 100 + 101,  # a repeated pair counts once
        "incidence_sha256": hashlib.sha256(json.dumps(bridging, separators=(",", ":")).encode()).hexdigest(),
        "pairs_sha256": hashlib.sha256(json.dumps(every, separators=(",", ":")).encode()).hexdigest(),
    }
    assert layer(pairs, 100) == layer(pairs[::-1], 100) == expected
