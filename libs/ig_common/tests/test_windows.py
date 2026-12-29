"""A passage's windows (libs/ig_common/src/ig_common/windows.py): where its sentences end, what joins a neighbour, and
how the runs of them follow one another."""

import pytest
from ig_common.windows import windows


def told(text: str, sentences: int = 1, step: int = 1, least: int = 1, most: int = 400) -> list[str]:
    return [text[start:end] for start, end in windows(text, sentences, step, least, most)]


def test_a_sentence_ends_at_its_mark_with_what_closes_it_and_at_a_line_break() -> None:
    assert told("One came. Was it «two?» No… three") == ["One came.", "Was it «two?»", "No…", "three"]
    assert told("A heading\n\n  A line, version 1.2 of it\r\nthe last ") == [
        "A heading",
        "A line, version 1.2 of it",
        "the last",
    ]
    assert told("„So.“ ‘Is it?’ No.") == ["„So.“", "‘Is it?’", "No."]


def test_a_text_without_a_mark_is_one_and_an_empty_one_has_none() -> None:
    assert told("no mark at all") == ["no mark at all"]
    assert told("") == told(" \n ") == []


def test_a_short_piece_joins_the_one_after_it_and_the_last_the_one_before() -> None:
    assert told("It was long enough here. Dr. Then another long one. The end.", least=10) == [
        "It was long enough here.",
        "Dr. Then another long one. The end.",
    ]
    assert told("Ten chars. Ten more..", least=10) == ["Ten chars.", "Ten more.."]  # the least is enough
    assert told("Short.", least=10) == ["Short."]


def test_short_lines_join_no_more_than_it_takes() -> None:
    lines = [f"line {at}" for at in range(7)]
    assert told("\n".join(lines), least=10) == ["line 0\nline 1", "line 2\nline 3", "line 4\nline 5\nline 6"]


def test_a_long_piece_is_cut_at_its_last_space_that_fits() -> None:
    assert told("aaa bbb ccc ddd", most=7) == ["aaa bbb", "ccc ddd"]
    assert told("aaa bbbb ccc", most=7) == ["aaa", "bbbb", "ccc"]
    assert told("abcdefghij kl", most=4) == ["abcd", "efgh", "ij", "kl"]  # with no space in reach, where it must


@pytest.mark.parametrize(
    ("sentences", "step", "found"),
    [
        (2, 1, ["A. B.", "B. C.", "C. D."]),
        (2, 2, ["A. B.", "C. D."]),
        (3, 2, ["A. B. C.", "C. D."]),  # the last one shorter, so that nothing is left out
        (4, 1, ["A. B. C. D."]),
        (5, 3, ["A. B. C. D."]),
    ],
)
def test_the_windows_cover_every_sentence(sentences: int, step: int, found: list[str]) -> None:
    assert told("A. B. C. D.", sentences, step) == found


def test_a_step_that_would_leave_a_sentence_out_is_refused() -> None:
    with pytest.raises(ValueError):
        told("A. B.", 1, 2)
