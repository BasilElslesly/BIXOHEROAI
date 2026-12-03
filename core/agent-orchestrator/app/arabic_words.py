"""Arabic word counting utilities for text analysis."""

from __future__ import annotations

import re

# Arabic letters: hamza..ghain (U+0621-U+063A), feh..yeh (U+0641-U+064A),
# extended letters (U+0671-U+06D3) and Persian/Urdu-style extensions (U+06FA-U+06FF).
_ARABIC_LETTER_RE = re.compile(
    r"[\u0621-\u063A\u0641-\u064A\u0671-\u06D3\u06FA-\u06FF]"
)


def count_arabic_words(text: str) -> int:
    """Count Arabic words inside ``text``.

    A word is any whitespace-separated token that contains at least one Arabic
    letter. Punctuation attached to a word (e.g. "مرحبًا،") and diacritics
    stay part of the same token, so they do not inflate the count. Empty text,
    whitespace-only text and non-Arabic tokens all yield 0.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    tokens = text.split()
    return sum(1 for token in tokens if _ARABIC_LETTER_RE.search(token))
