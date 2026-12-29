"""对外 MCP 入口与网页治理 API。MCP 只认个人访问令牌；治理 API 只认平台登录会话。"""
from __future__ import annotations

import json
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .api import current_user, require_editor
from .services import mcp_contract, mcp_governance, mcp_protocol, mcp_registry
from .services.errors import ForbiddenError, ServiceError, UnauthorizedError
from .config import settings

router = APIRouter(prefix="/api/mcp", tags=["MCP 接入治理"])
protocol_router = APIRouter(tags=["MCP 协议"])

_sessions: dict[str, dict[str, Any]] = {}
_session_lock = threading.Lock()
_SESSION_TTL_SECONDS = 3600
_MAX_MCP_SESSIONS = 2000
_rate: dict[str, deque[float]] = defaultdict(deque)
_rate_lock = threading.Lock()


def _bearer(request: Request) -> dict[str, Any]:
    header = request.headers.get("authorization", "")
    scheme, _, secret = header.partition(" ")
    if scheme.lower() != "bearer" or not secret.strip():
        raise UnauthorizedError("请在 Authorization 请求头中使用 Bearer <MCP访问令牌>。请在平台“MCP接入”页创建令牌。")
    try:
        return mcp_governance.resolve_token(secret.strip())
    except UnauthorizedError:
        raise
    except Exception as exc:
        raise UnauthorizedError("MCP 访问令牌无效或已失效。") from exc


def _check_rate(token_id: str) -> bool:
    now = time.monotonic()
    with _rate_lock:
        q = _rate[token_id]
        while q and now - q[0] > 60: q.popleft()
        if len(q) >= 120: return False
        q.append(now); return True


@protocol_router.post("/mcp", include_in_schema=True)
async def mcp_endpoint(request: Request) -> Response:
    """MCP Streamable HTTP：POST JSON-RPC；回复 application/json，通知返回202。"""
    auth = _bearer(request)
    if not _check_rate(auth["tokenId"]):
        return JSONResponse(status_code=429, headers={"Retry-After": "60"}, content={"error": {"code": "MCP_RATE_LIMITED", "message": "该 MCP 令牌请求过于频繁，请稍后重试。"}})
    try:
        raw = await request.body()
        if len(raw) > 1024 * 1024: return JSONResponse(status_code=413, content={"error": {"code": "MCP_PAYLOAD_TOO_LARGE", "message": "MCP 请求体超过 1MB。"}})
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
    sid = request.headers.get("mcp-session-id")
    now_mono = time.monotonic()
    with _session_lock:
        saved = _sessions.get(sid) if sid else None
        if saved and (saved.get("tokenId") != auth["tokenId"] or now_mono - float(saved.get("seenAt") or 0) > _SESSION_TTL_SECONDS):
            _sessions.pop(sid, None)
            saved = None
        if saved:
            saved["seenAt"] = now_mono
        ctx = dict(saved["ctx"]) if saved else {"tokenId": auth["tokenId"], "clientName": request.headers.get("user-agent", "")[:100], "clientVersion": ""}
    response = mcp_protocol.dispatch(payload, auth, ctx)
    headers: dict[str, str] = {}
    if isinstance(payload, dict) and payload.get("method") == "initialize" and response is not None and "result" in response:
        new_sid = secrets.token_urlsafe(24)
        with _session_lock:
            for key in [k for k, v in _sessions.items() if now_mono - float(v.get("seenAt") or 0) > _SESSION_TTL_SECONDS]:
                _sessions.pop(key, None)
            while len(_sessions) >= _MAX_MCP_SESSIONS:
                _sessions.pop(min(_sessions, key=lambda k: _sessions[k].get("seenAt", 0)))
            _sessions[new_sid] = {"tokenId": auth["tokenId"], "ctx": ctx, "seenAt": now_mono}
        headers["Mcp-Session-Id"] = new_sid
    if response is None:
        return Response(status_code=202, headers=headers)
    return JSONResponse(content=response, headers=headers, media_type="application/json")


@protocol_router.delete("/mcp")
async def mcp_end(request: Request) -> Response:
    _bearer(request)
    sid = request.headers.get("mcp-session-id")
    if sid:
        with _session_lock: _sessions.pop(sid, None)
    return Response(status_code=204)


