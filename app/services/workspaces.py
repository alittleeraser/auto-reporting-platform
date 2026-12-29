"""项目工作区：成员隔离、项目手工输入表与 Excel 导入批次（阶段一/二）。"""

from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .. import db
from .errors import ConflictError, NotFoundError, ServiceError
from .manual import PERIOD_RE, list_periods
from .numeric import parse_decimal


CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,39}$")
FIELD_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
FIELD_FORMATS = {"number2", "percent", "integer"}
MEMBER_ROLES = {"owner", "editor", "viewer"}
MEMBER_ROLE_LABELS = {"owner": "拥有者", "editor": "编辑者", "viewer": "查看者"}
MEMBER_ROLE_ALIASES = {**{key: key for key in MEMBER_ROLES}, **{label: key for key, label in MEMBER_ROLE_LABELS.items()}}
MAX_IMPORT_BYTES = 8 * 1024 * 1024
MAX_IMPORT_ROWS = 5000


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _bad(message: str, code: str = "WORKSPACE_INVALID", status: int = 422) -> ServiceError:
    return ServiceError(message, code=code, status=status)


def _is_admin(user: dict[str, Any]) -> bool:
    # 只有平台管理员全局放行。平台 editor 仍必须具有工作区成员关系，
    # 项目 write 权限再取平台角色与工作区角色的交集。
    return user.get("role") == "admin"


def ensure_access(user: dict[str, Any], workspace_id: int, *, write: bool = False) -> None:
    if _is_admin(user):
        return
    if write and user.get("role") not in {"admin", "editor"}:
        raise ServiceError("当前账号为只读角色，不能修改项目工作区数据。", code="WORKSPACE_READ_ONLY", status=403)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT role FROM dbo.project_workspace_member WHERE workspace_id = ? AND username = ?",
            int(workspace_id), str(user.get("username") or ""),
        )
        row = cur.fetchone()
    if row is None:
        raise ServiceError("你不在该项目工作区中，无法访问其数据。", code="WORKSPACE_ACCESS_DENIED", status=403)
    if write and row[0] == "viewer":
        raise ServiceError("只读成员不能修改项目工作区数据。", code="WORKSPACE_READ_ONLY", status=403)


def search_users(query: str = "", limit: int = 30) -> list[dict[str, Any]]:
    """工作区成员选择器：按账号或姓名模糊搜索数据库中的真实用户。"""

    term = str(query or "").strip()[:80]
    limit = max(1, min(int(limit), 50))
    pattern = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    system_labels = {"admin": "管理员", "editor": "编辑用户", "viewer": "查看用户"}
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT TOP (?) username, display_name, role FROM dbo.app_user "
            "WHERE username LIKE ? ESCAPE '\\' OR display_name LIKE ? ESCAPE '\\' "
            "ORDER BY CASE WHEN username = ? THEN 0 ELSE 1 END, username",
            limit, pattern, pattern, term,
        )
        return [
            {"username": row[0], "displayName": row[1], "systemRole": row[2], "systemRoleLabel": system_labels.get(row[2], row[2])}
            for row in cur.fetchall()
        ]


def list_local_entry_tables(user: dict[str, Any]) -> list[dict[str, Any]]:
    """全局手工录入入口的局部查询投影：只列当前用户可访问工作区的项目输入表。"""
    allowed = {int(item["id"]): item["name"] for item in list_workspaces(user)}
    if not allowed:
        return []
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id,workspace_id,code,name,description,created_by,created_at,carry_forward FROM dbo.project_input_table ORDER BY workspace_id,id")
        rows = cur.fetchall()
    return [{"id": r[0], "workspaceId": r[1], "workspaceName": allowed.get(int(r[1]), ""), "code": r[2], "name": r[3], "description": r[4] or "", "createdBy": r[5], "createdAt": _iso(r[6]), "carryForward": bool(r[7]), "scope": "local", "scopeLabel": "项目局部"} for r in rows if int(r[1]) in allowed]


def _ws_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "code": row["code"], "name": row["name"],
        "description": row.get("description") or "", "owner": row["owner_name"],
        "isDefault": bool(row.get("is_default")), "createdBy": row["created_by"],
        "createdAt": _iso(row["created_at"]),
    }


