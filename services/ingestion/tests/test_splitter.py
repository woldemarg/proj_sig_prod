"""The `recursive_char` splitter against the prototype's: langchain-text-splitters' RecursiveCharacterTextSplitter
(the dev dependency, pinned), on synthetic texts, at the parity profile's size and at sizes that stress the merge."""

import random

import pytest
from ig_ingestion.splitter import split
from langchain_text_splitters import RecursiveCharacterTextSplitter

SEPARATORS = ["\n\n", "\n", " ", ""]


def texts(seed: int, count: int) -> list[str]:
    """Words of random letters (some long, some not Latin) joined by spaces, line and paragraph breaks, runs of
    whitespace and tabs, with whitespace at the ends now and then."""
    rng = random.Random(seed)
    letters = "abcdefghijklmnopqrstuvwxyzäßéжщ"
    joins = [" "] * 12 + ["\n"] * 3 + ["\n\n", "  ", "\t", " \n", "\n\n\n", ". "]
    out = []
    for _ in range(count):
        words = [
            "".join(rng.choice(letters) for _ in range(rng.choice([1, 3, 5, 8, 13, 40, 300])))
            for _ in range(rng.randrange(0, 600))
        ]
        text = "".join(word + rng.choice(joins) for word in words)
        out.append(rng.choice(["", " ", "\n"]) + text + rng.choice(["", " ", "\n\n"]))
    return out


@pytest.mark.parametrize(("size", "overlap"), [(1024, 128), (200, 40), (50, 0), (30, 29), (7, 3)])
def test_the_chunks_and_their_starts_are_the_prototype_splitters(size: int, overlap: int) -> None:
    reference = RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap, add_start_index=True)
    for text in texts(size, 60) + ["", " \n ", "x" * (3 * size), "a\n\nb\nc d"]:
        expected = [(d.page_content, d.metadata["start_index"]) for d in reference.create_documents([text])]
        chunks = split(text, size, overlap, SEPARATORS)
        assert chunks == expected, text[:40]
        assert all(text[start : start + len(chunk)] == chunk for chunk, start in chunks)


def test_separators_of_the_profile_are_used_in_their_order() -> None:
    text = "one;two;three|four;five|six"
    reference = RecursiveCharacterTextSplitter(chunk_size=9, chunk_overlap=0, separators=["|", ";"])
    assert [chunk for chunk, _ in split(text, 9, 0, ["|", ";"])] == reference.split_text(text)
