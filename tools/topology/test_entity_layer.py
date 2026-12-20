from typing import Any

import numpy as np
import pytest
from entity_layer import borrowed, card, cohesion, held_out, kept, prefix, without
from ig_analytics import detect
from ig_analytics.profile import Lineage, Profile
from ig_graph.snapshot import GraphSnapshot

NAN = float("nan")


def rows(**columns: Any) -> dict[str, Any]:
    """Links `(row, entity, flag)` with their scores and labels."""
    return {key: np.array(value) for key, value in columns.items()}


def test_a_threshold_keeps_the_mentions_at_or_above_it_and_the_names_of_the_entities_left() -> None:
    data = rows(
        links=[[0, 1, 0], [1, 1, 0], [0, 2, 0], [2, 1, 1], [2, 2, 1], [3, 9, 1]],
        link_scores=[0.31, 0.5, 0.49, NAN, NAN, NAN],
        link_labels=["person", "person", "date", "", "", ""],
    )
    found = kept(data, 0.5)
    assert found["links"].tolist() == [[1, 1, 0], [2, 1, 1]]  # entity 2 keeps no mention, so loses its name
    assert found["link_scores"][:1].tolist() == [0.5] and found["link_labels"].tolist() == ["person", ""]
    assert kept(data, None) is data and kept(data, 0.3)["links"].tolist() == data["links"][[0, 1, 2, 3, 4]].tolist()
    with pytest.raises(SystemExit, match="scores"):
        kept({"links": data["links"]}, 0.5)


def test_a_label_left_out_drops_its_mentions_and_the_names_of_the_entities_left_without_one() -> None:
    data = rows(
        links=[[0, 1, 0], [1, 2, 0], [2, 2, 0], [3, 3, 0], [0, 2, 1], [1, 3, 1]],
        link_scores=[0.9, 0.8, 0.7, 0.6, NAN, NAN],
        link_labels=["person", "date", "date", "location", "", ""],
    )
    found = without(data, ["date"])
    assert found["links"].tolist() == [[0, 1, 0], [3, 3, 0], [1, 3, 1]]  # entity 2 was a date: its name goes too
    assert found["link_labels"].tolist() == ["person", "location", ""]
    assert without(data, []) is data
    assert without(kept(data, 0.75), ["date"])["links"].tolist() == [[0, 1, 0]]  # a threshold, then the label


def test_a_prefix_holds_the_first_rows_their_links_and_the_batches_that_end_within_them() -> None:
    data = rows(
        x=np.arange(10).reshape(5, 2),
        topics=list("aabbc"),
        ends=[2, 4, 5],
        titles=["one", "two"],
        links=[[0, 7, 0], [3, 7, 0], [4, 8, 0], [1, 9, 1]],
        link_scores=[0.9, 0.8, 0.7, NAN],
        link_labels=["person", "person", "date", ""],
    )
    found = prefix(data, 4)
    assert found["x"].tolist() == data["x"][:4].tolist() and found["topics"].tolist() == list("aabb")
    assert found["ends"].tolist() == [2, 4] and found["titles"] is data["titles"]  # documents' titles are not rows
    assert found["links"].tolist() == [[0, 7, 0], [3, 7, 0], [1, 9, 1]] and found["link_labels"].tolist()[-1] == ""


def test_borrowed_links_land_on_the_rows_of_the_same_text_and_a_text_without_one_is_listed() -> None:
    donor = rows(
        hashes=["a", "b", "c", "a"],
        links=[[3, 7, 0], [0, 5, 0], [1, 6, 0], [1, 5, 1]],
        link_scores=[0.9, 0.6, 0.4, NAN],
        link_labels=["date", "person", "location", ""],
    )
    data = rows(hashes=["b", "x", "a", "b"], links=[[0, 99, 0]])
    found, missing = borrowed(data, donor)
    assert missing == [1]
    # "a" takes the links of donor row 0, its first row; "b" of donor row 1, on both of its rows
    triples = list(
        zip(found["links"].tolist(), found["link_scores"].tolist(), found["link_labels"].tolist(), strict=True)
    )
    assert sorted(map(str, triples)) == sorted(
        map(
            str,
            [
                ([2, 5, 0], 0.6, "person"),
                ([0, 6, 0], 0.4, "location"),
                ([3, 6, 0], 0.4, "location"),
                ([0, 5, 1], NAN, ""),
                ([3, 5, 1], NAN, ""),
            ],
        )
    )
    assert found["hashes"] is data["hashes"]


def hand(chunks: list[list[int]]) -> GraphSnapshot:
    act_chunk = [chunk for members in chunks for chunk in members]
    act_concept = [concept for concept, members in enumerate(chunks) for _ in members]
    return GraphSnapshot(
        np.zeros((len(chunks), 2)),
        np.array(act_chunk),
        np.array(act_concept),
        np.ones(len(act_chunk)),
        *[np.empty(0)] * 3,
    )


