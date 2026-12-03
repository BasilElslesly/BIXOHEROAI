"""Unit tests for app.arabic_words (Arabic word counting)."""

import pytest

from app import arabic_words


def test_counts_normal_arabic_text():
    assert arabic_words.count_arabic_words("مرحبًا بالعالم") == 2


def test_counts_with_punctuation_and_multiple_spaces():
    # Commas, question marks and multiple spaces must not inflate the count.
    assert arabic_words.count_arabic_words("السلام،    عليكم!  كيف حالك؟") == 4


def test_counts_with_diacritics():
    assert arabic_words.count_arabic_words("بِسْمِ اللَّهِ الرَّحْمَنِ") == 3


def test_empty_text_returns_zero():
    assert arabic_words.count_arabic_words("") == 0


def test_whitespace_only_returns_zero():
    assert arabic_words.count_arabic_words("   \n\t ") == 0


def test_ignores_non_arabic_tokens():
    assert arabic_words.count_arabic_words("hello 123 world") == 0


def test_mixed_text_counts_only_arabic_words():
    assert arabic_words.count_arabic_words("مرحبا hello ٥١٢ عالم") == 2


def test_rejects_non_string_input():
    with pytest.raises(TypeError):
        arabic_words.count_arabic_words(123)  # type: ignore[arg-type]
