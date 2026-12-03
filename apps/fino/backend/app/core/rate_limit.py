"""محدد معدل بسيط داخل العملية (in-process) لحماية تسجيل الدخول.

ملاحظة: هذا الحد داخل العملية الواحدة؛ عند تشغيل عدة عمال (workers) يلزم حد مشترك
(Redis أو proxy). الاستعمال: `limiter.check(key)` يرمي RateLimitExceeded، و
`limiter.record_failure(key)` و`limiter.reset(key)`.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


class RateLimitExceeded(Exception):
    """تم تجاوز الحد المسموح."""


@dataclass
class _Bucket:
    failures: int = 0
    first_failure_at: float = field(default_factory=time.monotonic)
    blocked_until: float = 0.0


class RateLimiter:
    """حظر مؤقت بعد عدد محددة من الإخفاقات خلال نافذة زمنية."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 300, block_seconds: int = 900) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.block_seconds = block_seconds
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def _bucket(self, key: str) -> _Bucket:
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = _Bucket()
            self._buckets[key] = bucket
        return bucket

    def check(self, key: str) -> None:
        """رمي استثناء إذا كان المفتاح محظورًا حاليًا."""
        with self._lock:
            bucket = self._bucket(key)
            now = time.monotonic()
            if bucket.blocked_until > now:
                remaining = int(bucket.blocked_until - now)
                raise RateLimitExceeded(
                    f"تم تجاوز عدد المحاولات المسموح. حاول بعد {remaining} ثانية"
                )
            if bucket.failures and now - bucket.first_failure_at > self.window_seconds:
                bucket.failures = 0
                bucket.first_failure_at = now

    def record_failure(self, key: str) -> None:
        """تسجيل إخفاق وتفعيل الحظر عند تجاوز الحد."""
        with self._lock:
            bucket = self._bucket(key)
            now = time.monotonic()
            if now - bucket.first_failure_at > self.window_seconds:
                bucket.failures = 0
                bucket.first_failure_at = now
            bucket.failures += 1
            if bucket.failures >= self.max_failures:
                bucket.blocked_until = now + self.block_seconds

    def reset(self, key: str) -> None:
        """مسح العدّاد بعد نجاح المصادقة."""
        with self._lock:
            self._buckets.pop(key, None)

    def purge_expired(self) -> None:
        """تنظيف الدلاء المنتهية (يُستدعى دوريًا)."""
        now = time.monotonic()
        with self._lock:
            for key in [
                key
                for key, bucket in self._buckets.items()
                if bucket.blocked_until < now and now - bucket.first_failure_at > self.window_seconds
            ]:
                self._buckets.pop(key, None)


login_limiter = RateLimiter(max_failures=5, window_seconds=300, block_seconds=900)

# خنق كتابة أحداث التدقيق المتكررة (تفادي إغراق السجل بعد الحظر)
_audit_throttle: dict[str, float] = {}
_audit_lock = threading.Lock()


def should_log_audit(key: str, *, interval_seconds: int = 60) -> bool:
    """السماح بكتابة الحدث مرة واحدة لكل نافذة زمنية لكل مفتاح."""
    now = time.monotonic()
    with _audit_lock:
        last = _audit_throttle.get(key)
        if last is not None and now - last < interval_seconds:
            return False
        _audit_throttle[key] = now
        if len(_audit_throttle) > 1000:
            stale = [k for k, v in _audit_throttle.items() if now - v > interval_seconds]
            for key_to_drop in stale:
                _audit_throttle.pop(key_to_drop, None)
        return True

# حد مستقل لكل عنوان IP: يمنع محاولات ت nombres متغيّرة من نفس المصدر
ip_limiter = RateLimiter(max_failures=15, window_seconds=300, block_seconds=900)
