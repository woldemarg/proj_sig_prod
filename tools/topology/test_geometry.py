import numpy as np
import pytest
from geometry import (
    PAIR_VALUES,
    card,
    cone_ratio,
    crossing,
    group,
    labels,
    mean_cosine,
    neighbours,
    quantile_map,
    rules,
    static_means,
    transfer,
    transform,
    unit,
)
from ig_common.centring import script
from ig_graph import latent

ENDS = np.array([40, 80, 120])


def cone(n: int = 120, dim: int = 16, seed: int = 0, shared: float = 5.0) -> np.ndarray:
    """Unit rows that share one large component, as a model whose vectors sit in a narrow cone."""
    rng = np.random.default_rng(seed)
    return unit(shared * np.eye(dim)[0] + rng.normal(size=(n, dim)))


def test_the_rows_are_kept_without_centring_and_lose_their_shared_component_with_it() -> None:
    x = cone()
    assert transform(x, ENDS, {}) is x
    centred = transform(x, ENDS, {"centre": True})
    assert mean_cosine(x) > 0.5 > 0.05 > abs(mean_cosine(centred))
    np.testing.assert_allclose(np.linalg.norm(centred, axis=1), 1, rtol=1e-6)


def test_a_frozen_mean_comes_from_the_first_batches_only() -> None:
    x = cone()
    frozen = transform(x, ENDS, {"centre": True, "mean_batches": 1})
    np.testing.assert_allclose(frozen, unit(x.astype(np.float64) - x[:40].astype(np.float64).mean(axis=0)), atol=1e-6)
    assert not np.allclose(frozen, transform(x, ENDS, {"centre": True}))


def test_the_hold_out_s_fitting_rows_alone_decide_the_transform() -> None:
    x, other = cone(), cone(seed=9)
    changed = np.vstack([x[:80], other[80:]])  # the same fitting rows, other rows after them
    arm = {"centre": True, "components": 2}
    np.testing.assert_allclose(transform(x, ENDS, arm, 80)[:80], transform(changed, ENDS, arm, 80)[:80], atol=1e-6)


def test_the_top_components_are_removed_after_the_mean() -> None:
    x = cone()
    sample = x.astype(np.float64) - x.astype(np.float64).mean(axis=0)
    top = np.linalg.svd(sample, full_matrices=False)[2][:2]
    assert np.abs(transform(x, ENDS, {"centre": True, "components": 2}) @ top.T).max() < 1e-5


def test_the_mean_cosine_is_the_mean_over_distinct_pairs_and_the_cone_ratio_compares_two() -> None:
    x, y = cone(n=30), cone(n=30, seed=3, shared=1.0)
    sims = x.astype(np.float64) @ x.T.astype(np.float64)
    assert mean_cosine(x) == pytest.approx(sims[~np.eye(30, dtype=bool)].mean(), abs=1e-6)
    assert cone_ratio(x, x) == pytest.approx(1.0)
    assert cone_ratio(x, y) == pytest.approx((1 - mean_cosine(x)) / (1 - mean_cosine(y)))
    assert cone_ratio(x, y) < 1  # x's cone is the narrower


def test_the_nearest_neighbours_are_exact_and_never_the_row_itself() -> None:
    x = cone(n=50, seed=4)
    index, cosine = neighbours(x, 3)
    sims = x.astype(np.float64) @ x.T.astype(np.float64)
    np.fill_diagonal(sims, -np.inf)
    np.testing.assert_array_equal(index, np.argsort(-sims, axis=1)[:, :3])
    np.testing.assert_allclose(cosine, np.sort(sims, axis=1)[:, ::-1][:, :3], atol=1e-5)


def test_a_value_keeps_its_quantile_from_one_distribution_to_the_other() -> None:
    source = np.sort(np.random.default_rng(5).normal(size=10_000))
    target = 0.5 * source + 0.3  # an increasing map of the same distribution
    for value in (-1.0, 0.0, 1.5):
        assert quantile_map(value, source, target) == pytest.approx(0.5 * value + 0.3, abs=0.01)


