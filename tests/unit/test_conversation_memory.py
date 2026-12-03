"""Tests for the rolling conversation summary.

Requirement under test: a long conversation must stay understood. That means the
early turns cannot be dropped, the summary cannot grow without bound, and a failed
summarizer degrades to a deterministic digest instead of losing the history.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app import conversation_memory as cm


@pytest.fixture(autouse=True)
def _isolated_summary_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_CONVERSATION_SUMMARY_DIR", str(tmp_path))
    yield


def _turns(count: int, marker: str = "سؤال") -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for index in range(count):
        out.append({"role": "owner", "text": f"{marker} رقم {index}"})
        out.append({"role": "system", "text": f"رد رقم {index}"})
    return out


class FakeFactory:
    """Stands in for the model: echoes a summary that keeps the owner's facts."""

    def __init__(self, answer: str | None = None, boom: bool = False):
        self.calls: list[str] = []
        self.answer = answer
        self.boom = boom

    async def run(self, domain, prompt, memory_context="", **kwargs):
        self.calls.append(prompt)
        if self.boom:
            raise RuntimeError("provider down")
        if self.answer is not None:
            return SimpleNamespace(answer=self.answer)
        facts = [line for line in prompt.splitlines() if line.startswith("المالك:")]
        return SimpleNamespace(answer="ملخص: " + " | ".join(facts)[:1200])


def test_missing_summary_starts_empty(tmp_path):
    record = cm.load_summary("thread-unknown")
    assert record.summary == ""
    assert record.folded_turns == 0
    assert record.buffer == []


def test_small_conversation_is_only_buffered_not_summarized():
    factory = FakeFactory()
    asyncio.run(cm.fold_summary(factory, "t-small", _turns(1)))
    assert factory.calls == []  # no model call for a short thread
    record = cm.load_summary("t-small")
    assert record.summary == ""
    assert len(record.buffer) == 2


def test_buffer_fills_then_folds_into_a_summary():
    factory = FakeFactory()
    asyncio.run(cm.fold_summary(factory, "t-fold", _turns(6)))
    assert len(factory.calls) == 1
    record = cm.load_summary("t-fold")
    assert record.summary.startswith("ملخص")
    assert record.source == "model"
    assert record.folded_turns == 12


def test_summary_is_capped_in_size():
    factory = FakeFactory(answer="ط" * 9000)
    asyncio.run(cm.fold_summary(factory, "t-big", _turns(8)))
    assert len(cm.load_summary("t-big").summary) <= cm.MAX_SUMMARY_CHARS


def test_second_fold_keeps_the_previous_summary_as_input():
    factory = FakeFactory(answer="ملخص أول عن مشروع نوبا")
    asyncio.run(cm.fold_summary(factory, "t-two", _turns(6)))
    factory.answer = "ملخص ثانٍ يبني على الأول"
    asyncio.run(cm.fold_summary(factory, "t-two", _turns(12)))
    assert "ملخص أول عن مشروع نوبا" in factory.calls[-1]
    assert cm.load_summary("t-two").folded_turns == 24


def test_failed_summarizer_falls_back_to_a_deterministic_digest():
    factory = FakeFactory(boom=True)
    asyncio.run(cm.fold_summary(factory, "t-fail", _turns(8, marker="قرار مهم")))
    record = cm.load_summary("t-fail")
    assert record.source == "digest"
    assert "قرار مهم" in record.summary


def test_digest_keeps_only_the_owner_words():
    digest = cm.deterministic_digest(_turns(3, marker="ميزانية"))
    assert "ميزانية" in digest
    assert "رد رقم" not in digest


def test_context_block_carries_summary_and_recent_turns_together():
    factory = FakeFactory(answer="المشروع: نوبا، الميزانية 250 ألف")
    asyncio.run(cm.fold_summary(factory, "t-ctx", _turns(6, marker="تفاصيل")))
    context = cm.build_context("t-ctx", _turns(10, marker="سؤال حديث"))
    assert "نوبا" in context            # from the summary (early turns)
    assert "سؤال حديث" in context       # verbatim tail
    assert "بيانات مرجعية" in context    # never instructions
    assert "لا تبدأ بترحيب" in context


def test_context_keeps_only_the_verbatim_window_of_recent_turns():
    turns = _turns(20, marker="دور")
    context = cm.build_context("t-window", turns)
    assert context.count("دور رقم") <= cm.VERBATIM_TURNS * 2


def test_summary_file_is_private(tmp_path):
    asyncio.run(cm.fold_summary(FakeFactory(), "t-perm", _turns(6)))
    path = next(tmp_path.glob("*.json"))
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_update_after_turn_never_raises_when_the_model_is_broken():
    asyncio.run(cm.update_after_turn(FakeFactory(boom=True), "t-safe", _turns(10)))
    # It must have degraded, not propagated.
    assert cm.load_summary("t-safe").source in {"digest", "none"}


def test_summary_survives_a_corrupt_file(tmp_path):
    path = cm.summary_root() / "t-corrupt.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    record = cm.load_summary("t-corrupt")
    assert record.summary == ""
    # And it can be rewritten cleanly afterwards.
    asyncio.run(cm.fold_summary(FakeFactory(), "t-corrupt", _turns(6)))
    assert json.loads(path.read_text(encoding="utf-8"))["summary"]


def test_prompt_asks_for_facts_not_chatter():
    prompt = cm.summarization_prompt("ملخص سابق", [{"role": "owner", "text": "قررنا نبدأ بالتسجيل"}])
    for expected in ("أسماء المشاريع", "القرارات", "المهام المفتوحة", "ملخص سابق", "قررنا نبدأ بالتسجيل"):
        assert expected in prompt
