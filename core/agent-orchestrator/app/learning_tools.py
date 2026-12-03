"""BIXO self-learning queue: owner agent can schedule knowledge to study.

The queue is a local JSONL file consumed by apps/learning/self_learning.py
(systemd timer). BIXO appends items with the reason; the engine verifies
sources, ingests them into the shared knowledge base with metadata, and marks
them processed. Nothing here claims a model was trained.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings
from app.memory import save_memory

WORKSPACE = Path("/home/basil/BIXOHEROAI")
QUEUE_FILE = Path(os.getenv("BIXOHEROAI_LEARNING_QUEUE_FILE", str(WORKSPACE / "data/learning/queue.jsonl")))

ALLOWED_TOPICS = {
    "ai": "الذكاء الاصطناعي",
    "machine_learning": "تعلم الآلة",
    "programming": "البرمجة وهندسة البرمجيات",
    "automation": "الأتمتة والوكلاء",
    "marketing": "التسويق",
    "sales": "المبيعات",
    "accounting": "المحاسبة والإدارة المالية",
    "trading": "التداول والأسواق",
}

TOPIC_LEARNING_OBJECTIVES = {
    "ai": "نماذج اللغة الكبيرة، وكلاء الذكاء الاصطناعي، RAG، تقييم النماذج، واختيار السحابي والمحلي داخل BIXO.",
    "machine_learning": "التعلم الخاضع وغير الخاضع للإشراف والتعلم المعزز والتضمينات وقياس جودة النماذج.",
    "programming": "Python وFastAPI وReact وPostgreSQL والاختبارات وهندسة البرمجيات ومراجعة الكود والنشر.",
    "automation": "n8n وواجهات API وWebhooks وتدفقات الأحداث وتكامل الوكلاء والمراقبة والأمان.",
    "marketing": "التسويق الرقمي والإعلانات المدفوعة وصناعة المحتوى وقياس الأداء واكتساب العملاء.",
    "sales": "المبيعات بالجملة وCRM وإدارة العملاء المحتملين والتحويل والتسعير والاحتفاظ بالعملاء.",
    "accounting": "FINO Accounting: دليل الحسابات والقيود المزدوجة والمخزون والفواتير والضرائب والتقارير والتدفقات النقدية.",
    "trading": "البورصة المصرية والتحليل الفني والأساسي والتكتيكي وإدارة المخاطر والاختبار الورقي.",
}

TOPIC_AGENT_MAP = {
    "ai": "sira",
    "machine_learning": "sira",
    "programming": "bixo",
    "automation": "bixo",
    "marketing": "niro",
    "sales": "niro",
    "accounting": "fino",
    "trading": "tiro",
}

TOPIC_ALIASES = {
    "ai": "ai",
    "الذكاء الاصطناعي": "ai",
    "ذكاء اصطناعي": "ai",
    "ml": "machine_learning",
    "تعلم الالة": "machine_learning",
    "تعلم الالي": "machine_learning",
    "machine learning": "machine_learning",
    "برمجة": "programming",
    "programming": "programming",
    "اتمتة": "automation",
    "أتمتة": "automation",
    "automation": "automation",
    "تسويق": "marketing",
    "marketing": "marketing",
    "مبيعات": "sales",
    "sales": "sales",
    "محاسبة": "accounting",
    "المحاسبة": "accounting",
    "accounting": "accounting",
    "تداول": "trading",
    "trading": "trading",
    "بورصة": "trading",
}


def normalize_topic(raw: str) -> str:
    topic = raw.strip().casefold()
    if topic in TOPIC_ALIASES:
        return TOPIC_ALIASES[topic]
    if topic in ALLOWED_TOPICS:
        return topic
    raise ValueError("الموضوع غير معروف. المواضيع المسموحة: " + "، ".join(ALLOWED_TOPICS))


def queue_file_path() -> Path:
    return QUEUE_FILE


def append_learning_item(topic: str, note: str = "") -> str:
    topic_key = normalize_topic(topic)
    note = re.sub(r"\s+", " ", note.strip())[:500]
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Avoid queueing the same pending lesson repeatedly from different agents.
    for existing in read_pending_items():
        if existing.get("topic") == topic_key and re.sub(r"\s+", " ", str(existing.get("note", "")).strip()) == note:
            return f"موضوع التعلم موجود بالفعل في قائمة الانتظار: {ALLOWED_TOPICS[topic_key]}"
    item = {
        "requested_at": datetime.now(UTC).isoformat(),
        "topic": topic_key,
        "topic_label": ALLOWED_TOPICS[topic_key],
        "note": note,
        "source": "basillio_learning_plan",
        "source_agent": "basillio",
        "assigned_agent": TOPIC_AGENT_MAP[topic_key],
        "learning_objective": TOPIC_LEARNING_OBJECTIVES[topic_key],
        "learning_track": "advanced_practical_project_based",
        "status": "pending",
    }
    fd = os.open(QUEUE_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(item, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return (
        f"أضفت موضوعًا لمسار التعلم: {ALLOWED_TOPICS[topic_key]}"
        + (f" — {note}" if note else "")
        + ". هيتحقق من مصادره ويتسجل في قاعدة المعرفة مع المصدر والتاريخ عند التشغيل القادم."
    )


def read_pending_items() -> list[dict]:
    if not QUEUE_FILE.is_file():
        return []
    items: list[dict] = []
    for line in QUEUE_FILE.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and record.get("status") == "pending":
            items.append(record)
    return items


def mark_items_processed(processed_keys: set[str]) -> int:
    """Rewrite the queue keeping only unprocessed pending items; returns kept count."""
    if not QUEUE_FILE.is_file():
        return 0
    kept: list[str] = []
    for line in QUEUE_FILE.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = json.dumps(
            {k: record.get(k) for k in ("requested_at", "topic", "note")}, sort_keys=True
        ) if isinstance(record, dict) else ""
        if isinstance(record, dict) and record.get("status") == "pending" and key in processed_keys:
            record["status"] = "processed"
            record["processed_at"] = datetime.now(UTC).isoformat()
            kept.append(json.dumps(record, ensure_ascii=False))
            continue
        kept.append(line)
    tmp = QUEUE_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write("\n".join(kept) + ("\n" if kept else ""))
    tmp.replace(QUEUE_FILE)
    QUEUE_FILE.chmod(0o600)
    return len(kept)


def register_learning_tools(agent, settings: Settings) -> None:
    """Queue a lesson and record its learning lifecycle in the shared PostgreSQL memory."""
    async def queue_learning_topic(topic: str, note: str = "") -> str:
        result = append_learning_item(topic, note)
        topic_key = normalize_topic(topic)
        clean_note = re.sub(r"\s+", " ", note.strip())[:500]
        digest = hashlib.sha256(f"{topic_key}\0{clean_note}".encode("utf-8")).hexdigest()
        await save_memory(
            settings, "basil", "learning", f"Learning queue: {ALLOWED_TOPICS[topic_key]}",
            clean_note or ALLOWED_TOPICS[topic_key],
            {
                "source": "self_learning_queue", "source_agent": "basillio",
                "source_id": f"learning-queue:{digest}", "topic": topic_key,
                "assigned_agent": TOPIC_AGENT_MAP[topic_key],
                "learning_objective": TOPIC_LEARNING_OBJECTIVES[topic_key],
                "learning_track": "advanced_practical_project_based",
                "governed_by": "basillio", "status": "pending",
                "skip_embedding": True,
                "recorded_at": datetime.now(UTC).isoformat(),
            },
        )
        return result

    agent.tool_plain(
        name="queue_learning_topic",
        description=(
            "أضف موضوعًا لمسار التعلم الذاتي: ai, machine_learning, programming, "
            "automation, marketing, sales, accounting, trading. الطلب يسجل في قائمة التعلم "
            "وفي الذاكرة الموحدة، ثم يتحقق المحرك من المصادر ويفهرس المعرفة."
        ),
    )(queue_learning_topic)
