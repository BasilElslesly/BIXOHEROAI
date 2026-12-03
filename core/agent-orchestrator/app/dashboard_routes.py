"""Owner-only read endpoints that feed the dashboard's projects and memory sections.

All routes are GET and strictly read-only: the dashboard can browse and search, but
cannot modify or delete memory. Writes stay behind the existing approval flow.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import dashboard_data
from app.auth import require_owner_access
from app.config import Settings, get_settings

router = APIRouter()


class ProjectRow(BaseModel):
    slug: str
    title: str
    path: str
    files_count: int
    tests_count: int
    stack: str
    last_activity: str
    sample_files: list[str]
    tasks_open: int
    tasks_total: int
    decisions_count: int
    agents: list[str]
    status: str


@router.get("/v1/dashboard/projects")
async def list_projects(
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_owner_access)] = None,
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=40),
    agent: str = Query(default="", max_length=40),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    if not settings.database_url:
        raise HTTPException(status_code=503, detail="لا توجد قاعدة بيانات متاحة.")
    rows = await dashboard_data.list_projects(
        settings.database_url, query=q, status=status, agent=agent, limit=limit
    )
    return {"count": len(rows), "source": "projects/ + bixo_kanban_cards + sira_tasks + bixo_memories", "projects": rows}


@router.get("/v1/dashboard/projects/{slug}")
async def read_project(
    slug: str,
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_owner_access)] = None,
) -> dict:
    if not settings.database_url:
        raise HTTPException(status_code=503, detail="لا توجد قاعدة بيانات متاحة.")
    detail = await dashboard_data.project_detail(settings.database_url, slug)
    if detail is None:
        raise HTTPException(status_code=404, detail="المشروع غير موجود.")
    return detail


@router.get("/v1/dashboard/memory")
async def search_memory(
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_owner_access)] = None,
    q: str = Query(default="", max_length=200),
    group: str = Query(default="", max_length=30),
    source: str = Query(default="", max_length=60),
    limit: int = Query(default=10, ge=1, le=50),
) -> dict:
    if not settings.database_url:
        raise HTTPException(status_code=503, detail="لا توجد قاعدة بيانات متاحة.")
    rows = await dashboard_data.search_memory(
        settings.database_url, query=q, group=group, source=source, limit=limit
    )
    return {"count": len(rows), "authority": "reference_only", "results": rows}


@router.get("/v1/dashboard/memory/stats")
async def memory_stats(
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_owner_access)] = None,
) -> dict:
    if not settings.database_url:
        raise HTTPException(status_code=503, detail="لا توجد قاعدة بيانات متاحة.")
    return await dashboard_data.memory_stats(settings.database_url)


@router.get("/v1/dashboard/memory/{memory_id}")
async def read_memory(
    memory_id: int,
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_owner_access)] = None,
) -> dict:
    if not settings.database_url:
        raise HTTPException(status_code=503, detail="لا توجد قاعدة بيانات متاحة.")
    detail = await dashboard_data.memory_detail(settings.database_url, memory_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="سجل الذاكرة غير موجود.")
    return detail
