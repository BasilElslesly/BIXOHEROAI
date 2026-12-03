"""Tests for the unified memory fabric and the task orchestration board.

The tests run against the real Postgres database when it is reachable, and skip
otherwise, because the fabric is a database-backed behaviour, not a pure
function.
"""

from __future__ import annotations

import os

import pytest

from shared.memory import (
    claim_signature,
    create_task,
    detect_conflicts,
    dispatch_tasks,
    ensure_schema,
    extract_subject,
    get_item,
    get_task,
    identify_project,
    list_conflicts,
    list_items,
    recall_context,
    record_outcome,
    resolve_conflict,
    task_events,
    topic_key_for,
    update_task,
    update_validity,
    write_item,
)

from tests.unit import testdb  # noqa: E402

# المرحلة C3: قاعدة أوفية فريدة لكل جلسة — صفر مساس بقاعدة الإنتاج.
DATABASE_URL = testdb.create_ephemeral("tmp_memfabric_test")


@pytest.fixture(scope="module")
def fabric():
    import asyncio
    asyncio.run(ensure_schema(DATABASE_URL))
    yield DATABASE_URL
    testdb.drop_ephemeral(DATABASE_URL)


class TestMemoryTypes:
    async def test_every_memory_type_is_accepted(self, fabric):
        for memory_type in ("working", "episodic", "semantic", "procedural"):
            item = await write_item(
                fabric,
                memory_type=memory_type,
                content=f"محتوى تجريبي لنوع {memory_type}",
                topic=f"test-{memory_type}-{os.getpid()}",
                project="unit_test",
                confidence="unreviewed",
            )
            assert item["memory_type"] == memory_type
            fetched = await get_item(fabric, item["id"])
            assert fetched is not None
            assert fetched["project"] == "unit_test"
            assert fetched["validity"] == "valid"

    async def test_unknown_type_is_rejected(self, fabric):
        with pytest.raises(ValueError):
            await write_item(fabric, memory_type="nonsense", content="x")

    async def test_empty_content_is_rejected(self, fabric):
        with pytest.raises(ValueError):
            await write_item(fabric, memory_type="semantic", content="   ")


class TestProvenanceAndValidity:
    async def test_item_keeps_source_date_confidence(self, fabric):
        item = await write_item(
            fabric,
            memory_type="semantic",
            content="نسبة ضريبة القيمة المضافة في مصر 14%",
            topic=f"vat-{os.getpid()}",
            project="unit_test",
            confidence="verified",
            source_ref="eta.gov.eg/law-149",
            source_urls=["https://eta.gov.eg/law-149"],
            publisher="مصلحة الضرائب",
        )
        fetched = await get_item(fabric, item["id"])
        assert fetched["confidence"] == "verified"
        assert fetched["source_ref"] == "eta.gov.eg/law-149"
        assert fetched["publisher"] == "مصلحة الضرائب"
        assert fetched["source_urls"] == ["https://eta.gov.eg/law-149"]
        assert fetched["observed_at"]

    async def test_new_version_supersedes_the_old_one(self, fabric):
        topic = f"supersede-{os.getpid()}"
        first = await write_item(
            fabric,
            memory_type="semantic",
            content="النسخة الأولى من المعلومة",
            topic=topic,
            project="unit_test",
        )
        second = await write_item(
            fabric,
            memory_type="semantic",
            content="النسخة الثانية المحدثة من المعلومة",
            topic=topic,
            project="unit_test",
            supersedes_id=first["id"],
        )
        old = await get_item(fabric, first["id"])
        new = await get_item(fabric, second["id"])
        assert old["validity"] == "superseded"
        assert old["superseded_by_id"] == second["id"]
        assert new["validity"] == "valid"

    async def test_validity_can_be_changed_with_a_reason(self, fabric):
        item = await write_item(
            fabric,
            memory_type="semantic",
            content="معلومة تنتهي صلاحيتها",
            topic=f"expire-{os.getpid()}",
            project="unit_test",
        )
        assert await update_validity(fabric, item["id"], "expired", reason="source is gone")
        refreshed = await get_item(fabric, item["id"])
        assert refreshed["validity"] == "expired"


class TestConflicts:
    async def test_contradicting_items_are_flagged(self, fabric):
        topic = f"conflict-{os.getpid()}"
        left = await write_item(
            fabric,
            memory_type="semantic",
            content="نسبة الضريبة في مصر 13%",
            topic=topic,
            project="conflict_test",
        )
        right = await write_item(
            fabric,
            memory_type="semantic",
            content="نسبة الضريبة في مصر 15%",
            topic=topic,
            project="conflict_test",
        )
        found = await detect_conflicts(fabric, project="conflict_test")
        pairs = {(item["left_id"], item["right_id"]) for item in found}
        assert (left["id"], right["id"]) in pairs or (right["id"], left["id"]) in pairs
        open_conflicts = await list_conflicts(fabric, status="open", project="conflict_test")
        assert open_conflicts
        conflict_id = open_conflicts[0]["id"]
        assert await resolve_conflict(fabric, conflict_id, winner_id=right["id"], note="verified")
        assert await get_item(fabric, left["id"]) is not None
        assert (await get_item(fabric, right["id"]))["validity"] == "valid"

    def test_claim_signature_differs_for_different_claims(self):
        assert claim_signature("نسبة 14%") != claim_signature("نسبة 15%")
        assert claim_signature("نسبة 14%") == claim_signature("نسبة   14%")