def labelled_toy() -> tuple[GraphSnapshot, dict[str, Any], dict[int, float], list[tuple[int, int, float]]]:
    """Four concepts of two chunks: 0 and 1 in topic `a` (English, then Ukrainian), 2 and 3 in topic `b` (English).
    Entity 10 (a person) binds 0 and 1, entity 11 (a date) binds 1 and 2; entity 12 is in five chunks, over a cap
    of 4."""
    grown = hand([[0, 1], [2, 3], [4, 5], [6, 7]])
    topics, languages = np.array(list("aaaabbbb")), np.array(["en", "en", "uk", "uk", "en", "en", "en", "en"])
    links = [[0, 10, 0], [2, 10, 0], [3, 11, 0], [4, 11, 0]] + [[row, 12, 0] for row in (0, 2, 4, 5, 6)]
    data = {
        "topics": topics,
        "languages": languages,
        "links": np.array(links),
        "link_scores": np.array([0.9, 0.35, 0.8, 0.45, 0.6, 0.6, 0.6, 0.6, 0.6]),
        "link_labels": np.array(["person", "person", "date", "date"] + ["location"] * 5),
    }
    anchors = {10: 1.0, 11: 1.0}  # bridging at a cap of 4
    pairs = [(0, 1, 0.5), (2, 3, 0.5)]
    return grown, data, anchors, pairs


def test_the_card_measures_the_entity_term_against_the_topics_the_languages_and_the_cap() -> None:
    grown, data, anchors, pairs = labelled_toy()
    found = card(grown, data, anchors, pairs, cap=4, spread=0.8)
    # the entity term at weight 1: 0-1 through entity 10 and 1-2 through entity 11, each sqrt(1·2) apart
    assert found["weight_semantic"] == 1.0 and found["weight_entity"] == pytest.approx(2 / np.sqrt(2), abs=1e-4)
    assert found["topic_precision_entity"] == 0.5 and found["topic_precision_semantic"] == 1.0
    assert found["entity_concepts"] == 0.75  # concepts 0, 1 and 2
    # 0-1 crosses languages inside topic a; 1-2 crosses languages and topics
    assert found["cross_language_same_topic"] == 0.5 and found["cross_language_other_topic"] == 0.5
    assert found["hub_entities"] == pytest.approx(1 / 3, abs=1e-4) and found["hub_links"] == pytest.approx(
        5 / 9, abs=1e-4
    )
    assert found["hub_one_topic"] == 0.0 and found["bridging_one_topic"] == 0.5  # entity 12: 2 of 5 in a
    # leave-one-out purity of a link: its entity's other links in its own topic; entity 12's links by score band 0.6
    assert found["purity"] == {"0.3": 1.0, "0.4": 0.0, "0.6": 0.4, "0.8": 0.0, "0.9": 1.0}
    # a label's own term counts its own entities only, so it is not a part of the full term
    assert found["labels"]["person"] == {"links": 0.5, "purity": 1.0, "precision": 1.0, "weight": 0.7071}
    assert found["labels"]["date"]["precision"] == 0.0 and "location" not in found["labels"]  # hubs bridge nothing
    assert found["incident_ratio"] == pytest.approx(round(0.5 / (2 / np.sqrt(2) * 2 / 3), 4), abs=1e-4)
    assert set(found) >= {
        "incident_rho_entity",
        "incident_slope_entity",
        "incident_rho_semantic",
        "incident_slope_semantic",
    }


def test_with_the_bound_on_a_half_is_detected_at_the_map_s_kept_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    grown = hand([[2 * u, 2 * u + 1] for u in range(4)])
    links = np.array([[0, 1], [2, 1], [4, 2], [6, 2]])
    held = held_out(grown, links, {1: 1.0, 2: 1.0})
    seen: list[Profile] = []

    def levels(nodes: Any, edges: Any, profile: Profile, *rest: Any) -> tuple[dict[int, int], dict[int, int]]:
        seen.append(profile)
        return {u: u for u in range(4)}, {u: 0 for u in range(4)}

    monkeypatch.setattr(detect, "levels", levels)
    profile = Profile(
        lambda_sem=1,
        lambda_ent=0.5,
        method="leiden",
        hierarchy="aggregate",
        resolution_l1=2,
        resolution_l2=0.25,
        max_share_l2=0.5,
        warm_start=True,
        seed=42,
        lineage=Lineage(theta=0.5),
    )
    identity = {u: u for u in range(4)}
    cohesion(dict.fromkeys(range(4), 2), ([], []), (identity, identity), profile, held, 0.45)
    assert [(p.resolution_l2, p.max_share_l2) for p in seen] == [(0.45, None), (0.45, None)]