@protocol_router.get("/mcp")
async def mcp_get(_: Request) -> Response:
    return JSONResponse(status_code=405, headers={"Allow": "POST, DELETE"}, content={"error": {"code": "MCP_POST_REQUIRED", "message": "本服务为无状态 JSON 响应模式，请使用 MCP Streamable HTTP POST；不提供旧版 GET SSE 长连接。"}})


# ---------- 以下全部是平台网页会话管理的治理接口，不对 MCP 令牌或模型开放 ----------


class TokenInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(default_factory=lambda: ["read", "propose"])
    expiresInDays: int = Field(default=30, ge=1, le=365)


@router.get("/overview")
def overview(user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {"read": [], "preview": [], "propose": [], "write": []}
    for tool in mcp_registry.TOOLS:
        name = tool["name"]; scope = mcp_registry.TOOL_POLICIES[name]["requiredScope"]
        group = "preview" if name in mcp_registry.DRY_RUN_TOOL_NAMES else scope
        grouped[group].append({"name": name, "description": tool["description"], "annotations": tool["annotations"]})
    return {"endpoint": "/mcp", "transport": "MCP Streamable HTTP · 无状态 JSON 响应", "protocol": mcp_protocol.PROTOCOL, "serverInfo": mcp_protocol.SERVER_INFO, "contractVersion": mcp_contract.CONTRACT_VERSION, "contractResources": mcp_contract.catalog(), "auth": "Authorization: Bearer <个人访问令牌>", "currentUser": {"username": user["username"], "displayName": user.get("display_name") or "", "role": user.get("role")}, "scopes": [{"key": "read", "label": "read · 只读目录、Skills与草稿结构"}, {"key": "propose", "label": "propose · 只读试算、提交固定表样/工作区/草稿修订待审批提案"}, {"key": "write", "label": "write · 直接写入业务数据（立即生效，谨慎授予）"}], "tools": grouped, "toolCount": len(mcp_registry.TOOLS), "skills": [{"name": k, "title": v.splitlines()[0].lstrip("# ")} for k, v in mcp_registry.SKILLS.items()], "proposalTtlHours": mcp_governance.PROPOSAL_TTL_HOURS}


@router.get("/skills")
def skills(_: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"items": [{"name": k, "title": v.splitlines()[0].lstrip("# "), "content": v} for k, v in mcp_registry.SKILLS.items()]}


@router.get("/reference")
def reference(_: dict[str, Any] = Depends(require_editor)) -> Response:
    """正式 MCP 字段参考（样式、公式、草稿修订契约）；仅平台登录用户可读。"""
    try: mime, text = mcp_contract.read_resource("reference://mcp-reference")
    except KeyError as exc: raise ServiceError("MCP 参考文档暂不可用。", code="MCP_REFERENCE_MISSING", status=404) from exc
    return Response(content=text, media_type=mime + "; charset=utf-8")


@router.get("/tokens")
def tokens(user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"items": mcp_governance.list_tokens(user)}


@router.post("/tokens")
def create_token(payload: TokenInput, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return mcp_governance.create_token(user, payload.name, payload.scopes, payload.expiresInDays)


@router.post("/tokens/{token_id}/revoke")
def revoke_token(token_id: str, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return mcp_governance.revoke_token(token_id, user)


@router.get("/proposals")
def proposals(status: str | None = Query(default=None), limit: int = Query(default=100, ge=1, le=200), user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"items": mcp_governance.list_proposals(user, status, limit)}


@router.get("/proposals/{proposal_id}")
def proposal(proposal_id: str, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"proposal": mcp_governance.get_proposal(proposal_id, user)}


@router.post("/proposals/{proposal_id}/confirm")
def confirm_proposal(proposal_id: str, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"proposal": mcp_governance.confirm_proposal(proposal_id, user)}


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: str, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"proposal": mcp_governance.reject_proposal(proposal_id, user)}


@router.get("/audit")
def audit(limit: int = Query(default=100, ge=1, le=300), tool: str = Query(default="", max_length=80), user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"items": mcp_governance.list_audit(user, limit, tool)}