def test_a_transfer_into_the_same_geometry_returns_the_values() -> None:
    x = cone(n=400, seed=6)
    values = dict(zip(PAIR_VALUES, np.quantile(x @ x.T, [0.5, 0.7, 0.4, 0.3]).tolist(), strict=True))
    values["soft_merge_low"] = float(np.median(neighbours(x, 1)[1]))
    moved = transfer(values, x, x)
    assert moved == pytest.approx(values, abs=0.01)


def test_the_cone_ratio_s_rules_by_hand() -> None:
    values = {
        "reconstruction_error_tolerance": 0.015,
        "dead_concept_penalty": 0.05,
        "max_centroid_step": 0.1,
        "mixture_ratio": 0.8,
    }
    found = rules(values, 0.25, ["tolerance", "step", "mixture", "soft_merge"], {"soft_merge_low": 0.7})
    assert found == {
        "reconstruction_error_tolerance": 0.00375,
        "dead_concept_penalty": 0.0125,
        "max_centroid_step": 0.05,
        "mixture_ratio": 0.95,
        "soft_merge_low": 0.7,
    }
    assert rules(values, 0.25, [], {}) == {}


def test_the_card_reads_the_cone_and_a_transform_that_moves_no_neighbour() -> None:
    x = cone(n=200, seed=7)
    found = card(x, ENDS * 5 // 3, x)
    assert found["rows"] == 200 and found["mean_cosine"] == round(mean_cosine(x), 4)
    assert found["pair_quantiles"] == sorted(found["pair_quantiles"])
    assert 0 < found["top1_variance"] <= found["top8_variance"] <= 1
    assert found["halves_cosine"] > 0.9  # the shared component is in both halves
    assert found["neighbour_overlap"] == 1.0
    assert "neighbour_overlap" not in card(x, ENDS * 5 // 3)


def test_a_frozen_mean_in_rows_comes_from_the_first_rows_whatever_the_batches() -> None:
    x = cone()
    frozen = transform(x, ENDS, {"centre": True, "mean_rows": 50})
    np.testing.assert_allclose(frozen, unit(x.astype(np.float64) - x[:50].astype(np.float64).mean(axis=0)), atol=1e-6)
    np.testing.assert_allclose(frozen, transform(x, np.array([10, 120]), {"centre": True, "mean_rows": 50}))


def test_the_language_group_reads_the_letters_alone() -> None:
    assert group("abc def") == "en" and group("") == "en"  # no letters: Latin by the tie
    assert group("ааа ббб і") == "uk" and group("ааа ббб ы") == "ru"
    assert group("ааа ббб") == "cyrillic" and group("ааа ї ы") == "cyrillic"  # a tie of the own letters
    assert group("abcd ааа і") == "en" and group("abc ааа і") == "uk"  # a tie of the scripts is Latin
    assert group("ЇЄҐ") == "uk"  # case does not matter


def test_the_growth_worker_s_centred_rows_are_the_static_script_transform_s_bit_for_bit() -> None:
    """The product's rows (`ig_graph.latent`, `ig_common.centring`) are the experiments' `static` transform by script
    under the means the profile ships: every row, keyed by the scripts an export records (a text without letters, or
    of a script without a mean, takes the means' average); without them, every row whose text has letters of its
    own script, keyed by its language group."""
    x, texts = cone(), ["abc", "ааа і", "ааа ы", "ааа", "1948–1952", "αβγ"] * 20
    groups = np.array([group(text) for text in texts])
    means = static_means(x, groups)
    script_means = {"LATIN": means["latin"].tolist(), "CYRILLIC": means["cyrillic"].tolist()}
    product = latent._rows(x.tolist(), texts, script_means)
    arm, scripts = {"centre": "static", "by": "script"}, np.array([script(text) for text in texts])
    np.testing.assert_array_equal(transform(x, ENDS, arm, groups=groups, means=means, scripts=scripts), product)
    lettered = np.isin(scripts, ["LATIN", "CYRILLIC"])
    np.testing.assert_array_equal(transform(x, ENDS, arm, groups=groups, means=means)[lettered], product[lettered])


def two_languages(seed: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Two topics in two languages, four documents of five rows each: a row is its topic's direction, its language's
    larger direction and noise."""
    rng = np.random.default_rng(seed)
    cells = [(t, la, d) for t in range(2) for la in range(2) for d in range(4)]
    topic = np.repeat([t for t, _, _ in cells], 5)
    language = np.repeat([la for _, la, _ in cells], 5)
    documents = np.repeat(np.arange(len(cells)), 5)
    x = unit(np.eye(16)[topic] + 3 * np.eye(16)[2 + language] + 0.3 * rng.normal(size=(len(topic), 16)))
    return x, documents, np.array(["t0", "t1"])[topic], np.array(["en", "uk"])[language]


def test_language_means_lift_the_cross_language_index_and_a_global_mean_does_not() -> None:
    x, documents, topics, languages = two_languages()
    means = static_means(x, languages)
    assert set(means) == {"global", "latin", "cyrillic", "en", "uk"}
    np.testing.assert_allclose(means["uk"], x[languages == "uk"].astype(np.float64).mean(axis=0))
    np.testing.assert_array_equal(means["cyrillic"], means["uk"])  # the only Cyrillic language here
    raw = crossing(x, documents, topics, languages)["x_cross"]
    centred = crossing(
        transform(x, ENDS, {"centre": "static", "by": "global"}, None, languages, means), documents, topics, languages
    )
    by_language = transform(x, ENDS, {"centre": "static", "by": "language"}, None, languages, means)
    lifted = crossing(by_language, documents, topics, languages)
    low, high, topic = centred["x_cross"], lifted["x_cross"], lifted["s_topic"]
    assert raw is not None and low is not None and high is not None and topic is not None
    assert raw < 0.2 and low < 0.2 < 0.8 < high
    assert topic > 0.9 and lifted["e_cross"] == pytest.approx(20 / 35, abs=1e-4)  # 20 of a topic's other 35 rows


def test_a_script_with_no_rows_ships_no_mean_and_its_rows_take_the_mean_of_all() -> None:
    x = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    means = static_means(x, np.array(["uk", "ru", "uk"]))
    assert "latin" not in means and np.isfinite(means["cyrillic"]).all()
    row = np.array([[2.0, 0.0]])  # a row of no letters, or of more Latin than Cyrillic ones, in a Cyrillic sample
    found = transform(row, np.array([1]), {"centre": "static", "by": "script"}, groups=np.array(["en"]), means=means)
    assert np.allclose(found, unit(row - means["global"]))


def test_a_static_transform_takes_the_given_means_never_the_rows_own() -> None:
    x, _, _, languages = two_languages()
    other = two_languages(seed=5)[0]
    means = static_means(other, languages)
    moved = transform(x, ENDS, {"centre": "static", "by": "script"}, None, languages, means)
    keys = np.where(languages == "en", "latin", "cyrillic")
    np.testing.assert_allclose(moved, unit(x.astype(np.float64) - np.stack([means[k] for k in keys])), atol=1e-6)
    ties = np.array(["cyrillic"] * len(x))  # a tie takes the Cyrillic mean under `language`
    tied = transform(x, ENDS, {"centre": "static", "by": "language"}, None, ties, means)
    np.testing.assert_allclose(tied, unit(x.astype(np.float64) - means["cyrillic"]), atol=1e-6)


def test_the_labels_come_from_the_titles_by_the_pattern() -> None:
    titles = np.array(["01-t01-en", "02-t02-uk"])
    topics, languages = labels(titles, np.array([0, 0, 1]), r"^(?P<nn>\d{2})-(?P<topic>t\d{2})-(?P<lang>en|uk|ru)$")
    assert topics.tolist() == ["t01", "t01", "t02"] and languages.tolist() == ["en", "en", "uk"]
    with pytest.raises(SystemExit, match="1 titles"):
        labels(np.array(["01-t01-en", "other"]), np.array([0, 1]), r"^(?P<nn>\d{2})-(?P<topic>t\d{2})-(?P<lang>en)$")
