"""Unit tests for app.text_utils (Arabic digit normalization and parsing)."""

import pytest

from app import text_utils


def test_normalize_mixed_text_converts_arabic_digits_only():
    result = text_utils.normalize_arabic_digits("سعر ١٢٣ جنيه في ٢٠٢٦")
    assert result == "سعر 123 جنيه في 2026"
    # Arabic letters must stay untouched.
    assert "سعر" in result and "جنيه" in result


def test_normalize_pure_arabic_digits():
    assert text_utils.normalize_arabic_digits("٠١٢٣٤٥٦٧٨٩") == "0123456789"


def test_normalize_text_without_digits_is_unchanged():
    assert text_utils.normalize_arabic_digits("hello world") == "hello world"


def test_arabic_to_int_converts_arabic_digits():
    assert text_utils.arabic_to_int("٤٢") == 42
    assert text_utils.arabic_to_int("٠") == 0


def test_arabic_to_int_accepts_latin_digits():
    assert text_utils.arabic_to_int("123") == 123


def test_arabic_to_int_empty_text_raises_value_error():
    with pytest.raises(ValueError):
        text_utils.arabic_to_int("")


def test_arabic_to_int_non_numeric_raises_value_error():
    with pytest.raises(ValueError):
        text_utils.arabic_to_int("١٢abc")
