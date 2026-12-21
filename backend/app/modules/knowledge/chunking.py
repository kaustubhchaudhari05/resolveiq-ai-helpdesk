"""Splits a document's (normalised) text into chunks for embedding. Deterministic:
the same text always gives the same chunks.

1. Paragraphs are the text between blank lines.
2. A paragraph longer than CHUNK_TARGET_CHARS is cut into pieces: at the last
   sentence end in the window, else at the last space, else hard.
3. Consecutive pieces are joined while the chunk stays within CHUNK_TARGET_CHARS.
4. Every chunk but the first also starts up to CHUNK_OVERLAP_CHARS earlier (at a
   word start), so text on a boundary is in both chunks.

Each chunk's text is exactly `text[start:end]`, so a citation can point to the
place in the document it came from.
"""

import re
from dataclasses import dataclass

CHUNK_TARGET_CHARS = 1000
CHUNK_OVERLAP_CHARS = 150
CHUNK_MAX_CHARS = CHUNK_TARGET_CHARS + CHUNK_OVERLAP_CHARS
# A sentence cut is only used if it keeps at least this much of the window.
_MIN_CUT_CHARS = CHUNK_TARGET_CHARS // 2

_PARAGRAPH = re.compile(r"\S(?:.*?\S)?(?=\n\s*\n|\s*\Z)", re.DOTALL)
_SENTENCE_END = re.compile(r"[.!?…](?=\s)|\n")


@dataclass(frozen=True)
class Chunk:
    index: int
    start: int
    end: int
    text: str


def _paragraphs(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _PARAGRAPH.finditer(text)]


def _skip_space(text: str, position: int, end: int) -> int:
    while position < end and text[position].isspace():
        position += 1
    return position


def _cut(text: str, start: int, end: int) -> int:
    """End of the next piece of text[start:end], at most CHUNK_TARGET_CHARS long."""
    limit = start + CHUNK_TARGET_CHARS
    if end <= limit:
        return end
    window = text[start:limit]
    sentence_ends = [m.end() for m in _SENTENCE_END.finditer(window)]
    best = max((e for e in sentence_ends if e >= _MIN_CUT_CHARS), default=None)
    if best is None:
        space = window.rfind(" ")
        best = space if space >= _MIN_CUT_CHARS else CHUNK_TARGET_CHARS
    cut = start + best
    # Never end a piece on whitespace.
    while cut > start + 1 and text[cut - 1].isspace():
        cut -= 1
    return cut


def _pieces(text: str) -> list[tuple[int, int]]:
    pieces: list[tuple[int, int]] = []
    for start, end in _paragraphs(text):
        position = start
        while position < end:
            cut = _cut(text, position, end)
            pieces.append((position, cut))
            position = _skip_space(text, cut, end)
    return pieces


def _overlap_start(text: str, previous_start: int, start: int) -> int:
    """A word start at most CHUNK_OVERLAP_CHARS before `start` (not before the
    previous chunk), or `start` itself."""
    earliest = max(previous_start, start - CHUNK_OVERLAP_CHARS)
    for position in range(earliest, start):
        if not text[position].isspace() and (position == 0 or text[position - 1].isspace()):
            return position
    return start


def chunk_text(text: str) -> list[Chunk]:
    spans: list[tuple[int, int]] = []
    for start, end in _pieces(text):
        if spans and end - spans[-1][0] <= CHUNK_TARGET_CHARS:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))

    chunks: list[Chunk] = []
    previous_start = 0
    for index, (start, end) in enumerate(spans):
        if index > 0:
            start_with_overlap = _overlap_start(text, previous_start, start)
        else:
            start_with_overlap = start
        previous_start = start
        chunks.append(Chunk(index, start_with_overlap, end, text[start_with_overlap:end]))
    return chunks
