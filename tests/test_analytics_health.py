"""The reference corpus's structural markers against the prototype's (05 §10 criterion 5; PL-56): its structural layer
built from the text-free fixture by the real handlers, read through the export's statements as role `analytics`."""

import json

import pytest
from entitytest import reference_corpus, settle
from graphtest import ABSOLUTE
from ig_analytics import export
from ig_analytics.detect import Grain
from ig_analytics.export import Export
from ig_analytics.health import report
from ingestiontest import FIXTURE
from pgtest import connect, needs_database

pytestmark = needs_database


def test_the_reference_corpus_s_structural_markers_are_the_prototype_s(url: str) -> None:
    reference = json.loads((FIXTURE / "health.json").read_text(encoding="utf-8"))
    caps = reference["corpus"]["caps"]
    assert {name: ABSOLUTE[name] for name in caps} == caps
    reference_corpus(url, structural=ABSOLUTE)
    settle(url)
    with connect(url, "analytics") as conn:
        anchors = dict(conn.execute(export.ANCHORS, {"corpus": "c"}).fetchall())
        pairs = conn.execute(export.COMENTION, {"corpus": "c"}).fetchall()
    kept = [(lo, hi) for lo, hi in pairs if lo in anchors and hi in anchors]  # as the export keeps them
    found = report(Export(8, 1, {}, [], anchors, [], kept), [], ({}, {}), Grain(1.0, 1.0, 1.0, None))["structural"]
    assert found.keys() == reference["markers"].keys()
    for name, marker in reference["markers"].items():  # counts equal, ratios within 0.01
        assert found[name] == pytest.approx(marker["value"], abs=marker["tolerance"]), name