def list_workspaces(user: dict[str, Any]) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        if _is_admin(user):
            cur.execute("SELECT * FROM dbo.project_workspace ORDER BY is_default DESC, id")
            rows = [_rowdict(cur, row) for row in cur.fetchall()]
        else:
            cur.execute(
                "SELECT w.* FROM dbo.project_workspace w INNER JOIN dbo.project_workspace_member m "
                "ON m.workspace_id = w.id WHERE m.username = ? ORDER BY w.is_default DESC, w.id",
                str(user.get("username") or ""),
            )
            rows = [_rowdict(cur, row) for row in cur.fetchall()]
        result = []
        for row in rows:
            item = _ws_dict(row)
            cur.execute("SELECT COUNT(*) FROM dbo.worksheet_template WHERE workspace_id = ?", row["id"])
            grid_count = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM dbo.context_template WHERE workspace_id = ?", row["id"])
            context_count = int(cur.fetchone()[0])
            item["gridTemplateCount"] = grid_count
            item["contextTemplateCount"] = context_count
            item["templateCount"] = grid_count + context_count
            cur.execute("SELECT COUNT(*) FROM dbo.project_input_table WHERE workspace_id = ?", row["id"])
            item["inputTableCount"] = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM dbo.public_variable WHERE workspace_id = ?", row["id"])
            item["variableCount"] = int(cur.fetchone()[0])
            cur.execute("SELECT m.username, m.role, u.display_name FROM dbo.project_workspace_member m LEFT JOIN dbo.app_user u ON u.username=m.username WHERE m.workspace_id = ? ORDER BY m.username", row["id"])
            item["members"] = [{"username": r[0], "displayName": r[2] or r[0], "role": r[1], "roleLabel": MEMBER_ROLE_LABELS.get(r[1], r[1])} for r in cur.fetchall()]
            result.append(item)
    return result


def get_workspace(workspace_id: int, user: dict[str, Any] | None = None) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.project_workspace WHERE id = ?", int(workspace_id))
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("项目工作区不存在。", "WORKSPACE_NOT_FOUND")
        item = _ws_dict(_rowdict(cur, row))
        item["periods"] = list_periods()
        if user is not None:
            ensure_access(user, workspace_id)
        cur.execute("SELECT m.username, m.role, m.created_at, u.display_name FROM dbo.project_workspace_member m LEFT JOIN dbo.app_user u ON u.username=m.username WHERE m.workspace_id = ? ORDER BY m.username", workspace_id)
        item["members"] = [{"username": r[0], "displayName": r[3] or r[0], "role": r[1], "roleLabel": MEMBER_ROLE_LABELS.get(r[1], r[1]), "createdAt": _iso(r[2])} for r in cur.fetchall()]
        cur.execute("SELECT * FROM dbo.worksheet_template WHERE workspace_id = ? ORDER BY id", workspace_id)
        item["templates"] = [
            {"code": r["code"], "name": r["name"], "engine": "grid", "publishedVersion": r["published_version"], "draftRevision": r["draft_revision"]}
            for r in (_rowdict(cur, r) for r in cur.fetchall())
        ]
        cur.execute("SELECT code,name,description,dataset_code,published_version,draft_revision,draft_updated_at FROM dbo.context_template WHERE workspace_id = ? ORDER BY id", workspace_id)
        item["contextTemplates"] = [
            {
                "code": r["code"], "name": r["name"], "description": r.get("description") or "", "engine": "context",
                "workspaceId": workspace_id, "datasetCode": r["dataset_code"], "publishedVersion": r["published_version"], "draftRevision": r["draft_revision"],
                "updatedAt": _iso(r["draft_updated_at"]),
            }
            for r in (_rowdict(cur, r) for r in cur.fetchall())
        ]
        cur.execute("SELECT * FROM dbo.project_input_table WHERE workspace_id = ? ORDER BY id", workspace_id)
        item["inputTables"] = [
            {"id": r["id"], "code": r["code"], "name": r["name"], "description": r.get("description") or ""}
            for r in (_rowdict(cur, r) for r in cur.fetchall())
        ]
        cur.execute("SELECT code,name,description,primary_key,current_version,updated_at,fields_json FROM dbo.dataset WHERE workspace_id=? ORDER BY code", workspace_id)
        item["datasets"] = [
            {"code": r[0], "name": r[1], "description": r[2] or "", "primaryKey": r[3], "currentVersion": int(r[4]), "updatedAt": _iso(r[5]), "fieldCount": len(json.loads(r[6] or "[]"))}
            for r in cur.fetchall()
        ]
        cur.execute(
            "SELECT h.code, h.current_version AS version, v.name, v.description, v.expression, v.format, h.workspace_id "
            "FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v ON v.code=h.code AND v.version=h.current_version "
            "WHERE h.workspace_id = ? ORDER BY h.created_at",
            workspace_id,
        )
        item["variables"] = [
            {"code": r["code"], "name": r["name"], "description": r.get("description") or "", "expression": r["expression"], "format": r["format"], "version": r["version"], "scope": "project", "workspaceId": r["workspace_id"]}
            for r in (_rowdict(cur, r) for r in cur.fetchall())
        ]
        cur.execute("SELECT TOP (20) b.*, t.code AS table_code, t.name AS table_name FROM dbo.project_import_batch b INNER JOIN dbo.project_input_table t ON t.id=b.table_id WHERE b.workspace_id = ? ORDER BY b.created_at DESC, b.id DESC", workspace_id)
        item["importBatches"] = [
            {"id": r["id"], "tableId": r["table_id"], "tableCode": r["table_code"], "tableName": r["table_name"], "filename": r["filename"], "rowCount": r["row_count"], "periodFrom": r["period_from"], "periodTo": r["period_to"], "status": r["status"], "message": r.get("message") or "", "createdBy": r["created_by"], "createdAt": _iso(r["created_at"])}
            for r in (_rowdict(cur, r) for r in cur.fetchall())
        ]
    return item


