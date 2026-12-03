"""Schema for the unified memory fabric and the task orchestration board.

Four memory types, as the owner defined them:

* ``working``   — the context of the current task and the live conversation.
* ``episodic``  — what happened: past conversations, experiments, incidents.
* ``semantic``  — stable knowledge: facts and references.
* ``procedural`` — how it is done: tested steps, strategies, lessons.

Every item carries provenance (source, date, confidence) and a validity state,
so a stale or contradicted piece of knowledge can be surfaced instead of being
silently reused. Facts that disagree are recorded as conflicts rather than
overwritten.
"""
from __future__ import annotations

import psycopg

MEMORY_TYPES = ("working", "episodic", "semantic", "procedural")
CONFIDENCE_LEVELS = ("provisional", "verified", "unreviewed")
VALIDITY_STATES = ("valid", "superseded", "expired", "disputed", "pending_review")
TASK_STATUSES = ("open", "in_progress", "blocked", "done", "verified", "cancelled")
RELATIONS = (
    "applies_to",
    "lessons_from",
    "contradicts",
    "derived_from",
    "depends_on",
    "refines",
)


async def ensure_schema(database_url: str) -> None:
    """Create the memory and task tables if they do not exist (idempotent)."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_memory_items (
                id BIGSERIAL PRIMARY KEY,
                memory_type TEXT NOT NULL
                    CHECK (memory_type IN ('working','episodic','semantic','procedural')),
                topic_key TEXT NOT NULL,
                project TEXT NOT NULL DEFAULT '',
                domain TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                claim_signature TEXT NOT NULL DEFAULT '',
                confidence TEXT NOT NULL DEFAULT 'unreviewed'
                    CHECK (confidence IN ('provisional','verified','unreviewed')),
                validity TEXT NOT NULL DEFAULT 'valid'
                    CHECK (validity IN ('valid','superseded','expired','disputed','pending_review')),
                source_ref TEXT NOT NULL DEFAULT '',
                source_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
                publisher TEXT NOT NULL DEFAULT '',
                observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                valid_until TIMESTAMPTZ,
                supersedes_id BIGINT,
                superseded_by_id BIGINT,
                owner_decision TEXT NOT NULL DEFAULT '',
                task_id BIGINT,
                session_id TEXT NOT NULL DEFAULT '',
                tags JSONB NOT NULL DEFAULT '[]'::jsonb,
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                embedding vector(1024),
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_items_topic_idx ON bixo_memory_items (topic_key)"
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_items_scope_idx"
            " ON bixo_memory_items (project, memory_type, validity, observed_at DESC)"
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_items_task_idx ON bixo_memory_items (task_id)"
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_items_validity_idx"
            " ON bixo_memory_items (validity, observed_at DESC)"
        )
        # The live part of the table is a small fraction of it: the superseded
        # history is kept (never deleted) but must not be scanned.
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_items_live_idx"
            " ON bixo_memory_items (project, memory_type, observed_at DESC)"
            " WHERE validity IN ('valid','disputed','pending_review')"
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_memory_relations (
                id BIGSERIAL PRIMARY KEY,
                from_id BIGINT NOT NULL,
                to_id BIGINT NOT NULL,
                relation TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (from_id, to_id, relation)
            )
            """
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_memory_conflicts (
                id BIGSERIAL PRIMARY KEY,
                topic_key TEXT NOT NULL,
                project TEXT NOT NULL DEFAULT '',
                left_id BIGINT NOT NULL,
                right_id BIGINT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'contradiction',
                detail JSONB NOT NULL DEFAULT '{}'::jsonb,
                status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','ignored')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (left_id, right_id)
            )
            """
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_memory_tasks (
                id BIGSERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                project TEXT NOT NULL DEFAULT '',
                domain TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT 'basillio',
                assigned_to TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open','in_progress','blocked','done','verified','cancelled')),
                priority INTEGER NOT NULL DEFAULT 50,
                acceptance_criteria JSONB NOT NULL DEFAULT '[]'::jsonb,
                evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
                depends_on JSONB NOT NULL DEFAULT '[]'::jsonb,
                result TEXT NOT NULL DEFAULT '',
                result_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
                memory_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                due_at TIMESTAMPTZ,
                kanban_card_id BIGINT
            )
            """
        )
        # ترحيل خفيف: ربط المهمة ببطاقة لوحة كان بيل.
        await cur.execute(
            "ALTER TABLE bixo_memory_tasks ADD COLUMN IF NOT EXISTS kanban_card_id BIGINT"
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_tasks_status_idx"
            " ON bixo_memory_tasks (status, priority DESC, created_at)"
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_tasks_assignee_idx"
            " ON bixo_memory_tasks (assigned_to, status)"
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_memory_task_events (
                id BIGSERIAL PRIMARY KEY,
                task_id BIGINT NOT NULL,
                event TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                detail JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS bixo_memory_task_events_task_idx"
            " ON bixo_memory_task_events (task_id, created_at)"
        )
        await conn.commit()
