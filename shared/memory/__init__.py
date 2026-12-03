"""Unified memory fabric and task orchestration for BIXO.

Four memory types (working, episodic, semantic, procedural), every item with
provenance (source, date, confidence) and validity, conflict detection instead
of silent overwriting, and a task board so agents receive work with the
relevant experience attached instead of searching for it themselves.
"""
from __future__ import annotations

from .conflicts import detect_conflicts, list_conflicts, resolve_conflict
from .ingest import ingest_findings_as_semantic, ingest_sessions_as_episodes
from .linking import expand_related, link_conflict, link_context, link_items
from .profile_ingest import ingest_all_profiles, ingest_project_profile
from .profiles import PROJECT_PROFILES, GENERAL_PROFILE, all_profiles, profile, profile_report
from .recall import identify_project, extract_subject, recall_context
from .schema import (
    CONFIDENCE_LEVELS,
    MEMORY_TYPES,
    RELATIONS,
    TASK_STATUSES,
    VALIDITY_STATES,
    ensure_schema,
)
from .store import (
    claim_signature,
    get_item,
    link_items,
    list_items,
    normalize,
    related_items,
    topic_key_for,
    update_validity,
    write_item,
)
from .tasks import (
    create_task,
    dispatch_tasks,
    get_task,
    list_tasks,
    record_outcome,
    task_events,
    update_task,
)

__all__ = [
    "expand_related",
    "link_conflict",
    "link_context",
    "link_items",
    "CONFIDENCE_LEVELS",
    "MEMORY_TYPES",
    "RELATIONS",
    "TASK_STATUSES",
    "VALIDITY_STATES",
    "PROJECT_PROFILES",
    "GENERAL_PROFILE",
    "all_profiles",
    "profile",
    "profile_report",
    "ingest_all_profiles",
    "ingest_project_profile",
    "claim_signature",
    "create_task",
    "detect_conflicts",
    "dispatch_tasks",
    "ensure_schema",
    "extract_subject",
    "get_item",
    "get_task",
    "identify_project",
    "ingest_findings_as_semantic",
    "ingest_sessions_as_episodes",
    "link_items",
    "list_conflicts",
    "list_items",
    "list_tasks",
    "normalize",
    "recall_context",
    "record_outcome",
    "related_items",
    "resolve_conflict",
    "task_events",
    "topic_key_for",
    "update_task",
    "update_validity",
    "write_item",
]
