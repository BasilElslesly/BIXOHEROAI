"""Arabic text utilities: normalize Arabic-Indic digits and parse numbers."""

from __future__ import annotations

# Arabic-Indic digits (٠-٩, U+0660..U+0669) mapped to Latin digits (0-9).
_ARABIC_INDIC_TO_LATIN = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalize_arabic_digits(text: str) -> str:
    """Convert Arabic-Indic digits (٠-٩) to Latin digits (0-9) inside a text.

    All other characters (letters, punctuation, whitespace) are left unchanged.
    """
    return text.translate(_ARABIC_INDIC_TO_LATIN)


def arabic_to_int(text: str) -> int:
    """Convert an Arabic-Indic (or Latin) digit string to an int.

    Raises ValueError when the text is empty or not a valid integer string.
    """
    if not text:
        raise ValueError("النص فارغ: لا يمكن تحويله إلى عدد صحيح")
    return int(normalize_arabic_digits(text))
