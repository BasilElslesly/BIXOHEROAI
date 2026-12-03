"""أخطاء FINO المشتركة."""

from __future__ import annotations


class FinoError(Exception):
    """خطأ أعمال متوقع — يُترجم إلى استجابة 400 في طبقة الـ API."""
