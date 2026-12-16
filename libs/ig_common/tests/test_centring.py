"""A growth profile's per-script centring (04 §3.3, step 3c): a text's script, from its letters, and the mean it
loses."""

from ig_common.centring import means, script

HELD = {"LATIN": [1.0, 0.0], "CYRILLIC": [0.0, 3.0]}


def test_a_text_s_script_is_the_one_most_of_its_letters_are_written_in() -> None:
    assert script("abc déf") == "LATIN" and script("абв ґії") == "CYRILLIC" and script("αβγ") == "GREEK"
    assert script("abcd ааа і") == "LATIN" and script("abc аааі") == "CYRILLIC"  # by count
    assert script("ab аб") == "LATIN" and script("аб ab") == "CYRILLIC"  # a tie: the script met first
    assert script("12, 3.4 — %") == "" and script("") == ""  # no letters


def test_a_text_loses_its_script_s_mean_and_one_of_another_script_or_without_letters_the_means_average() -> None:
    assert means(["abc", "абв", "αβγ", "12"], HELD) == [[1.0, 0.0], [0.0, 3.0], [0.5, 1.5], [0.5, 1.5]]
    assert means([], HELD) == []
