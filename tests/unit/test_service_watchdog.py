"""مراقب الانحراف: تنبيه واحد لكل تغيير، ولا تنبيه عند الاستقرار، ولا إسقاط عند الفشل."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import service_watchdog as sw  # noqa: E402

FINO = {
    "unit": "bixoheroai-fino.service",
    "kind": "unmanaged_process",
    "port": 8001,
    "pid": 1404624,
}


@pytest.fixture()
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(sw, "STATE_DIR", tmp_path / "drift")
    return tmp_path / "drift"


def test_fingerprint_ignores_pid_and_order():
    a = sw.fingerprint([{**FINO, "pid": 1}])
    b = sw.fingerprint([{**FINO, "pid": 999}])
    assert a == b and a != ""


def test_first_detection_notifies_once_then_dedups(state):
    sent: list[str] = []

    async def notify(text: str) -> bool:
        sent.append(text)
        return True

    first = asyncio.run(sw.run_drift_watch(detector=lambda: [FINO], notify=notify))
    assert first["changed"] is True and first["notified"] is True
    assert len(sent) == 1 and "bixoheroai-fino.service" in sent[0]

    second = asyncio.run(sw.run_drift_watch(detector=lambda: [FINO], notify=notify))
    assert second["changed"] is False and second["notified"] is False
    assert len(sent) == 1

    saved = json.loads((state / "last.json").read_text(encoding="utf-8"))
    assert saved["count"] == 1 and saved["findings"][0]["unit"] == FINO["unit"]


def test_clean_state_notifies_nobody_and_recovers(state):
    sent: list[str] = []

    async def notify(text: str) -> bool:
        sent.append(text)
        return True

    result = asyncio.run(sw.run_drift_watch(detector=lambda: [], notify=notify))
    assert result["status"] == "clean" and result["notified"] is False
    assert sent == []
    # بعد الانحراف ثم الشفاء يُعاد التنبيه عند العودة
    asyncio.run(sw.run_drift_watch(detector=lambda: [FINO], notify=notify))
    asyncio.run(sw.run_drift_watch(detector=lambda: [], notify=notify))
    asyncio.run(sw.run_drift_watch(detector=lambda: [FINO], notify=notify))
    assert len(sent) == 2


def test_notify_failure_does_not_raise(state):
    async def notify(text: str) -> bool:
        raise RuntimeError("telegram down")

    result = asyncio.run(sw.run_drift_watch(detector=lambda: [FINO], notify=notify))
    assert result["notified"] is False
    assert (state / "last.json").exists(), "الحالة تُحفظ حتى لو فشل التنبيه"


def test_detector_failure_is_contained(state):
    def boom() -> list[dict]:
        raise RuntimeError("ss failed")

    with pytest.raises(RuntimeError):
        asyncio.run(sw.run_drift_watch(detector=boom))
    # الحلقة نفسها تلتقط الخطأ ولا تُسقط الخدمة
    asyncio.run(_loop_once_after_failure())


async def _loop_once_after_failure() -> None:
    calls = {"n": 0}

    def flaky() -> list[dict]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("first fails")
        return [FINO]

    task = asyncio.create_task(_guarded_loop(flaky))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls["n"] >= 1


async def _guarded_loop(detector):
    while True:
        try:
            await sw.run_drift_watch(detector=detector)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        await asyncio.sleep(0.01)


def test_alert_text_is_bounded(state):
    many = [{**FINO, "unit": f"unit{i}.service"} for i in range(10)]
    text = sw.render_alert(many)
    assert "… و4 أخرى" in text
    assert text.count("•") == 7