class TestRecallPipeline:
    async def test_recall_pipeline_returns_the_five_steps(self, fabric):
        project = f"trading_recall_{os.getpid()}"
        await write_item(
            fabric,
            memory_type="episodic",
            content="جرّبنا استراتيجية المتوسط المتحرك على أسهم البنك، والخلاصة متوسطة بدون مصيد.",
            topic=f"episode-{os.getpid()}",
            project=project,
            domain="trading",
            confidence="unreviewed",
            tags=["moving average", "trading"],
            metadata={"outcome": "failure"},
        )
        await write_item(
            fabric,
            memory_type="procedural",
            content="الدرس: المتوسط المتحرك لوحده يعطي إشارات متأخرة، استخدم confirmation من volume.",
            topic=f"lesson-{os.getpid()}",
            project=project,
            domain="trading",
            confidence="provisional",
            tags=["moving average"],
        )
        await write_item(
            fabric,
            memory_type="semantic",
            content="متوسط 20/50Moving على اليومي هو المرجع الشائع في التحليل الفني.",
            topic=f"fact-{os.getpid()}",
            project=project,
            domain="trading",
            confidence="verified",
        )
        pack = await recall_context(
            fabric,
            "راجع استراتيجية المتوسط المتحرك على الأسهم",
            project_hint=project,
        )
        assert pack["step_1_project"]["project"] == project
        assert pack["step_2_subject"]
        assert pack["step_3_episodes"], "the past episode must be recalled"
        assert pack["step_4_lessons"], "the lesson must be extracted"
        assert pack["step_4_facts"], "the stable fact must be recalled"
        entry = pack["step_3_episodes"][0]
        assert entry["source_ref"] is not None
        assert entry["confidence"] in {"provisional", "verified", "unreviewed"}
        assert entry["validity"] in {"valid", "disputed", "pending_review"}

    def test_project_identification(self):
        project, candidates = identify_project("راجع استراتيجية التداول على الأسهم")
        assert project == "trading"
        assert "trading" in candidates

    def test_subject_extraction(self):
        subject = extract_subject("راجع استراتيجية المتوسط المتحرك trading strategy")
        assert subject


class TestTaskOrchestration:
    async def test_task_lifecycle_is_recorded(self, fabric):
        task = await create_task(
            fabric,
            title="مراجعة استراتيجية المتوسط المتحرك",
            detail="راجع ما سبق تجربته قبل اقتراح جديد",
            project=f"task_test_{os.getpid()}",
            assigned_to="niro",
            created_by="basillio",
            acceptance_criteria=["خلاصة مكتوبة", "اختبار على بيانات"],
        )
        assert task["status"] == "open"
        assert task["assigned_to"] == "niro"
        assert task["acceptance_criteria"]
        assert "context" in task

        updated = await update_task(
            fabric, task["id"], status="in_progress", actor="niro", note="started"
        )
        assert updated["status"] == "in_progress"
        done = await update_task(
            fabric, task["id"], status="done", result="تم", actor="niro"
        )
        assert done["status"] == "done"
        events = await task_events(fabric, task["id"])
        kinds = {event["event"] for event in events}
        assert "created" in kinds
        assert "status_changed" in kinds

    async def test_dispatch_attaches_context(self, fabric):
        project = f"dispatch_test_{os.getpid()}"
        await write_item(
            fabric,
            memory_type="episodic",
            content="تجربة سابقة في مراجعة استراتيجية التداول",
            topic=f"dispatch-episode-{os.getpid()}",
            project=project,
            domain="trading",
            tags=["trading strategy"],
        )
        await create_task(
            fabric,
            title="راجعة تجربة التداول السابقة",
            project=project,
            assigned_to="niro",
        )
        tasks = await dispatch_tasks(
            fabric, assigned_to="niro", project=project, limit=20
        )
        mine = [task for task in tasks if task["project"] == project]
        assert mine, "the task must be dispatched to its agent"
        assert "context" in mine[0]

    async def test_outcome_is_recorded_in_memory(self, fabric):
        task = await create_task(
            fabric,
            title="تجربة استراتيجية جديدة",
            project=f"outcome_test_{os.getpid()}",
            assigned_to="niro",
        )
        result = await record_outcome(
            fabric,
            task_id=task["id"],
            summary="جربنا الاستراتيجية الجديدة على عينة أسبوع، والخلاصة متوسطة.",
            outcome="mixed",
            lessons=["الدرس: قلل periodo الصوت"],
            errors=["خطأ: وصف إشارة معاكسة"],
            facts=["الحقيقة: الأفق الزمني المعتمد أسبوع"],
            source_ref="unit_test",
        )
        assert result["episode_id"]
        episodes = await list_items(
            fabric, project=f"outcome_test_{os.getpid()}", memory_type="episodic"
        )
        assert episodes
        procedural = await list_items(
            fabric, project=f"outcome_test_{os.getpid()}", memory_type="procedural"
        )
        assert len(procedural) >= 2
        refreshed = await get_task(fabric, task["id"])
        assert refreshed["status"] == "done"

    async def test_blocked_task_is_marked_by_dependency(self, fabric):
        first = await create_task(
            fabric,
            title="مهمة Depends",
            project=f"dep_test_{os.getpid()}",
            assigned_to="niro",
        )
        second = await create_task(
            fabric,
            title="مهمةتابعة",
            project=f"dep_test_{os.getpid()}",
            assigned_to="niro",
            depends_on=[first["id"]],
        )
        tasks = await dispatch_tasks(
            fabric, assigned_to="niro", project=f"dep_test_{os.getpid()}", limit=50
        )
        blocked = [task for task in tasks if task["id"] == second["id"]]
        assert blocked, "the dependent task must still be listed"
        assert blocked[0].get("blocked_by")


class TestTopicKeys:
    def test_same_topic_gives_the_same_key(self):
        assert topic_key_for("Strategy A") == topic_key_for("strategy a")
        assert topic_key_for("Strategy A") != topic_key_for("Strategy B")
