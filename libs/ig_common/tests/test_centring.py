"""A growth profile's per-script centring (04 §3.3, step 3c): a text's script, from its letters, and the mean its
vector loses."""

import numpy as np
from ig_common.centring import centred, script


def test_a_text_s_script_is_the_one_most_of_its_letters_are_written_in() -> None:
    assert script("abc déf") == "LATIN" and script("абв ґії") == "CYRILLIC" and script("αβγ") == "GREEK"
    assert script("abcd ааа і") == "LATIN" and script("abc аааі") == "CYRILLIC"  # by count
    assert script("ab аб") == "LATIN" and script("аб ab") == "CYRILLIC"  # a tie: the script met first
    assert script("12, 3.4 — %") == "" and script("") == ""  # no letters


def test_a_vector_loses_its_script_s_mean_or_else_the_means_average_and_comes_back_to_unit_length() -> None:
    held = {"LATIN": [1.0, 0.0], "CYRILLIC": [0.0, 3.0]}
    vectors = np.array([[2.0, 0.0], [0.0, 5.0], [0.5, 2.5], [1.5, 1.5], [1.0, 0.0]])
    texts = ["abc", "абв", "αβγ", "12", "xyz"]  # another script and no letters lose the average [0.5, 1.5]
    assert centred(vectors, texts, held).tolist() == [[1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [1.0, 0.0], [0.0, 0.0]]
    assert centred(vectors, texts, None) is vectors and centred(vectors[:0], [], held).shape == (0, 2)  # as given
