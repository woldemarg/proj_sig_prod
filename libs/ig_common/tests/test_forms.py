"""The prototype's own cases for its word functions, on invented names (03 §10 unit;
`v4_entity_bridges/tests/test_entities.py`), and the Cyrillic rules of 03 §3.2 (PL-113) on common words; the table of
examples is `services/entity/tests/test_keys.py`'s."""

import unicodedata

from ig_common.forms import (
    ARTICLE,
    EDGE_PUNCT,
    NUMBER,
    POSSESSIVE,
    WORD,
    canon,
    lemma,
    lemmas,
    plain,
    word_grams,
    words,
)


def test_canon_normalises_surface_forms() -> None:
    assert canon("  The   Velto Marrow ") == "velto marrow" and canon('"Quen Ardis",') == "quen ardis"
    assert canon("An Orrel Ltd.") == "orrel ltd" and canon("a") == "a" and canon("...") == ""


def test_one_word_form_serves_forms_texts_and_questions() -> None:
    assert words("Bransk, Q.V.") == words(canon("Bransk, Q.V.")) == "bransk q.v"
    assert words("Tavi Ormund's band") == "tavi ormund band"
    assert "tavi ormund" in word_grams("Who is Tavi Ormund's wife?")


def test_word_grams_hold_up_to_six_words_and_never_cross_a_line() -> None:
    assert "t1 word1" not in word_grams("T1\nword1 common")  # the title stays apart from the text
    grams = word_grams("one two three four five six seven")
    assert "one two three four five six" in grams and "one two three four five six seven" not in grams
    assert word_grams("one two three", 2) == {"one", "two", "three", "one two", "two three"}


def test_numbers_are_recognised_as_such() -> None:
    assert all(NUMBER.fullmatch(words(text)) for text in ("2.5", "1961", "12:30"))
    assert not NUMBER.fullmatch(words("1961 album"))


def test_text_without_a_cyrillic_letter_keeps_the_prototype_s_forms() -> None:
    # the Cyrillic rules' characters, in Latin text
    text = "  «Quen» D’Arvelle`s “Velto” cafe\u0301\u0482 n′x\nThe Orrel's "
    assert canon(text) == ARTICLE.sub("", EDGE_PUNCT.sub("", " ".join(text.lower().split()))).strip()
    assert words(text) == " ".join(WORD.findall(POSSESSIVE.sub("", text.lower()))) and lemmas(text) == text


def test_a_cyrillic_token_takes_one_unicode_form_and_one_apostrophe_and_a_key_loses_its_quotes() -> None:
    assert canon(unicodedata.normalize("NFD", "«Йосип „Ярий“»")) == "йосип ярий"  # й decomposed, then composed
    variants = ("’", "ʼ", "‘", "′", "`", "'")
    assert {words(f"Об{a}єднання") for a in variants} == {"об'єднання"}  # one word, whichever apostrophe
    assert {canon(f"об{a}єднання") for a in variants} == {"об'єднання"}
    assert canon("смартфона«Ліра»") == "смартфона ліра" and canon('ТОВ "Ліра"') == canon("ТОВ «Ліра»") == "тов ліра"
    assert words(canon("«Ліра»-2")) in word_grams("Модель «Ліра»-2 вийшла.")  # a quote keeps two words apart


def test_a_cyrillic_lemma_follows_its_chain_to_a_fixed_point_or_to_a_cycle_s_smallest_form() -> None:
    assert lemma("були") == lemma("бути") == "бут"  # three steps to the fixed point
    assert {lemma(word) for word in ("снимок", "снимка", "снимков")} == {"снимка"}  # a cycle of two forms
    assert lemma("ормундовым") == "ормундов"  # unknown to both dictionaries: ы sends it to the Russian one
    assert lemma("є") == "є" and lemma(lemma("вербицьким")) == lemma("вербицьким") == "вербицький"
    assert lemmas("Q.V. зустрів 1990") == "Q.V. " + lemma("зустрів") + " 1990"  # only words with a Cyrillic letter


def test_case_forms_of_a_cyrillic_name_meet_in_words_and_in_a_question_s_grams() -> None:
    assert words("Остапа Вербицького") == words("Остапом Вербицьким") == "остап вербицький"
    assert plain("Остапом Вербицьким!") == "остапом вербицьким"  # the words before their lemmas
    assert words("Остапа Вербицького") in word_grams("Що відомо про розмову з Остапом Вербицьким?")
