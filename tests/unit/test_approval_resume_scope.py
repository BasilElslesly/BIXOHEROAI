"""بوابة الموافقة: المالك يستأنف BIXO/VIRA/NIRO فقط، لا مواضيع أخرى."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app.main import APPROVAL_RESUMABLE_PREFIXES  # noqa: E402


def test_review_and_execution_threads_are_resumable():
    for prefix in ("bixo:basil:", "vira:basil:", "niro:basil:", "basillio:basil:"):
        assert prefix in APPROVAL_RESUMABLE_PREFIXES


def test_other_scopes_are_not_resumable():
    allowed = ("bixo:basil:t1", "vira:basil:t2", "niro:basil:t3", "basillio:basil:t8")
    denied = ("diva:basil:t4", "vira:guest:t5", "bixo:other:t6", "niro:", "t7")
    assert all(tid.startswith(APPROVAL_RESUMABLE_PREFIXES) for tid in allowed)
    assert not any(tid.startswith(APPROVAL_RESUMABLE_PREFIXES) for tid in denied)
