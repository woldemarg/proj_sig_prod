"""The `recursive_char` chunker (02 §3.1): the prototype's splitter, langchain-text-splitters'
RecursiveCharacterTextSplitter with its defaults, ported so the image carries no LangChain. Lengths are characters; a
separator starts the piece after it; chunks are stripped; a chunk's start is found as the library's
`create_documents` finds it. `tests/test_splitter.py` compares the two on many texts (02 §10, criterion 5).

Attribution: the algorithm is LangChain's (MIT licence), from langchain-text-splitters 1.2.0."""

import re
from collections.abc import Sequence


def split(text: str, size: int, overlap: int, separators: Sequence[str]) -> list[tuple[str, int]]:
    """The chunks of `text`, each with its start in `text`, of at most `size` characters where a separator allows,
    consecutive ones sharing at most `overlap`; `separators` are tried in order, `""` splitting characters."""
    chunks, start, previous = [], 0, 0
    for chunk in _split(text, list(separators), size, overlap):
        start = text.find(chunk, max(0, start + previous - overlap))
        chunks.append((chunk, start))
        previous = len(chunk)
    return chunks


def _split(text: str, separators: list[str], size: int, overlap: int) -> list[str]:
    # the first separator the text holds; the ones after it split a piece that is still too long
    separator, finer = separators[-1], []
    for i, candidate in enumerate(separators):
        if not candidate or candidate in text:
            separator, finer = candidate, separators[i + 1 :] if candidate else []
            break
    chunks: list[str] = []
    short: list[str] = []
    for piece in _pieces(text, separator):
        if len(piece) < size:
            short.append(piece)
            continue
        chunks += _merge(short, size, overlap)
        short = []
        chunks += _split(piece, finer, size, overlap) if finer else [piece]
    return chunks + _merge(short, size, overlap)


def _pieces(text: str, separator: str) -> list[str]:
    """`text` cut before each `separator`, which starts the next piece; empty pieces dropped."""
    if not separator:
        return list(text)
    parts = re.split(f"({re.escape(separator)})", text)
    return [piece for piece in [parts[0]] + [parts[i] + parts[i + 1] for i in range(1, len(parts) - 1, 2)] if piece]


def _merge(pieces: list[str], size: int, overlap: int) -> list[str]:
    """Consecutive pieces joined into chunks of at most `size`, each chunk starting with up to `overlap` characters of
    the previous one's last pieces."""
    chunks: list[str] = []
    current: list[str] = []
    total = 0
    for piece in pieces:
        if current and total + len(piece) > size:
            chunks.append("".join(current).strip())
            while total > overlap or (total + len(piece) > size and total > 0):
                total -= len(current.pop(0))
        current.append(piece)
        total += len(piece)
    chunks.append("".join(current).strip())
    return [chunk for chunk in chunks if chunk]
