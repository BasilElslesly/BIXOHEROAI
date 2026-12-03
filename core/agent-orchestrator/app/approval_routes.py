"""Approval routing for Telegram-driven decisions.

The graph suspends at the approval gate and the owner gets a short code. These
routes let a channel (the Telegram bot) list pending approvals and decide one by
code, without ever exposing a raw thread id in a Telegram callback payload.

Security model:
- every route depends on ``require_owner_access``;
- the code is a 48-bit random capability that expires after an hour and is
  dropped on first use;
- the good/bad decision just resumes the graph through ``Command(resume=...)``,
  so all existing approval semantics (denial text, audit trail) still apply.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from langgraph.types import Command
from pydantic import BaseModel

from app import approval_notify
from app.auth import require_owner_access

router = APIRouter()

# Telegram, BIXO, and BASILLIO owner threads may reach the gate; the prefix list is
# deliberately explicit so an arbitrary thread id cannot be resumed.
ALLOWED_THREAD_PREFIXES = ("bixo:", "telegram-", "basillio:")


class ApprovalDecision(BaseModel):
    approved: bool
    # Optional so an older client keeps working; when supplied it must match, so a
    # stale Telegram card cannot decide a newer request for the same thread.
    version: int | None = None


def _resumable(thread_id: str) -> bool:
    return bool(thread_id) and thread_id.startswith(ALLOWED_THREAD_PREFIXES)


@router.get("/v1/agent/approvals")
async def list_pending_approvals(_: Annotated[None, Depends(require_owner_access)] = None) -> dict[str, Any]:
    items = approval_notify.pending_list()
    return {"count": len(items), "approvals": items}


@router.get("/v1/agent/approvals/{code}")
async def read_pending_approval(
    code: str,
    _: Annotated[None, Depends(require_owner_access)] = None,
) -> dict[str, Any]:
    item = approval_notify.resolve(code)
    if item is None:
        raise HTTPException(status_code=404, detail="لا يوجد طلب موافقة بهذا الكود (أو انتهت صلاحيته).")
    return item.as_dict()


@router.post("/v1/agent/approvals/{code}/decide")
async def decide_pending_approval(
    code: str,
    data: ApprovalDecision,
    request: Request,
    _: Annotated[None, Depends(require_owner_access)] = None,
) -> dict[str, Any]:
    item = approval_notify.resolve(code)
    if item is None:
        raise HTTPException(status_code=404, detail="لا يوجد طلب موافقة بهذا الكود (أو انتهت صلاحيته).")
    if data.version is not None and data.version != item.version:
        raise HTTPException(
            status_code=409,
            detail=(
                "انتهت صلاحية هذه البطاقة: الطلب تغيّر بعد إرسالها "
                f"(الإصدار الحالي {item.version}). اعرض الطلبات من جديد قبل القرار."
            ),
        )
    if not _resumable(item.thread_id):
        approval_notify.drop(code)
        raise HTTPException(status_code=403, detail="معرّف المحادثة غير قابل للموافقة.")
    approval_notify.drop(code)
    try:
        result = await request.app.state.graph.ainvoke(
            Command(resume=data.approved),
            config={"configurable": {"thread_id": item.thread_id}},
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the caller, logged by the app
        raise HTTPException(status_code=502, detail="تعذر استكمال العملية بعد القرار.") from exc
    output = result.get("output")
    answer = getattr(output, "answer", None) or "تم تسجيل القرار."
    return {
        "approved": data.approved,
        "thread_id": item.thread_id,
        "domain": item.domain,
        "version": item.version,
        "answer": answer,
        "rejection_reason": "" if data.approved else (item.reason or "رفض المالك العملية."),
    }
