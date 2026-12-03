import pytest

from app.text_utils import arabic_to_int, normalize_arabic_digits


def test_normalize_mixed_text():
    text = "طلبي رقم ١٢ و 34 جاهز"
    assert normalize_arabic_digits(text) == "طلبي رقم 12 و 34 جاهز"


def test_normalize_pure_arabic_text_unchanged():
    text = "مرحبا بك في BIXO"
    assert normalize_arabic_digits(text) == text


def test_normalize_empty_text_returns_empty():
    assert normalize_arabic_digits("") == ""


def test_arabic_to_int_from_arabic_indic_digits():
    assert arabic_to_int("٤٢") == 42


def test_arabic_to_int_from_latin_digits():
    assert arabic_to_int("123") == 123


def test_arabic_to_int_empty_text_raises_value_error():
    with pytest.raises(ValueError):
        arabic_to_int("")


def test_arabic_to_int_non_numeric_text_raises_value_error():
    with pytest.raises(ValueError):
        arabic_to_int("ليس رقما")

