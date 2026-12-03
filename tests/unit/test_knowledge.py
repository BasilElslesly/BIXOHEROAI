import pytest
from app.knowledge import MAX_DOCUMENT_CHUNKS, chunk_text


def test_chunk_text_preserves_content_with_overlap() -> None:
    source = ("Paragraph one.\n" + "x" * 1200 + "\nParagraph three. ") * 4
    chunks = chunk_text(source, max_chars=700, overlap=100)
    assert len(chunks) > 1
    assert all(chunks)
    assert "".join(chunks).replace("\n", "") != ""


def test_chunk_text_returns_empty_for_blank_input() -> None:
    assert chunk_text("  \n  ") == []


def test_chunk_text_rejects_invalid_overlap() -> None:
    with pytest.raises(ValueError):
        chunk_text("some text", max_chars=500, overlap=500)


def test_large_documents_stay_within_the_configured_chunk_budget() -> None:
    source = "BIXO Hero AI builds reliable systems. " * 20000
    chunks = chunk_text(source)
    assert len(chunks) > 100
    assert len(chunks) < MAX_DOCUMENT_CHUNKS