def create_workspace(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    code = str(payload.get("code") or "").strip().lower()
    name = str(payload.get("name") or "").strip()
    if not CODE_RE.match(code):
        raise _bad("工作区编码需以小写字母开头，只含小写字母、数字、下划线，长度 3–40。", "WORKSPACE_CODE_INVALID")
    if not name or len(name) > 120:
        raise _bad("工作区名称不能为空且不超过 120 字符。", "WORKSPACE_NAME_INVALID")
    desc = str(payload.get("description") or "").strip()
    if len(desc) > 500:
        raise _bad("工作区说明不能超过 500 字符。", "WORKSPACE_DESCRIPTION_TOO_LONG")
    username = str(user.get("username") or "")
    display = str(user.get("display_name") or username)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.project_workspace WHERE code = ?", code)
        if cur.fetchone():
            raise ConflictError("工作区编码已存在。", "WORKSPACE_CODE_EXISTS")
        cur.execute(
            "INSERT INTO dbo.project_workspace (code, name, description, owner_name, is_default, created_by, created_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
            code, name, desc or None, display, display, now,
        )
        cur.execute("SELECT id FROM dbo.project_workspace WHERE code = ?", code)
        workspace_id = int(cur.fetchone()[0])
        cur.execute("INSERT INTO dbo.project_workspace_member (workspace_id, username, role, created_at) VALUES (?, ?, 'owner', ?)", workspace_id, username, now)
        # 平台管理员均为工作区所有者，便于统一维护；业务成员按需追加。
        cur.execute("SELECT username FROM dbo.app_user WHERE role = 'admin'")
        for (admin_user,) in cur.fetchall():
            if admin_user != username:
                cur.execute("SELECT 1 FROM dbo.project_workspace_member WHERE workspace_id=? AND username=?", workspace_id, admin_user)
                if not cur.fetchone():
                    cur.execute("INSERT INTO dbo.project_workspace_member (workspace_id, username, role, created_at) VALUES (?, ?, 'owner', ?)", workspace_id, admin_user, now)
    return get_workspace(workspace_id, user)


def update_workspace(workspace_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """修改工作区显示名称/说明；编码是资产归属与路由稳定标识，创建后不改。"""
    name = str(payload.get("name") or "").strip()
    desc = str(payload.get("description") or "").strip()
    if not name or len(name) > 120:
        raise _bad("工作区名称不能为空且不超过 120 字符。", "WORKSPACE_NAME_INVALID")
    if len(desc) > 500:
        raise _bad("工作区说明不能超过 500 字符。", "WORKSPACE_DESCRIPTION_TOO_LONG")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE dbo.project_workspace SET name=?, description=? WHERE id=?", name, desc or None, int(workspace_id))
        if cur.rowcount == 0:
            raise NotFoundError("项目工作区不存在。", "WORKSPACE_NOT_FOUND")
    return get_workspace(int(workspace_id))


def set_workspace_member(workspace_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    username = str(payload.get("username") or "").strip()
    role = str(payload.get("role") or "").strip()
    role = MEMBER_ROLE_ALIASES.get(role, role)
    if role not in MEMBER_ROLES:
        raise _bad("成员角色只能是拥有者、编辑者或查看者。", "WORKSPACE_ROLE_INVALID")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.project_workspace WHERE id = ?", workspace_id)
        if not cur.fetchone():
            raise NotFoundError("项目工作区不存在。", "WORKSPACE_NOT_FOUND")
        cur.execute("SELECT 1 FROM dbo.app_user WHERE username = ?", username)
        if not cur.fetchone():
            raise NotFoundError(f"用户不存在：{username}", "USER_NOT_FOUND")
        cur.execute(
            "UPDATE dbo.project_workspace_member SET role = ? WHERE workspace_id = ? AND username = ?",
            role, workspace_id, username,
        )
        if cur.rowcount == 0:
            cur.execute("INSERT INTO dbo.project_workspace_member (workspace_id, username, role) VALUES (?, ?, ?)", workspace_id, username, role)
    return get_workspace(workspace_id)


def remove_workspace_member(workspace_id: int, username: str) -> dict[str, Any]:
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT role FROM dbo.project_workspace_member WHERE workspace_id = ? AND username = ?", workspace_id, username)
        row = cur.fetchone()
        if row is None:
            return get_workspace(workspace_id)
        if row[0] == "owner":
            cur.execute("SELECT COUNT(*) FROM dbo.project_workspace_member WHERE workspace_id = ? AND role = 'owner'", workspace_id)
            if int(cur.fetchone()[0]) <= 1:
                raise _bad("工作区至少需要保留一名拥有者，不能移除最后一位拥有者。", "WORKSPACE_LAST_OWNER")
        cur.execute("DELETE FROM dbo.project_workspace_member WHERE workspace_id = ? AND username = ?", workspace_id, username)
    return get_workspace(workspace_id)


def _norm_number(raw: Any, label: str = "数值", fmt: str = "number2") -> str:
    if isinstance(raw, bool) or raw is None:
        raise _bad(f"{label}必须是数字。", "PROJECT_INPUT_INVALID")
    text = str(raw).strip().replace(",", "").replace("，", "")
    try:
        if fmt == "percent" and text.endswith("%"):
            number = parse_decimal(text[:-1].strip()) / Decimal("100")
        else:
            number = parse_decimal(text)
        return format(number, "f")
    except ValueError as exc:
        raise _bad(f"{label}应为有效且量级合理的数字（{exc}）。", "PROJECT_INPUT_INVALID") from exc


def _input_table_dict(cur: Any, row: dict[str, Any], period: str | None = None) -> dict[str, Any]:
    item = {
        "id": row["id"], "workspaceId": row["workspace_id"], "code": row["code"], "name": row["name"],
        "description": row.get("description") or "", "createdBy": row["created_by"], "createdAt": _iso(row["created_at"]),
        "carryForward": bool(row.get("carry_forward")),
    }
    cur.execute("SELECT * FROM dbo.project_input_field WHERE table_id = ? ORDER BY sort_order, id", row["id"])
    fields = [_rowdict(cur, f) for f in cur.fetchall()]
    out_fields = []
    values: dict[str, Any] = {}
    inherited_from = None
    period_stored = False
    if period is not None:
        source_period = period
        cur.execute("SELECT TOP (1) v.period FROM dbo.project_input_value v INNER JOIN dbo.project_input_field f ON f.id=v.field_id WHERE f.table_id=? AND v.period=? AND LTRIM(RTRIM(v.value))<>''", row["id"], period)
        if cur.fetchone():
            period_stored = True
        elif bool(row.get("carry_forward")):
            cur.execute("SELECT MAX(v.period) FROM dbo.project_input_value v INNER JOIN dbo.project_input_field f ON f.id=v.field_id WHERE f.table_id=? AND v.period<? AND LTRIM(RTRIM(v.value))<>''", row["id"], period)
            previous = cur.fetchone()[0]
            if previous:
                inherited_from = str(previous).strip()
                source_period = inherited_from
        cur.execute(
            "SELECT f.code, v.value, v.updated_by, v.updated_at FROM dbo.project_input_field f LEFT JOIN dbo.project_input_value v "
            "ON v.field_id=f.id AND v.period=? WHERE f.table_id=? ORDER BY f.sort_order, f.id", source_period, row["id"],
        )
        for code, value, updated_by, updated_at in cur.fetchall():
            if value is not None:
                values[code] = {"value": str(value), "updatedBy": updated_by or "", "updatedAt": _iso(updated_at)}
    for f in fields:
        out_fields.append({"id": f["id"], "code": f["code"], "name": f["name"], "unit": f.get("unit") or "", "format": f["format"], "value": values.get(f["code"], {}).get("value", ""), "updatedBy": values.get(f["code"], {}).get("updatedBy", ""), "updatedAt": values.get(f["code"], {}).get("updatedAt")})
    item["fields"] = out_fields
    item["period"] = period
    item["periodStored"] = period_stored
    item["inheritedFromPeriod"] = inherited_from
    item["missingKeys"] = [f["code"] for f in fields if not values.get(f["code"], {}).get("value")]
    return item


def create_input_table(workspace_id: int, payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    ensure_access(user, workspace_id, write=True)
    code = str(payload.get("code") or "").strip().lower()
    name = str(payload.get("name") or "").strip()
    desc = str(payload.get("description") or "").strip()
    if not CODE_RE.match(code):
        raise _bad("输入表编码需以小写字母开头，只含小写字母、数字、下划线，长度 3–40。", "PROJECT_INPUT_TABLE_CODE_INVALID")
    if not name or len(name) > 120 or len(desc) > 500:
        raise _bad("输入表名称不能为空（≤120 字符），说明≤500 字符。", "PROJECT_INPUT_TABLE_INVALID")
    raw_fields = payload.get("fields")
    if not isinstance(raw_fields, list) or not raw_fields or len(raw_fields) > 60:
        raise _bad("输入表需要 1–60 个字段。", "PROJECT_INPUT_FIELD_INVALID")
    fields = []
    seen_codes: set[str] = set()
    seen_names: set[str] = set()
    for index, raw in enumerate(raw_fields, start=1):
        if not isinstance(raw, dict):
            raise _bad(f"第 {index} 个字段格式不正确。", "PROJECT_INPUT_FIELD_INVALID")
        fc = str(raw.get("code") or "").strip().lower()
        fn = str(raw.get("name") or "").strip()
        fmt = str(raw.get("format") or "number2").strip()
        unit = str(raw.get("unit") or "").strip()
        if not FIELD_CODE_RE.match(fc) or not fn or len(fn) > 120 or fmt not in FIELD_FORMATS or len(unit) > 30:
            raise _bad(f"第 {index} 个字段编码/名称/格式/单位不正确。", "PROJECT_INPUT_FIELD_INVALID")
        if fc in seen_codes or fn in seen_names:
            raise _bad(f"字段编码或名称重复：{fc} / {fn}", "PROJECT_INPUT_FIELD_INVALID")
        seen_codes.add(fc)
        seen_names.add(fn)
        fields.append((fc, fn, unit or None, fmt, index))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    display = str(user.get("display_name") or user.get("username") or "系统")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.project_input_table WHERE workspace_id=? AND code=?", workspace_id, code)
        if cur.fetchone():
            raise ConflictError("该项目工作区已存在同编码输入表。", "PROJECT_INPUT_TABLE_EXISTS")
        cur.execute("INSERT INTO dbo.project_input_table (workspace_id, code, name, description, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)", workspace_id, code, name, desc or None, display, now)
        cur.execute("SELECT id FROM dbo.project_input_table WHERE workspace_id=? AND code=?", workspace_id, code)
        table_id = int(cur.fetchone()[0])
        for fc, fn, unit, fmt, index in fields:
            cur.execute("INSERT INTO dbo.project_input_field (table_id, code, name, unit, format, sort_order) VALUES (?, ?, ?, ?, ?, ?)", table_id, fc, fn, unit, fmt, index)
    return get_input_table(table_id)


def get_input_table(table_id: int, period: str | None = None, user: dict[str, Any] | None = None) -> dict[str, Any]:
    if period is not None and (not isinstance(period, str) or not PERIOD_RE.match(period)):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID", status=422)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.project_input_table WHERE id = ?", int(table_id))
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("项目输入表不存在。", "PROJECT_INPUT_TABLE_NOT_FOUND")
        data = _rowdict(cur, row)
        if user is not None:
            ensure_access(user, data["workspace_id"])
        return _input_table_dict(cur, data, period)


def save_input_values(table_id: int, period: str, values: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(period, str) or not PERIOD_RE.match(period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID", status=422)
    if not isinstance(values, dict):
        raise _bad("手填值应为字段编码到数值的映射。", "PROJECT_INPUT_INVALID")
    table = get_input_table(table_id)
    ensure_access(user, table["workspaceId"], write=True)
    by_code = {f["code"]: f for f in table["fields"]}
    normalized: dict[str, str] = {}
    for code, raw in values.items():
        if code not in by_code:
            raise _bad(f"字段 {code} 不存在。", "PROJECT_INPUT_FIELD_INVALID")
        if raw is None or str(raw).strip() == "":
            normalized[code] = ""
        else:
            normalized[code] = _norm_number(raw, f"字段 {code} ", by_code[code]["format"])
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    display = str(user.get("display_name") or user.get("username") or "")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        for code, raw in normalized.items():
            field_id = by_code[code]["id"]
            cur.execute("DELETE FROM dbo.project_input_value WHERE field_id=? AND period=?", field_id, period)
            if raw:
                cur.execute("INSERT INTO dbo.project_input_value (field_id, period, value, updated_by, updated_at) VALUES (?, ?, ?, ?, ?)", field_id, period, raw, display, now)
    return get_input_table(table_id, period, user)


def input_template_workbook(table_id: int, user: dict[str, Any] | None = None) -> bytes:
    from openpyxl import Workbook

    table = get_input_table(table_id, user=user)
    wb = Workbook()
    ws = wb.active
    ws.title = "项目手工输入"
    headers = ["期间"] + [f["name"] for f in table["fields"]]
    ws.append(headers)
    ws.append(["2026-11"] + [""] * len(table["fields"]))
    ws.column_dimensions["A"].width = 14
    for col in range(2, len(headers) + 1):
        ws.column_dimensions[ws.cell(1, col).column_letter].width = 22
    ws.freeze_panes = "B2"
    # 注释行：字段编码/格式提示，解析时只看前两列数据区，不把它当数据。
    notes = wb.create_sheet("字段说明")
    notes.append(["字段名称", "字段编码", "格式", "单位"])
    for f in table["fields"]:
        notes.append([f["name"], f["code"], f["format"], f["unit"]])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def import_input_file(table_id: int, filename: str, content: bytes, user: dict[str, Any]) -> dict[str, Any]:
    from openpyxl import load_workbook

    table = get_input_table(table_id)
    ensure_access(user, table["workspaceId"], write=True)
    if not filename.lower().endswith(".xlsx"):
        raise _bad("仅支持 .xlsx 文件。", "PROJECT_IMPORT_FILE_INVALID")
    if not content or len(content) > MAX_IMPORT_BYTES:
        raise _bad("导入文件为空或超过 8 MB。", "PROJECT_IMPORT_FILE_INVALID")
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        ws = wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        wb.close()
    except Exception as exc:
        raise _bad("无法解析 Excel 文件，请确认是有效的 .xlsx。", "PROJECT_IMPORT_FILE_INVALID") from exc
    if not rows:
        raise _bad("工作表为空。", "PROJECT_IMPORT_FILE_INVALID")
    headers = [str(value).strip() if value is not None else "" for value in rows[0]]
    if not headers or not any(headers):
        raise _bad("第一行应为表头。", "PROJECT_IMPORT_HEADER_INVALID")
    period_col = None
    mapped: dict[int, dict[str, Any]] = {}
    fields_by_name = {f["name"]: f for f in table["fields"]}
    fields_by_code = {f["code"]: f for f in table["fields"]}
    unknown = []
    for idx, header in enumerate(headers):
        if not header:
            continue
        if header in {"期间", "归属期间", "period", "Period"}:
            period_col = idx
        elif header in fields_by_name:
            mapped[idx] = fields_by_name[header]
        elif header in fields_by_code:
            mapped[idx] = fields_by_code[header]
        else:
            unknown.append(header)
    if period_col is None:
        raise _bad("表头缺少「期间」列（格式 YYYY-MM）。", "PROJECT_IMPORT_HEADER_INVALID")
    if not mapped:
        raise _bad("表头没有匹配到该输入表的任何字段名称或编码。", "PROJECT_IMPORT_HEADER_INVALID")
    if unknown:
        raise _bad(f"表头存在无法识别的列：{'、'.join(unknown)}。请下载本表最新导入模板。", "PROJECT_IMPORT_HEADER_INVALID")
    parsed: list[dict[str, str]] = []
    seen_periods: set[str] = set()
    for row_index, row in enumerate(rows[1:], start=2):
        if row is None or all(value is None or str(value).strip() == "" for value in row):
            continue
        period_raw = row[period_col] if period_col < len(row) else None
        period = str(period_raw).strip() if period_raw is not None else ""
        if not PERIOD_RE.match(period):
            raise _bad(f"第 {row_index} 行期间应为 YYYY-MM，实际：{period or '空'}。", "PROJECT_IMPORT_ROW_INVALID")
        if period in seen_periods:
            raise _bad(f"第 {row_index} 行期间 {period} 重复。一个期间只保留一行。", "PROJECT_IMPORT_ROW_INVALID")
        seen_periods.add(period)
        row_values: dict[str, str] = {}
        for idx, field in mapped.items():
            raw = row[idx] if idx < len(row) else None
            if raw is None or str(raw).strip() == "":
                continue
            try:
                row_values[field["code"]] = _norm_number(raw, f"第 {row_index} 行「{field['name']}」", field["format"])
            except ServiceError as exc:
                raise _bad(f"第 {row_index} 行「{field['name']}」：{exc.message}", "PROJECT_IMPORT_ROW_INVALID") from exc
        if not row_values:
            continue
        parsed.append({"period": period, "values": row_values})
        if len(parsed) > MAX_IMPORT_ROWS:
            raise _bad(f"单文件最多导入 {MAX_IMPORT_ROWS} 行。", "PROJECT_IMPORT_TOO_LARGE")
    if not parsed:
        raise _bad("没有可导入的数据行；请保留「期间」及至少一个字段值。", "PROJECT_IMPORT_EMPTY")
    digest = hashlib.sha256(content).hexdigest()
    periods = sorted(item["period"] for item in parsed)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    display_name = str(user.get("display_name") or user.get("username") or "")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT code, id FROM dbo.project_input_field WHERE table_id = ?", table_id)
        field_ids = {code: int(fid) for code, fid in cur.fetchall()}
        for row in parsed:
            for code, value in row["values"].items():
                cur.execute("DELETE FROM dbo.project_input_value WHERE field_id=? AND period=?", field_ids[code], row["period"])
                cur.execute("INSERT INTO dbo.project_input_value (field_id, period, value, updated_by, updated_at) VALUES (?, ?, ?, ?, ?)", field_ids[code], row["period"], value, display_name, now)
        cur.execute(
            "INSERT INTO dbo.project_import_batch (workspace_id, table_id, filename, file_hash, period_from, period_to, row_count, status, message, payload_json, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'success', ?, ?, ?, ?)",
            table["workspaceId"], table_id, filename[:260], digest, periods[0], periods[-1], len(parsed), f"导入成功，更新 {sum(len(x['values']) for x in parsed)} 个字段值", json.dumps(parsed, ensure_ascii=False), display_name, now,
        )
        cur.execute("SELECT @@IDENTITY")
        batch_id = int(cur.fetchone()[0])
    return {"batchId": batch_id, "rowCount": len(parsed), "updatedValues": sum(len(x["values"]) for x in parsed), "periodFrom": periods[0], "periodTo": periods[-1], "table": get_input_table(table_id, periods[-1], user)}


def delete_workspace(workspace_id: int) -> dict[str, Any]:
    """管理员永久删除工作区及其内含资产。默认工作区受保护；跨工作区引用阻止删除，其余在单事务级联清理。"""
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id,code,name FROM dbo.project_workspace WHERE id=?", int(workspace_id))
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("工作区不存在或已删除。", "WORKSPACE_NOT_FOUND")
        _, code, name = row
        if code == "default":
            raise ServiceError("“默认”是系统兜底工作区，不能删除；可删除其他自建或业务工作区。", code="WORKSPACE_PROTECTED", status=409)
        cur.execute("SELECT id,code,name FROM dbo.worksheet_template WHERE workspace_id=?", int(workspace_id))
        grids = [(int(r[0]), str(r[1]), str(r[2])) for r in cur.fetchall()]
        cur.execute("SELECT id,code,name,dataset_code FROM dbo.context_template WHERE workspace_id=?", int(workspace_id))
        contexts = [(int(r[0]), str(r[1]), str(r[2]), str(r[3])) for r in cur.fetchall()]
        cur.execute("SELECT id,code,name FROM dbo.dataset WHERE workspace_id=?", int(workspace_id))
        datasets = [(int(r[0]), str(r[1]), str(r[2])) for r in cur.fetchall()]
        cur.execute("SELECT id,code,name FROM dbo.project_input_table WHERE workspace_id=?", int(workspace_id))
        inputs = [(int(r[0]), str(r[1]), str(r[2])) for r in cur.fetchall()]
        cur.execute("SELECT code FROM dbo.public_variable WHERE workspace_id=?", int(workspace_id))
        variables = [str(r[0]) for r in cur.fetchall()]
        dataset_refs: list[str] = []
        for _did, dcode, _dname in datasets:
            cur.execute("SELECT code,name,workspace_id FROM dbo.context_template WHERE dataset_code=?", dcode)
            for ccode, cname, cws in cur.fetchall():
                if int(cws) != int(workspace_id):
                    dataset_refs.append(f"{cname}（{ccode}，工作区 {cws}）")
        if dataset_refs:
            raise ServiceError("该工作区内的数据集仍被其他工作区的上下文表样引用，不能删除：" + "、".join(dataset_refs) + "。请先解除绑定或迁移数据集归属。", code="WORKSPACE_IN_USE", status=409, details={"references": dataset_refs})
        var_refs: list[str] = []
        for vcode in variables:
            pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(vcode) + r"(?![A-Za-z0-9_])")
            cur.execute("SELECT code,name,draft_json FROM dbo.worksheet_template WHERE workspace_id IS NULL OR workspace_id<>?", int(workspace_id))
            for tcode, tname, draft in cur.fetchall():
                if pattern.search(str(draft or "")): var_refs.append(f"{tname}（{tcode}）")
            cur.execute("SELECT code,name,draft_json FROM dbo.context_template WHERE workspace_id IS NULL OR workspace_id<>?", int(workspace_id))
            for tcode, tname, draft in cur.fetchall():
                if pattern.search(str(draft or "")): var_refs.append(f"{tname}（{tcode}）")
        if var_refs:
            raise ServiceError("该工作区的局部变量仍被其他表样引用，不能删除：" + "、".join(sorted(set(var_refs))) + "。请先调整引用。", code="WORKSPACE_IN_USE", status=409, details={"references": sorted(set(var_refs))})
        counts = {"gridTemplates": len(grids), "contextTemplates": len(contexts), "datasets": len(datasets), "inputTables": len(inputs), "variables": len(variables)}
        for _cid, ccode, _cn, _ds in contexts:
            cur.execute("DELETE FROM dbo.context_result WHERE run_id IN (SELECT id FROM dbo.context_run WHERE template_code=?)", ccode)
            cur.execute("DELETE FROM dbo.context_run WHERE template_code=?", ccode)
        if contexts:
            cids = [x[0] for x in contexts]; cim = ",".join("?" for _ in cids)
            cur.execute(f"DELETE FROM dbo.context_template_version WHERE template_id IN ({cim})", *cids)
        cur.execute("DELETE FROM dbo.context_template WHERE workspace_id=?", int(workspace_id))
        cur.execute("DELETE FROM dbo.template_result WHERE run_id IN (SELECT id FROM dbo.template_run WHERE workspace_id=?)", int(workspace_id))
        cur.execute("DELETE FROM dbo.template_run WHERE workspace_id=?", int(workspace_id))
        if grids:
            grid_ids = [x[0] for x in grids]; codes = [x[1] for x in grids]
            marks = ",".join("?" for _ in grid_ids); cm = ",".join("?" for _ in codes)
            cur.execute(f"DELETE FROM dbo.template_result WHERE run_id IN (SELECT id FROM dbo.template_run WHERE template_code IN ({cm}))", *codes)
            cur.execute(f"DELETE FROM dbo.template_run WHERE template_code IN ({cm})", *codes)
            cur.execute(f"DELETE FROM dbo.template_input_value WHERE template_code IN ({cm})", *codes)
            cur.execute(f"DELETE FROM dbo.worksheet_template_version WHERE template_id IN ({marks})", *grid_ids)
            cur.execute("DELETE FROM dbo.worksheet_template WHERE workspace_id=?", int(workspace_id))
        if variables:
            vcodes = variables; vm = ",".join("?" for _ in vcodes)
            cur.execute(f"DELETE FROM dbo.public_variable_version WHERE code IN ({vm})", *vcodes)
            cur.execute("DELETE FROM dbo.public_variable WHERE workspace_id=?", int(workspace_id))
        if datasets:
            dids = [x[0] for x in datasets]; dm = ",".join("?" for _ in dids)
            cur.execute(f"DELETE FROM dbo.dataset_row_change WHERE dataset_id IN ({dm})", *dids)
            cur.execute(f"DELETE FROM dbo.dataset_version WHERE dataset_id IN ({dm})", *dids)
            cur.execute("DELETE FROM dbo.dataset WHERE workspace_id=?", int(workspace_id))
        if inputs:
            cur.execute("DELETE FROM dbo.project_import_batch WHERE workspace_id=? OR table_id IN (SELECT id FROM dbo.project_input_table WHERE workspace_id=?)", int(workspace_id), int(workspace_id))
            cur.execute("DELETE FROM dbo.project_input_value WHERE field_id IN (SELECT id FROM dbo.project_input_field WHERE table_id IN (SELECT id FROM dbo.project_input_table WHERE workspace_id=?))", int(workspace_id))
            cur.execute("DELETE FROM dbo.project_input_field WHERE table_id IN (SELECT id FROM dbo.project_input_table WHERE workspace_id=?)", int(workspace_id))
            cur.execute("DELETE FROM dbo.project_input_table WHERE workspace_id=?", int(workspace_id))
        cur.execute("DELETE FROM dbo.funding_fact WHERE workspace_id=?", int(workspace_id))
        cur.execute("DELETE FROM dbo.funding_snapshot WHERE workspace_id=?", int(workspace_id))
        cur.execute("DELETE FROM dbo.workspace_ledger_report WHERE workspace_id=?", int(workspace_id))
        cur.execute("DELETE FROM dbo.project_workspace_member WHERE workspace_id=?", int(workspace_id))
        cur.execute("DELETE FROM dbo.project_workspace WHERE id=?", int(workspace_id))
        return {"deleted": True, "id": int(workspace_id), "name": str(name), "code": str(code), "deletedAssets": counts}
