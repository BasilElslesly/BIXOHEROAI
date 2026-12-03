"""Authentication and authorization for the orchestrator HTTP surface.

Kept in its own module so route modules (for example ``app.approval_routes``) can
depend on the guards without importing ``app.main`` and creating a cycle.

Security model
--------------
- Owner token, DIVA token (with a per-user HMAC signature) and the NIRO token are
  compared in constant time and fail closed when unconfigured.
- ``auth_review_mode`` is a TEMPORARY owner-requested switch that opens the API to
  a *loopback* caller only. It is deliberately coupled to the actual ``--host``
  value: a public bind keeps authentication enforced, so a forgotten flag cannot
  expose the owner surface to the network.
- Neither guard ever relaxes the approval gate or the tool-layer restrictions.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import sys
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException

from app.config import Settings, get_settings

@dataclass(frozen=True)
class AgentPrincipal:
    assistant: str
    user_id: str


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _bound_host_from_argv(argv: list[str] | None = None) -> str:
    """Extract --host from the process arguments (uvicorn sets it there)."""
    args = list(sys.argv if argv is None else argv)
    for index, value in enumerate(args):
        if value == "--host" and index + 1 < len(args):
            return args[index + 1]
        if value.startswith("--host="):
            return value.split("=", 1)[1]
    return ""


def auth_review_mode_effective(settings: Settings, host: str) -> bool:
    """Review mode is honoured ONLY for a loopback-bound listener.

    A public bind (0.0.0.0 / a LAN address) silently keeps authentication on, so a
    forgotten flag can never expose an unauthenticated owner API to the network.
    """
    return bool(settings.auth_review_mode) and host in LOOPBACK_HOSTS


def require_owner_access(
    x_bixoheroai_owner_token: Annotated[str | None, Header(alias="X-BIXOHEROAI-Owner-Token")] = None,
    settings: Settings = Depends(get_settings),
    x_legacy_owner_token: Annotated[str | None, Header(alias="X-BasilAI-Owner-Token")] = None,
) -> None:
    # Signature stays unchanged for every existing caller and test; the review
    # decision is derived from settings plus the actual listen host.
    if auth_review_mode_effective(settings, _bound_host_from_argv()):
        return None
    expected = settings.owner_api_token
    supplied = x_bixoheroai_owner_token or x_legacy_owner_token
    if not expected:
        raise HTTPException(status_code=503, detail="Owner API authentication is not configured.")
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Unauthorized owner client.")


def require_agent_access(
    x_bixoheroai_owner_token: Annotated[str | None, Header(alias="X-BIXOHEROAI-Owner-Token")] = None,
    x_bixoheroai_diva_token: Annotated[str | None, Header(alias="X-BIXOHEROAI-Diva-Token")] = None,
    x_bixoheroai_niro_token: Annotated[str | None, Header(alias="X-BIXOHEROAI-Niro-Token")] = None,
    settings: Settings = Depends(get_settings),
    x_legacy_owner_token: Annotated[str | None, Header(alias="X-BasilAI-Owner-Token")] = None,
    x_legacy_diva_token: Annotated[str | None, Header(alias="X-BasilAI-Diva-Token")] = None,
    x_diva_user: Annotated[str | None, Header(alias="X-BIXOHEROAI-Diva-User")] = None,
    x_diva_signature: Annotated[str | None, Header(alias="X-BIXOHEROAI-Diva-Signature")] = None,
    x_requested_agent: Annotated[str | None, Header(alias="X-BIXOHEROAI-Agent")] = None,
) -> AgentPrincipal:
    """Authenticate the caller and derive a tenant-scoped assistant identity."""
    owner_expected = settings.owner_api_token
    diva_expected = settings.diva_api_token
    niro_expected = settings.niro_api_token
    niro_token = x_bixoheroai_niro_token
    owner_token = x_bixoheroai_owner_token or x_legacy_owner_token
    diva_token = x_bixoheroai_diva_token or x_legacy_diva_token

    # A signed DIVA identity is always resolved first, even in review mode. Review
    # mode relaxes the OWNER token only; if it ran first, every allowlisted secondary
    # DIVA account (the Telegram adapter calls over loopback) would inherit the owner
    # principal and lose tenant isolation.
    if diva_token and diva_expected and hmac.compare_digest(diva_token, diva_expected):
        if not x_diva_user or not x_diva_signature or not re.fullmatch(r"diva:[a-f0-9]{32}", x_diva_user):
            raise HTTPException(status_code=401, detail="DIVA user identity is missing or invalid.")
        expected_signature = hmac.new(
            diva_expected.encode("utf-8"), x_diva_user.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(x_diva_signature, expected_signature):
            raise HTTPException(status_code=401, detail="DIVA user identity signature is invalid.")
        return AgentPrincipal(assistant="diva", user_id=x_diva_user)

    if auth_review_mode_effective(settings, _bound_host_from_argv()):
        # TEMPORARY review mode (owner-requested): a loopback owner caller is treated
        # as the owner while the listener stays local. The approval gate still applies.
        requested_agent = (x_requested_agent or "bixo").strip().casefold()
        allowed_owner_agents = {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}
        if requested_agent not in allowed_owner_agents:
            raise HTTPException(status_code=400, detail="Unknown owner agent identity.")
        return AgentPrincipal(assistant=requested_agent, user_id="basil")

    if owner_token and owner_expected and hmac.compare_digest(owner_token, owner_expected):
        requested_agent = (x_requested_agent or "bixo").strip().casefold()
        allowed_owner_agents = {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}
        if requested_agent not in allowed_owner_agents:
            raise HTTPException(status_code=400, detail="Unknown owner agent identity.")
        return AgentPrincipal(assistant=requested_agent, user_id="basil")

    if niro_token and niro_expected and hmac.compare_digest(niro_token, niro_expected):
        # NIRO is Basil's R&D specialist; read-only by design at the tool layer.
        return AgentPrincipal(assistant="niro", user_id="basil")

    if not owner_expected and not diva_expected and not niro_expected:
        raise HTTPException(status_code=503, detail="Agent authentication is not configured.")
    raise HTTPException(status_code=401, detail="Unauthorized agent client.")


