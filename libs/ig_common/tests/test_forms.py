"""The prototype's own cases for its word functions (03 §10 unit; `v4_entity_bridges/tests/test_entities.py`)."""

from ig_common.forms import NUMBER, canon, word_grams, words


def test_canon_normalises_surface_forms() -> None:
    assert canon("  The   United States ") == "united states" and canon('"Barack Obama",') == "barack obama"
    assert canon("An Apple Inc.") == "apple inc" and canon("a") == "a" and canon("...") == ""


def test_one_word_form_serves_forms_texts_and_questions() -> None:
    assert words("Washington, D.C.") == words(canon("Washington, D.C.")) == "washington d.c"
    assert words("John Lennon's band") == "john lennon band"
    assert "john lennon" in word_grams("Who is John Lennon's wife?")


def test_word_grams_hold_up_to_six_words_and_never_cross_a_line() -> None:
    assert "t1 word1" not in word_grams("T1\nword1 common")  # the title stays apart from the text
    grams = word_grams("one two three four five six seven")
    assert "one two three four five six" in grams and "one two three four five six seven" not in grams
    assert word_grams("one two three", 2) == {"one", "two", "three", "one two", "two three"}


def test_numbers_are_recognised_as_such() -> None:
    assert all(NUMBER.fullmatch(words(text)) for text in ("2.5", "1961", "12:30"))
    assert not NUMBER.fullmatch(words("1961 album"))
