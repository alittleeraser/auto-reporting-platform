"""工作区递增长表（ledger）输出注册表：与固定网格表样并列的通用输出资产。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
import json
import re
from decimal import Decimal

from .. import db
from .errors import NotFoundError
from . import owner_collection_report
from . import ledger_engine
from .workspaces import ensure_access
from .errors import ServiceError


GENERATORS: dict[str, Callable[[str | None], Path]] = {
    "owner_collection_statistics": owner_collection_report.generate_full_report,
}


def _item(row: dict[str, Any]) -> dict[str, Any]:
    def load(raw: Any, default: Any) -> Any:
        if not raw:
            return default
        try:
            return json.loads(raw)
        except Exception:
            return default
    return {
        "id": row["id"], "workspaceId": row["workspace_id"], "code": row["code"], "name": row["name"],
        "description": row["description"] or "", "generatorKey": row["generator_key"],
        "rowRule": row["row_rule"] or "", "templateFile": row["template_file"] or "", "enabled": bool(row["enabled"]),
        "columns": load(row.get("columns_json"), []), "rules": load(row.get("rules_json"), {}),
        "builtin": row["generator_key"] != "declarative_ledger",
    }


def list_for_workspace(workspace_id: int) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.workspace_ledger_report WHERE workspace_id = ? AND enabled = 1 ORDER BY id", workspace_id)
        cols = [c[0] for c in cur.description]
        return [_item(dict(zip(cols, row))) for row in cur.fetchall()]


def generate(ledger_id: int, user: dict[str, Any], period: str | None = None) -> tuple[Path, dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.workspace_ledger_report WHERE id = ?", ledger_id)
        cols = [c[0] for c in cur.description]
        raw = cur.fetchone()
        if not raw:
            raise NotFoundError("递增台账定义不存在。", "LEDGER_REPORT_NOT_FOUND")
        ledger = _item(dict(zip(cols, raw)))
    ensure_access(user, ledger["workspaceId"])
    if ledger["generatorKey"] == "declarative_ledger":
        return ledger_engine.generate_declarative(ledger, period), ledger
    generator = GENERATORS.get(ledger["generatorKey"])
    if generator is None:
        raise NotFoundError(f"未注册的台账生成器：{ledger['generatorKey']}", "LEDGER_GENERATOR_MISSING")
    return generator(period), ledger


def create_ledger(workspace_id: int, payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    ensure_access(user, workspace_id, write=True)
    if user.get("role") != "admin":
        raise ServiceError("目前只有管理员可以定义递增台账。", code="LEDGER_DEFINE_FORBIDDEN", status=403)
    code = str(payload.get("code") or "").strip()
    name = str(payload.get("name") or "").strip()
    if not re.match(r"^[a-z][a-z0-9_]{2,49}$", code) or not name:
        raise ServiceError("台账编码需小写字母开头（3–50位），且名称不能为空。", code="LEDGER_META_INVALID", status=422)
    columns, rules = ledger_engine.validate_definition(payload.get("columns"), payload.get("rules"))
    row_rule = "按" + ("确认日期" if rules.get("periodField") == "confirm_date" else "收款日期") + "所属月份新增行；每张发票一行，按 seq 升序；生成完整视图。"
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.workspace_ledger_report WHERE workspace_id=? AND code=?", workspace_id, code)
        if cur.fetchone():
            raise ServiceError("该工作区已有相同编码的递增台账。", code="LEDGER_CODE_DUPLICATE", status=409)
        cur.execute(
            "INSERT INTO dbo.workspace_ledger_report (workspace_id, code, name, description, generator_key, row_rule, template_file, columns_json, rules_json, created_by) VALUES (?, ?, ?, ?, 'declarative_ledger', ?, NULL, ?, ?, ?)",
            workspace_id, code, name[:160], str(payload.get("description") or "")[:500], row_rule,
            json.dumps(columns, ensure_ascii=False), json.dumps(rules, ensure_ascii=False), str(user.get("username") or "admin"),
        )
        cur.execute("SELECT @@IDENTITY")
        ledger_id = int(cur.fetchone()[0])
    return {"id": ledger_id}


def update_ledger(ledger_id: int, payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise ServiceError("目前只有管理员可以定义递增台账。", code="LEDGER_DEFINE_FORBIDDEN", status=403)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT workspace_id, generator_key FROM dbo.workspace_ledger_report WHERE id=?", ledger_id)
        row = cur.fetchone()
    if not row:
        raise NotFoundError("递增台账定义不存在。", "LEDGER_REPORT_NOT_FOUND")
    ensure_access(user, int(row[0]), write=True)
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ServiceError("名称不能为空。", code="LEDGER_META_INVALID", status=422)
    if row[1] != "declarative_ledger":
        with db.meta_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE dbo.workspace_ledger_report SET name=?, description=? WHERE id=?", name[:160], str(payload.get("description") or "")[:500], ledger_id)
        return {"id": ledger_id}
    columns, rules = ledger_engine.validate_definition(payload.get("columns"), payload.get("rules"))
    row_rule = "按" + ("确认日期" if rules.get("periodField") == "confirm_date" else "收款日期") + "所属月份新增行；每张发票一行，按 seq 升序；生成完整视图。"
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE dbo.workspace_ledger_report SET name=?, description=?, row_rule=?, columns_json=?, rules_json=? WHERE id=?", name[:160], str(payload.get("description") or "")[:500], row_rule, json.dumps(columns, ensure_ascii=False), json.dumps(rules, ensure_ascii=False), ledger_id)
    return {"id": ledger_id}


def delete_ledger(ledger_id: int, user: dict[str, Any]) -> None:
    if user.get("role") != "admin":
        raise ServiceError("目前只有管理员可以定义递增台账。", code="LEDGER_DEFINE_FORBIDDEN", status=403)
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("SELECT workspace_id, generator_key FROM dbo.workspace_ledger_report WHERE id=?", ledger_id); row = cur.fetchone()
        if not row: return
        ensure_access(user, int(row[0]), write=True)
        if row[1] != "declarative_ledger":
            raise ServiceError("系统内置台账不能删除。", code="LEDGER_BUILTIN_READONLY", status=422)
        cur.execute("DELETE FROM dbo.workspace_ledger_report WHERE id=?", ledger_id)


def preview_ledger(ledger_id: int, user: dict[str, Any], period: str | None = None) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.workspace_ledger_report WHERE id=?", ledger_id)
        cols = [c[0] for c in cur.description]; raw = cur.fetchone()
        if not raw:
            raise NotFoundError("递增台账定义不存在。", "LEDGER_REPORT_NOT_FOUND")
        ledger = _item(dict(zip(cols, raw)))
    ensure_access(user, ledger["workspaceId"])
    if ledger["generatorKey"] != "declarative_ledger":
        raise ServiceError("系统内置台账按固定模板生成，请直接下载完整上报工作簿。", code="LEDGER_PREVIEW_UNAVAILABLE", status=422)
    rows = ledger_engine.compute(ledger["columns"], ledger["rules"], period)
    def serial(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value
    return {
        "columns": ledger["columns"],
        "total": len(rows),
        "rows": [{k: serial(v) for k, v in row.items()} for row in rows[:50]],
    }
