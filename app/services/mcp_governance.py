"""外部 MCP 接入治理：个人访问令牌、平台级待确认提案、调用审计。

MCP 客户端只能提交提案，不能调用确认接口；确认/取消只允许已登录的平台用户在网页完成。
"""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import db
from . import auth_service, guided_compiler
from .errors import ConflictError, ForbiddenError, NotFoundError, ServiceError, UnauthorizedError

SCOPES = ("read", "propose", "write")
PROPOSAL_TTL_HOURS = 24


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def _hash_token(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _bad(message: str, code: str = "MCP_TOKEN_INVALID", status: int = 422) -> ServiceError:
    return ServiceError(message, code=code, status=status)


def _normalize_scopes(raw: Any) -> list[str]:
    if raw is None:
        return ["read", "propose"]
    if not isinstance(raw, list) or any(x not in SCOPES for x in raw):
        raise _bad("令牌作用域只能是 read、propose、write。", "MCP_SCOPE_INVALID")
    chosen = set(raw)
    chosen.add("read")
    return [x for x in SCOPES if x in chosen]


def create_token(user: dict[str, Any], name: str, scopes: Any = None, expiresInDays: int | None = 30) -> dict[str, Any]:
    if user.get("role") not in {"admin", "editor"}:
        raise ForbiddenError("只有管理员或编辑用户可以创建 MCP 访问令牌。")
    name = str(name or "").strip()
    if not name or len(name) > 80:
        raise _bad("请为令牌填写 1–80 字符的用途名称。", "MCP_TOKEN_NAME_INVALID")
    normalized = _normalize_scopes(scopes)
    if expiresInDays is None:
        expiresInDays = 30
    try: days = int(expiresInDays)
    except Exception as exc: raise _bad("有效期应为 1–365 天的整数。", "MCP_TOKEN_EXPIRY_INVALID") from exc
    if not 1 <= days <= 365:
        raise _bad("有效期应为 1–365 天，避免长期不轮换令牌。", "MCP_TOKEN_EXPIRY_INVALID")
    token_id = str(uuid.uuid4())
    secret = "rpt_mcp_" + secrets.token_urlsafe(32)
    now = _now(); expires = now + timedelta(days=days)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dbo.mcp_access_token WHERE user_id=? AND revoked_at IS NULL AND name=?", int(user["id"]), name)
        if cur.fetchone()[0]: raise ConflictError("你已有同名的有效 MCP 令牌，请换一个用途名称或撤销旧令牌。", "MCP_TOKEN_NAME_EXISTS")
        cur.execute("INSERT INTO dbo.mcp_access_token (id,user_id,username,name,token_prefix,token_hash,scopes,expires_at,created_at) VALUES (?,?,?,?,?,?,?,?,?)", token_id, int(user["id"]), str(user["username"]), name, secret[:18], _hash_token(secret), ",".join(normalized), expires, now)
    return {"token": {"id": token_id, "name": name, "scopes": normalized, "prefix": secret[:18], "expiresAt": _iso(expires), "createdAt": _iso(now), "username": user["username"]}, "secret": secret, "warning": "令牌明文只显示这一次。请立即保存到 Harness 的安全凭据存储，不要粘贴到提示词、代码仓库或聊天记录。"}


def list_tokens(user: dict[str, Any]) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        if user.get("role") == "admin":
            cur.execute("SELECT id,user_id,username,name,token_prefix,scopes,expires_at,revoked_at,last_used_at,created_at FROM dbo.mcp_access_token ORDER BY created_at DESC")
        else:
            cur.execute("SELECT id,user_id,username,name,token_prefix,scopes,expires_at,revoked_at,last_used_at,created_at FROM dbo.mcp_access_token WHERE user_id=? ORDER BY created_at DESC", int(user["id"]))
        rows = cur.fetchall()
    now = _now()
    items = []
    for r in rows:
        revoked, expires = r[7], r[6]
        state = "revoked" if revoked else ("expired" if expires and expires <= now else "active")
        items.append({"id": r[0], "userId": r[1], "username": r[2], "name": r[3], "prefix": r[4], "scopes": (r[5] or "").split(","), "expiresAt": _iso(expires), "revokedAt": _iso(revoked), "lastUsedAt": _iso(r[8]), "createdAt": _iso(r[9]), "state": state})
    return items


def revoke_token(token_id: str, user: dict[str, Any]) -> dict[str, Any]:
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("SELECT user_id,username FROM dbo.mcp_access_token WHERE id=?", token_id); row = cur.fetchone()
        if row is None: raise NotFoundError("MCP 令牌不存在。", "MCP_TOKEN_NOT_FOUND")
        if user.get("role") != "admin" and int(row[0]) != int(user["id"]): raise NotFoundError("MCP 令牌不存在。", "MCP_TOKEN_NOT_FOUND")
        cur.execute("UPDATE dbo.mcp_access_token SET revoked_at=COALESCE(revoked_at, SYSUTCDATETIME()) WHERE id=?", token_id)
    return {"id": token_id, "revoked": True}


def resolve_token(secret: str) -> dict[str, Any]:
    """只接受 Bearer 令牌明文，返回实际用户与作用域；任何失败都不透露原因。"""
    if not secret or not secret.startswith("rpt_mcp_") or len(secret) > 160:
        raise UnauthorizedError("MCP 访问令牌无效或已失效。")
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("SELECT id,user_id,name,scopes,expires_at,revoked_at FROM dbo.mcp_access_token WHERE token_hash=?", _hash_token(secret)); row = cur.fetchone()
        if row is None: raise UnauthorizedError("MCP 访问令牌无效或已失效。")
        now = _now()
        if row[5] is not None or (row[4] is not None and row[4] <= now): raise UnauthorizedError("MCP 访问令牌无效或已失效。")
        user = auth_service.get_user_by_id(int(row[1]))
        if user is None or not user.get("is_active", True) or user.get("role") not in {"admin", "editor"}: raise UnauthorizedError("MCP 访问令牌所属账号已停用或不再具备接入权限。")
        cur.execute("UPDATE dbo.mcp_access_token SET last_used_at=? WHERE id=?", now, row[0])
    return {"tokenId": row[0], "tokenName": row[2], "scopes": (row[3] or "read").split(","), "userId": int(row[1]), "user": user}


def _row_proposal(r: Any, include_payload: bool = False) -> dict[str, Any]:
    d = {"id": r[0], "userId": r[1], "username": r[2], "displayName": r[3] or "", "tokenId": r[4], "clientName": r[5] or "未登记的外部 MCP 客户端", "clientVersion": r[6] or "", "toolName": r[7], "action": r[8], "title": r[9], "summary": r[10] or "", "targetWorkspaceId": r[11], "preview": json.loads(r[12] or "null"), "status": r[13], "createdAt": _iso(r[14]), "expiresAt": _iso(r[15]), "confirmedBy": r[16] or "", "confirmedAt": _iso(r[17]), "execution": json.loads(r[18] or "null"), "error": r[19] or ""}
    if include_payload: d["payload"] = json.loads(r[20] or "null")
    return d


_PROPOSAL_COLS = "id,user_id,username,display_name,token_id,client_name,client_version,tool_name,action,title,summary,target_workspace_id,preview_json,status,created_at,expires_at,confirmed_by,confirmed_at,execution_json,error_message,payload_json"


def _expire_pending(cur: Any) -> None:
    cur.execute("UPDATE dbo.mcp_proposal SET status='expired' WHERE status='pending' AND expires_at<=SYSUTCDATETIME()")


def create_proposal(user: dict[str, Any], ctx: dict[str, Any], tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """校验并冻结提案。不执行任何业务写入；内容哈希用于确认时防替换。"""
    if "propose" not in ctx.get("scopes", []): raise ForbiddenError("当前 MCP 令牌没有 propose 作用域，不能提交待确认提案。")
    if user.get("role") not in {"admin", "editor"}: raise ForbiddenError("当前账号没有提交业务提案权限。")
    if tool_name == "propose_guided_fixed_template":
        raw = args.get("proposal") if isinstance(args.get("proposal"), dict) else {}
        # 导入以避免循环；registry 本身不写提案。
        from . import mcp_registry
        result = mcp_registry.call_tool(tool_name, args, user)
        compiled = result["proposal"]
        payload = {**compiled, "action": "create_fixed_template_draft"}
        tpl = compiled["template"]
        action = "create_fixed_template_draft"; title = f"{tpl['name']}（{tpl['code']}）"; summary = f"按受控取数向导同源配置创建固定表样草稿；目标工作区 {tpl['workspaceId']}，试算期间 {compiled.get('period')}，不自动发布。"; workspace_id = int(tpl["workspaceId"])
        preview = {"template": tpl, "period": compiled.get("period"), "values": compiled.get("preview") or {}, "warnings": compiled.get("warnings") or []}
    elif tool_name == "propose_workspace_creation":
        raw = {"code": args.get("code"), "name": args.get("name"), "description": args.get("description") or "", "reason": args.get("reason") or ""}
        result = guided_compiler.propose_workspace(raw, user)
        payload = result["proposal"]; ws = payload["workspace"]
        action = "create_workspace"; title = f"创建工作区：{ws['name']}（{ws['code']}）"; summary = payload.get("reason") or "用户指定目标工作区不存在，申请创建。"; workspace_id = None
        preview = {"workspace": ws, "reason": payload.get("reason") or ""}
    elif tool_name in {"propose_fixed_template_format_revision", "propose_fixed_template_formula_revision"}:
        from . import worksheet_revisions
        kind = "format" if tool_name == "propose_fixed_template_format_revision" else "formula"
        payload = worksheet_revisions.build_revision_proposal(user, kind, args)
        action = "revise_fixed_template_draft"
        label = "格式" if kind == "format" else "公式"
        title = f"修订固定表样草稿：{payload['templateName']}（{payload['templateCode']}）· {label}"
        if kind == "format":
            d = payload["preview"]["diff"]; count = len(d["styles"]) + len(d["columnWidths"]) + len(d["merges"]["added"]) + len(d["merges"]["removed"])
            summary = f"在草稿 r{payload['baseRevision']} 上提交 {count} 处格式修订；确认后保存为新的未发布草稿修订，不改变已发布版本。"
        else:
            changed = payload["preview"]["diff"]["changedCount"]; vcount = len(payload["preview"]["variableChanges"])
            summary = f"在草稿 r{payload['baseRevision']} 上提交公式修订（变量变化 {vcount} 项，报告期 {payload['preview']['period']} 试算值变化 {changed} 格）；确认后保存为新的未发布草稿修订，不自动发布。"
        workspace_id = int(payload["workspaceId"])
        preview = {**payload["preview"], "baseDraftHash": payload["baseDraftHash"], "proposedDraftHash": payload["proposedDraftHash"], "operationsCount": len(payload["operations"])}
    else:
        raise _bad("未知的待确认提案工具。", "MCP_PROPOSAL_TOOL_INVALID")
    proposal_id = str(uuid.uuid4()); now = _now(); expires = now + timedelta(hours=PROPOSAL_TTL_HOURS); digest = _canonical_hash(payload)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("INSERT INTO dbo.mcp_proposal (id,user_id,username,display_name,token_id,client_name,client_version,tool_name,action,title,summary,target_workspace_id,payload_json,preview_json,payload_hash,status,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", proposal_id, int(user["id"]), str(user["username"]), str(user.get("display_name") or ""), ctx.get("tokenId"), (ctx.get("clientName") or "")[:120], (ctx.get("clientVersion") or "")[:40], tool_name, action, title[:200], summary[:1000], workspace_id, json.dumps(payload, ensure_ascii=False, default=str), json.dumps(preview, ensure_ascii=False, default=str), digest, "pending", now, expires)
    return {"proposalId": proposal_id, "status": "awaiting_confirmation", "action": action, "title": title, "expiresAt": _iso(expires), "reviewUrl": "/mcp-access?tab=approvals&proposal=" + proposal_id, "preview": preview, "message": "提案已校验并冻结，尚未写入业务数据；上面的preview是提交时真实试算/差异快照，请登录平台打开审批中心核对后点击确认。MCP 令牌不能确认自己的提案。"}


def list_proposals(user: dict[str, Any], status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with db.meta_connection() as conn:
        cur = conn.cursor(); _expire_pending(cur)
        clauses = []; params: list[Any] = []
        if user.get("role") != "admin": clauses.append("user_id=?"); params.append(int(user["id"]))
        if status:
            if status not in {"pending", "confirmed", "rejected", "expired", "failed"}: raise _bad("提案状态筛选不正确。")
            clauses.append("status=?"); params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        cur.execute("SELECT " + _PROPOSAL_COLS + " FROM dbo.mcp_proposal" + where + " ORDER BY created_at DESC", *params)
        rows = cur.fetchall()[:max(1, min(limit, 200))]
    return [_row_proposal(r) for r in rows]


def get_proposal(proposal_id: str, user: dict[str, Any]) -> dict[str, Any]:
    with db.meta_connection() as conn:
        cur = conn.cursor(); _expire_pending(cur); cur.execute("SELECT " + _PROPOSAL_COLS + " FROM dbo.mcp_proposal WHERE id=?", proposal_id); r = cur.fetchone()
    if r is None or (user.get("role") != "admin" and r[2] != user.get("username")): raise NotFoundError("待确认提案不存在。", "MCP_PROPOSAL_NOT_FOUND")
    return _row_proposal(r, include_payload=False)


def _audit_confirmation(proposal: dict[str, Any], method: str, user: dict[str, Any], ok: bool, error: str = "") -> None:
    record_audit({"tokenId": proposal.get("tokenId"), "clientName": proposal.get("clientName"), "clientVersion": proposal.get("clientVersion")}, user, method, f"proposal/{proposal.get('action')}", {"proposalId": proposal.get("id")}, ok, 0, len(json.dumps(proposal.get("execution") or {}, ensure_ascii=False)), error or None)


def confirm_proposal(proposal_id: str, user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") not in {"admin", "editor"}: raise ForbiddenError("当前账号不能确认提案。")
    with db.meta_connection() as conn:
        cur = conn.cursor(); _expire_pending(cur); cur.execute("SELECT " + _PROPOSAL_COLS + " FROM dbo.mcp_proposal WHERE id=?", proposal_id); r = cur.fetchone()
    if r is None or (user.get("role") != "admin" and r[2] != user.get("username")): raise NotFoundError("待确认提案不存在。", "MCP_PROPOSAL_NOT_FOUND")
    before = _row_proposal(r)
    if before["status"] != "pending": raise ConflictError("该提案不在待确认状态（可能已确认、取消或过期）。", "MCP_PROPOSAL_NOT_PENDING")
    payload = json.loads(r[20] or "null")
    # 列表列顺序中 payload_hash 不在展示字段内，单独读取校验。
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT payload_hash FROM dbo.mcp_proposal WHERE id=?", proposal_id); stored_hash = cur.fetchone()[0]
    if _canonical_hash(payload) != stored_hash:
        _mark_failed(proposal_id, user, "提案内容与冻结时哈希不一致，已拒绝执行。")
        _audit_confirmation(before, "platform/confirm", user, False, "MCP_PROPOSAL_TAMPERED")
        raise ConflictError("提案内容校验失败，不能执行。", "MCP_PROPOSAL_TAMPERED")
    # 工作区创建只允许管理员确认；权限不足不应消耗提案。
    if before["action"] == "create_workspace" and user.get("role") != "admin":
        _audit_confirmation(before, "platform/confirm", user, False, "WORKSPACE_CREATE_FORBIDDEN")
        raise ForbiddenError("工作区创建提案仅管理员可确认。")
    now = _now(); actor = str(user.get("display_name") or user.get("username"))
    # Atomically claim the pending proposal before any side effect. Only the request
    # that changes pending -> processing may execute the business write.
    tampered = False
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT status,payload_hash FROM dbo.mcp_proposal WITH (UPDLOCK,HOLDLOCK) WHERE id=?", proposal_id)
        locked = cur.fetchone()
        if locked is None or locked[0] != "pending":
            raise ConflictError("该提案已被处理或过期，请刷新。", "MCP_PROPOSAL_NOT_PENDING")
        if _canonical_hash(payload) != str(locked[1]):
            cur.execute("UPDATE dbo.mcp_proposal SET status='failed',confirmed_by=?,confirmed_at=?,error_message=? WHERE id=? AND status='pending'", actor, now, "提案内容与冻结时哈希不一致，已拒绝执行。", proposal_id)
            tampered = True
        else:
            cur.execute("UPDATE dbo.mcp_proposal SET status='processing',confirmed_by=?,confirmed_at=? WHERE id=? AND status='pending'", actor, now, proposal_id)
            if cur.rowcount != 1:
                raise ConflictError("该提案已被其他请求处理，请刷新。", "MCP_PROPOSAL_NOT_PENDING")
    if tampered:
        _audit_confirmation(before, "platform/confirm", user, False, "MCP_PROPOSAL_TAMPERED")
        raise ConflictError("提案内容校验失败，不能执行。", "MCP_PROPOSAL_TAMPERED")
    try:
        execution = guided_compiler.execute_proposal(payload, user)
    except Exception as exc:
        message = getattr(exc, "message", str(exc))[:900]
        _mark_failed(proposal_id, user, message); _audit_confirmation(before, "platform/confirm", user, False, getattr(exc, "code", "MCP_PROPOSAL_EXECUTION_FAILED")); raise
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("UPDATE dbo.mcp_proposal SET status='confirmed',confirmed_by=?,confirmed_at=?,execution_json=?,error_message=NULL WHERE id=? AND status='processing'", actor, now, json.dumps(execution, ensure_ascii=False), proposal_id)
        if cur.rowcount != 1: raise ConflictError("提案状态已改变，请刷新。", "MCP_PROPOSAL_NOT_PENDING")
    result = get_proposal(proposal_id, user); _audit_confirmation(before, "platform/confirm", user, True)
    return result


def _mark_failed(proposal_id: str, user: dict[str, Any], message: str) -> None:
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("UPDATE dbo.mcp_proposal SET status='failed',confirmed_by=?,confirmed_at=?,error_message=? WHERE id=? AND status IN ('pending','processing')", str(user.get("display_name") or user.get("username")), _now(), message[:1000], proposal_id)


def reject_proposal(proposal_id: str, user: dict[str, Any]) -> dict[str, Any]:
    with db.meta_connection() as conn:
        cur = conn.cursor(); _expire_pending(cur); cur.execute("SELECT " + _PROPOSAL_COLS + " FROM dbo.mcp_proposal WHERE id=?", proposal_id); r = cur.fetchone()
    if r is None or (user.get("role") != "admin" and r[2] != user.get("username")): raise NotFoundError("待确认提案不存在。", "MCP_PROPOSAL_NOT_FOUND")
    before = _row_proposal(r)
    if before["status"] != "pending": raise ConflictError("该提案不在待确认状态。", "MCP_PROPOSAL_NOT_PENDING")
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("UPDATE dbo.mcp_proposal SET status='rejected',confirmed_by=?,confirmed_at=? WHERE id=? AND status='pending'", str(user.get("display_name") or user.get("username")), _now(), proposal_id)
    _audit_confirmation(before, "platform/reject", user, True)
    return get_proposal(proposal_id, user)


def record_audit(ctx: dict[str, Any], user: dict[str, Any], method: str, tool_name: str | None = None, args: Any = None, ok: bool = True, duration_ms: int = 0, result_bytes: int = 0, error_code: str | None = None) -> None:
    raw = json.dumps(args, ensure_ascii=False, default=str) if args is not None else None
    try:
        with db.meta_connection() as conn:
            cur = conn.cursor(); cur.execute("INSERT INTO dbo.mcp_audit_log (token_id,user_id,username,display_name,client_name,client_version,method,tool_name,arguments_json,ok,duration_ms,result_bytes,error_code,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ctx.get("tokenId"), int(user["id"]), str(user["username"]), str(user.get("display_name") or ""), (ctx.get("clientName") or "")[:120], (ctx.get("clientVersion") or "")[:40], method[:80], (tool_name or "")[:80] or None, raw, bool(ok), int(duration_ms), int(result_bytes), (error_code or "")[:80] or None, _now())
    except Exception:
        # 审计写入失败不能泄露凭据；由日志/监控发现数据库异常，业务结果不伪造成审计成功。
        import logging
        logging.getLogger("hengbao").exception("MCP audit write failed")


def list_audit(user: dict[str, Any], limit: int = 100, tool: str = "") -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); clauses = []; params: list[Any] = []
        if user.get("role") != "admin": clauses.append("user_id=?"); params.append(int(user["id"]))
        if tool: clauses.append("tool_name=?"); params.append(tool[:80])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        cur.execute("SELECT id,username,display_name,client_name,client_version,method,tool_name,arguments_json,ok,duration_ms,result_bytes,error_code,created_at FROM dbo.mcp_audit_log" + where + " ORDER BY id DESC", *params)
        rows = cur.fetchall()[:max(1, min(limit, 300))]
    def parse_arguments(raw: Any) -> Any:
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            # Legacy truncated audit rows must not take down the whole governance page.
            return {"_legacyTruncated": True, "preview": str(raw)[:1000]}
    return [{"id": r[0], "username": r[1], "displayName": r[2] or "", "clientName": r[3] or "", "clientVersion": r[4] or "", "method": r[5], "toolName": r[6] or "", "arguments": parse_arguments(r[7]), "ok": bool(r[8]), "durationMs": r[9], "resultBytes": r[10], "errorCode": r[11] or "", "createdAt": _iso(r[12])} for r in rows]
