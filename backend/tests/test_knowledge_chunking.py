"""Chunking of knowledge document text (pure functions)."""

import itertools

import pytest

from app.modules.knowledge.chunking import (
    CHUNK_MAX_CHARS,
    CHUNK_OVERLAP_CHARS,
    CHUNK_TARGET_CHARS,
    Chunk,
    chunk_text,
)
from app.modules.knowledge.extraction import normalize_text


def sentence(n: int) -> str:
    return f"Sentence number {n} explains one step of the VPN token reset."


def paragraph(first: int, count: int) -> str:
    return " ".join(sentence(n) for n in range(first, first + count))


def check_invariants(text: str, chunks: list[Chunk]) -> None:
    """Every chunk is an exact, trimmed slice of the text within the size limit,
    chunks are in order, and together they cover every word."""
    assert [c.index for c in chunks] == list(range(len(chunks)))
    covered = [False] * len(text)
    for previous, chunk in zip([None, *chunks], chunks, strict=False):
        assert chunk.text == text[chunk.start : chunk.end]
        assert 0 < len(chunk.text) <= CHUNK_MAX_CHARS
        assert chunk.text == chunk.text.strip()
        if previous is not None:
            assert chunk.start >= previous.start
            assert chunk.end > previous.end
        for position in range(chunk.start, chunk.end):
            covered[position] = True
    assert all(covered[i] for i, char in enumerate(text) if not char.isspace())


def test_short_text_is_one_chunk() -> None:
    text = "Restart the router.\n\nThen reconnect."
    assert chunk_text(text) == [Chunk(0, 0, len(text), text)]


def test_empty_text_has_no_chunks() -> None:
    assert chunk_text("") == []


def test_small_paragraphs_are_joined_up_to_the_target() -> None:
    paragraphs = [paragraph(i * 4, 4) for i in range(10)]  # about 250 chars each
    text = "\n\n".join(paragraphs)
    chunks = chunk_text(text)

    check_invariants(text, chunks)
    assert len(chunks) > 1
    # Chunk boundaries (before the overlap) are paragraph boundaries.
    for chunk in chunks:
        assert text[chunk.end :].startswith("\n\n") or chunk.end == len(text)
    first = chunks[0]
    assert len(first.text) <= CHUNK_TARGET_CHARS
    assert first.text.count("\n\n") >= 1


def test_chunks_overlap_by_at_most_the_overlap() -> None:
    text = "\n\n".join(paragraph(i * 6, 6) for i in range(8))
    chunks = chunk_text(text)

    check_invariants(text, chunks)
    for previous, chunk in itertools.pairwise(chunks):
        overlap = previous.end - chunk.start
        assert 0 < overlap <= CHUNK_OVERLAP_CHARS
        # The overlap starts at a word.
        assert chunk.start == 0 or text[chunk.start - 1].isspace()


def test_long_paragraph_is_cut_at_sentence_ends() -> None:
    text = paragraph(0, 60)  # one paragraph of about 3,700 chars
    chunks = chunk_text(text)

    check_invariants(text, chunks)
    assert len(chunks) >= 4
    for chunk in chunks[:-1]:
        assert chunk.text.endswith(".")


def test_text_without_sentence_ends_is_cut_at_spaces() -> None:
    text = " ".join(f"word{n}" for n in range(600))
    chunks = chunk_text(text)

    check_invariants(text, chunks)
    for chunk in chunks:
        assert chunk.text.split()[0].startswith("word")
        assert chunk.text.split()[-1].startswith("word")
        assert text[chunk.end : chunk.end + 1] in ("", " ")


def test_text_without_spaces_is_cut_hard() -> None:
    text = "x" * 2500
    chunks = chunk_text(text)

    check_invariants(text, chunks)
    assert [len(c.text) for c in chunks] == [1000, 1000, 500]


def test_single_line_breaks_stay_inside_a_paragraph() -> None:
    text = "Step 1: open settings\nStep 2: choose VPN\nStep 3: reset"
    assert chunk_text(text) == [Chunk(0, 0, len(text), text)]


def test_chunking_is_deterministic() -> None:
    text = normalize_text("\n\n\n".join(paragraph(i * 7, 7) for i in range(20)))
    assert chunk_text(text) == chunk_text(text)


@pytest.mark.parametrize("size", [1, 999, 1000, 1001, 1150, 5000, 25_000])
def test_invariants_hold_for_many_sizes(size: int) -> None:
    words = " ".join(f"w{n}" + ("." if n % 9 == 8 else "") for n in range(size))
    text = normalize_text(words[:size].strip() or "x")
    paragraphs = normalize_text(text.replace("w5.", "w5.\n\n"))
    for candidate in (text, paragraphs):
        check_invariants(candidate, chunk_text(candidate))
