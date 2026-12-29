"""对外的无状态 MCP 协议分发。只有业务读取、待审批提案与显式 write 作用域的直接业务写入。"""
from __future__ import annotations

import json
import time
from typing import Any

from .. import __version__
from . import mcp_contract, mcp_governance, mcp_registry
from .errors import ServiceError

PROTOCOL = "2025-03-26"
SUPPORTED_PROTOCOLS = {"2025-06-18", "2025-03-26", "2024-11-05"}
SERVER_INFO = {"name": "report-platform-mcp", "version": __version__}


def _error(rid: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None: error["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": error}


def _tool_result(data: Any = None, error: ServiceError | None = None) -> dict[str, Any]:
    if error is None:
        return {"content": [{"type": "text", "text": json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)}], "isError": False}
    return {"content": [{"type": "text", "text": json.dumps({"ok": False, "error": {"code": error.code, "message": error.message}}, ensure_ascii=False)}], "isError": True}


def dispatch(payload: Any, auth: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(payload, dict): return _error(None, -32600, "Invalid Request")
    rid = payload.get("id"); method = payload.get("method"); params = payload.get("params")
    if payload.get("jsonrpc") != "2.0" or not isinstance(method, str): return _error(rid, -32600, "Invalid Request")
    if method.startswith("notifications/"): return None
    if params is None: params = {}
    if not isinstance(params, dict): return _error(rid, -32602, "Invalid params")
    user = auth["user"]
    if method == "initialize":
        requested = str(params.get("protocolVersion") or "")
        info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        ctx["clientName"] = str(info.get("name") or ctx.get("clientName") or "")
        ctx["clientVersion"] = str(info.get("version") or ctx.get("clientVersion") or "")
        ctx["protocol"] = requested if requested in SUPPORTED_PROTOCOLS else PROTOCOL
        result = {"protocolVersion": ctx["protocol"], "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False, "listChanged": False}}, "serverInfo": SERVER_INFO, "instructions": f"自动填报平台的受控业务 MCP（公开契约 v{mcp_contract.CONTRACT_VERSION}）。先读取 resources skill://core 与对应业务 Skill；需要字段/样式/公式契约时读取 reference://mcp-reference、reference://capabilities、schema://… 和 examples://…；也可调用 guided_source_catalog 直接取得 capabilities。变更默认只能提交待审批提案，由已登录平台用户在 MCP 接入的审批中心确认。令牌作用域与所属用户权限同时生效。"}
    elif method == "ping": result = {}
    elif method == "tools/list": result = {"tools": mcp_registry.tools_for_scopes(auth["scopes"])}
    elif method == "resources/list":
        result = {"resources": [{"uri": f"skill://{k}", "name": k, "description": v.splitlines()[0].lstrip("# "), "mimeType": "text/markdown"} for k, v in mcp_registry.SKILLS.items()] + mcp_contract.resources()}
    elif method == "resources/read":
        uri = str(params.get("uri") or ""); key = uri.removeprefix("skill://")
        if uri.startswith("skill://"):
            if key not in mcp_registry.SKILLS: return _error(rid, -32002, "Resource not found", {"uri": uri})
            mime, text = "text/markdown", mcp_registry.SKILLS[key]
        else:
            try: mime, text = mcp_contract.read_resource(uri)
            except KeyError: return _error(rid, -32002, "Resource not found", {"uri": uri})
        result = {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}
        mcp_governance.record_audit(ctx, user, "resources/read", None, {"uri": uri}, True, 0, len(result["contents"][0]["text"]))
    elif method == "tools/call":
        name = str(params.get("name") or ""); args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        started = time.time(); ok = False; result_bytes = 0; error_code: str | None = None
        scope = mcp_registry.required_scope(name)
        if scope is None:
            exc = ServiceError("MCP 工具不存在或未对外开放。", code="MCP_TOOL_NOT_FOUND", status=404)
            result = _tool_result(error=exc); error_code = exc.code
        elif scope not in auth["scopes"]:
            exc = ServiceError(f"当前 MCP 令牌没有 {scope} 作用域，不能调用 {name}。请在平台为自己的接入令牌显式授予所需最小作用域。", code="MCP_SCOPE_REQUIRED", status=403, details={"requiredScope": scope})
            result = _tool_result(error=exc); error_code = exc.code
        elif name in mcp_registry.PROPOSE_TOOL_NAMES:
            try:
                data = mcp_governance.create_proposal(user, {**ctx, "scopes": auth["scopes"]}, name, args); result = _tool_result(data); ok = True
            except ServiceError as exc:
                result = _tool_result(error=exc); error_code = exc.code
            except ValueError as exc:
                result = _tool_result(error=ServiceError(str(exc)[:500], code="MCP_ARGS_INVALID", status=422)); error_code = "MCP_ARGS_INVALID"
        else:
            try:
                data = mcp_registry.call_tool(name, args, user); result = _tool_result(data); ok = True
            except ServiceError as exc:
                result = _tool_result(error=exc); error_code = exc.code
            except ValueError as exc:
                result = _tool_result(error=ServiceError(str(exc)[:500], code="MCP_ARGS_INVALID", status=422)); error_code = "MCP_ARGS_INVALID"
        result_bytes = len(json.dumps(result, ensure_ascii=False, default=str).encode("utf-8"))
        mcp_governance.record_audit(ctx, user, "tools/call", name, args, ok, int((time.time() - started) * 1000), result_bytes, error_code)
    else:
        return _error(rid, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": rid, "result": result}
