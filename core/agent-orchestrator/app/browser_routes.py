"""Owner-only HTTP surface for the persistent BIXO browser."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.auth import require_owner_access
from app.browser_gateway import BROWSER, BrowserError

router = APIRouter(prefix="/v1/browser", tags=["browser"])


class OpenRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class ActionRequest(BaseModel):
    action: Literal[
        "click", "type", "press", "scroll", "back", "forward", "reload", "click_ref", "type_ref"
    ]
    x: int | None = Field(default=None, ge=0, le=20000)
    y: int | None = Field(default=None, ge=0, le=20000)
    text: str | None = Field(default=None, max_length=4000)
    key: str | None = Field(default=None, max_length=30)
    delta_y: int | None = Field(default=None, ge=-3000, le=3000)
    ref: int | None = Field(default=None, ge=0, le=5000)
    submit: bool = False


@router.get("/status")
async def browser_status(_: None = Depends(require_owner_access)) -> dict:
    try:
        return {"status": "ok", **await BROWSER.status()}
    except BrowserError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/open")
async def browser_open(payload: OpenRequest, _: None = Depends(require_owner_access)) -> dict:
    try:
        snapshot = await BROWSER.navigate(payload.url, actor="owner_ui")
        return {"status": "ok", **snapshot}
    except BrowserError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/action")
async def browser_action(payload: ActionRequest, _: None = Depends(require_owner_access)) -> dict:
    try:
        if payload.action == "click":
            if payload.x is None or payload.y is None:
                raise HTTPException(400, "إحداثيات النقر مطلوبة.")
            snapshot = await BROWSER.click(payload.x, payload.y, actor="owner_ui")
        elif payload.action == "type":
            snapshot = await BROWSER.type_text(payload.text or "", payload.submit, actor="owner_ui")
        elif payload.action == "press":
            if not payload.key:
                raise HTTPException(400, "اسم المفتاح مطلوب.")
            snapshot = await BROWSER.press(payload.key, actor="owner_ui")
        elif payload.action == "scroll":
            snapshot = await BROWSER.scroll(payload.delta_y or 0, actor="owner_ui")
        elif payload.action == "back":
            snapshot = await BROWSER.go_back(actor="owner_ui")
        elif payload.action == "forward":
            snapshot = await BROWSER.go_forward(actor="owner_ui")
        elif payload.action == "reload":
            snapshot = await BROWSER.reload(actor="owner_ui")
        elif payload.action == "click_ref":
            if payload.ref is None:
                raise HTTPException(400, "رقم العنصر مطلوب.")
            snapshot = await BROWSER.click_ref(payload.ref, actor="owner_ui")
        else:
            if payload.ref is None:
                raise HTTPException(400, "رقم العنصر مطلوب.")
            snapshot = await BROWSER.type_ref(
                payload.ref, payload.text or "", payload.submit, actor="owner_ui"
            )
        return {"status": "ok", **snapshot}
    except BrowserError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/screenshot")
async def browser_screenshot(_: None = Depends(require_owner_access)) -> Response:
    try:
        image = await BROWSER.screenshot(actor="owner_ui")
    except BrowserError as exc:
        raise HTTPException(400, str(exc)) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/close")
async def browser_close(_: None = Depends(require_owner_access)) -> dict:
    await BROWSER.close()
    return {"status": "ok", "closed": True}
