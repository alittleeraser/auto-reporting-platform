"""版本化数值口径：公共变量（workspace_id=NULL，全局）与项目变量（workspace_id=项目）。"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .. import db
from .errors import ConflictError, NotFoundError, ServiceError
from .formula import FormulaError, expression_references, validate_expression
from .template_metrics import NUMERIC_METRICS, USER_FORMATS


PUBLIC_CODE_RE = re.compile(r"^pub_[a-z][a-z0-9_]{2,60}$")


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _public_dict(row: dict[str, Any]) -> dict[str, Any]:
    workspace_id = row.get("workspace_id")
    return {
        "code": row["code"],
        "name": row["name"],
        "description": row.get("description") or "",
        "expression": row["expression"],
        "format": row["format"],
        "valueType": row.get("value_type") or "number",
        "version": row["version"],
        "createdBy": row["created_by"],
        "createdAt": _iso(row["created_at"]),
        "workspaceId": workspace_id,
        "scope": "project" if workspace_id is not None else "global",
        "scopeLabel": "项目变量" if workspace_id is not None else "公共变量",
    }


_SELECT_COLUMNS = (
    "h.code, h.current_version, v.version, v.name, v.description, v.expression, v.format, "
    "v.value_type, v.created_by, v.created_at, h.workspace_id "
)


def _current_rows(conn: Any, workspace_id: int | None = None) -> list[dict[str, Any]]:
    cur = conn.cursor()
    if workspace_id is None:
        cur.execute(
            f"SELECT {_SELECT_COLUMNS} FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v "
            "ON v.code = h.code AND v.version = h.current_version WHERE h.workspace_id IS NULL ORDER BY h.created_at, h.code"
        )
    else:
        cur.execute(
            f"SELECT {_SELECT_COLUMNS} FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v "
            "ON v.code = h.code AND v.version = h.current_version WHERE h.workspace_id IS NULL OR h.workspace_id = ? "
            "ORDER BY h.workspace_id, h.created_at, h.code",
            int(workspace_id),
        )
    return [_rowdict(cur, row) for row in cur.fetchall()]


def get_public_defs(
    versions: dict[str, int] | None = None,
    conn: Any | None = None,
    workspace_id: int | None = None,
) -> dict[str, dict[str, Any]]:
    own = conn is None
    connection = conn or db.connect(db.settings.meta_db, autocommit=True)
    try:
        cur = connection.cursor()
        if versions is None:
            if workspace_id is None:
                cur.execute(
                    f"SELECT {_SELECT_COLUMNS} FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v "
                    "ON v.code = h.code AND v.version = h.current_version WHERE h.workspace_id IS NULL ORDER BY h.code"
                )
            else:
                cur.execute(
                    f"SELECT {_SELECT_COLUMNS} FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v "
                    "ON v.code = h.code AND v.version = h.current_version WHERE h.workspace_id IS NULL OR h.workspace_id = ? "
                    "ORDER BY h.workspace_id, h.code",
                    int(workspace_id),
                )
            rows = [_rowdict(cur, row) for row in cur.fetchall()]
        else:
            rows = []
            for code, version in versions.items():
                cur.execute(
                    f"SELECT {_SELECT_COLUMNS} FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v "
                    "ON v.code = h.code AND v.version = ? WHERE h.code = ? AND v.version = ?",
                    int(version),
                    code,
                    int(version),
                )
                row = cur.fetchone()
                if row is None:
                    raise ServiceError(
                        f"公共变量 {code} 的已固定版本 v{version} 不存在。",
                        code="PUBLIC_VARIABLE_VERSION_MISSING",
                        status=409,
                    )
                rows.append(_rowdict(cur, row))
    finally:
        if own:
            connection.close()
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = _public_dict(row)
        item["version"] = row["version"]
        result[row["code"]] = item
    return result


def list_public_variables(workspace_id: int | None = None) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        return [_public_dict(row) for row in _current_rows(conn, workspace_id)]


def list_project_variables(workspace_id: int) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        return [_public_dict(row) for row in _current_rows(conn, workspace_id) if row.get("workspace_id") == workspace_id]


def get_public_variable(code: str) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            f"SELECT {_SELECT_COLUMNS} FROM dbo.public_variable h INNER JOIN dbo.public_variable_version v "
            "ON v.code = h.code AND v.version = h.current_version WHERE h.code = ?",
            code,
        )
        row = cur.fetchone()
    if row is None:
        raise NotFoundError("公共变量不存在。", "PUBLIC_VARIABLE_NOT_FOUND")
    return _public_dict(_rowdict(cur, row))


def list_variable_versions(code: str) -> dict[str, Any]:
    """变量当前定义与完整不可变版本历史。"""
    current = get_public_variable(code)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT version,name,description,expression,format,value_type,created_by,created_at FROM dbo.public_variable_version WHERE code=? ORDER BY version DESC", code)
        versions = [{"version": int(r[0]), "name": r[1], "description": r[2] or "", "expression": r[3], "format": r[4], "valueType": r[5] or "number", "createdBy": r[6], "createdAt": _iso(r[7])} for r in cur.fetchall()]
    return {"variable": current, "versions": versions}


def _validate_fields(payload: dict[str, Any], *, code: str | None = None, creating: bool = False) -> dict[str, Any]:
    resolved_code = (code or str(payload.get("code") or "")).strip()
    if not PUBLIC_CODE_RE.match(resolved_code):
        raise ServiceError(
            "公共/项目变量编码需以 pub_ 开头，只包含小写字母、数字和下划线，长度 5–64。",
            code="PUBLIC_VARIABLE_CODE_INVALID",
            status=422,
        )
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    expression = str(payload.get("expression") or "").strip()
    fmt = str(payload.get("format") or "number2").strip()
    if not name or len(name) > 80:
        raise ServiceError("变量名称不能为空且不能超过 80 个字符。", code="PUBLIC_VARIABLE_NAME_INVALID", status=422)
    if len(description) > 500:
        raise ServiceError("变量说明不能超过 500 个字符。", code="PUBLIC_VARIABLE_DESCRIPTION_TOO_LONG", status=422)
    if fmt not in USER_FORMATS:
        raise ServiceError("不支持该变量展示格式。", code="VARIABLE_FORMAT_INVALID", status=422)
    if not expression:
        raise ServiceError("请填写变量的表达式。", code="VARIABLE_EXPRESSION_REQUIRED", status=422)
    workspace_id = payload.get("workspaceId")
    if workspace_id in ("", 0):
        workspace_id = None
    if workspace_id is not None:
        try:
            workspace_id = int(workspace_id)
        except (TypeError, ValueError) as exc:
            raise ServiceError("项目工作区不正确。", code="VARIABLE_WORKSPACE_INVALID", status=422) from exc
    return {
        "code": resolved_code, "name": name, "description": description, "expression": expression,
        "format": fmt, "value_type": "number", "workspace_id": workspace_id,
    }


def _validate_graph(tentative_code: str, tentative_expression: str, other_defs: dict[str, dict[str, Any]]) -> None:
    if re.search(r"\bDATASET\s*\(", tentative_expression, flags=re.IGNORECASE):
        raise ServiceError("全局/项目变量不能依赖某张固定表样的具名数据集查询；请把 DATASET(...) 放在该表样的表内取数变量中。", code="DATASET_QUERY_SCOPE_INVALID", status=422)
    all_defs: dict[str, str] = {key: value["expression"] for key, value in other_defs.items()}
    all_defs[tentative_code] = tentative_expression
    allowed = set(NUMERIC_METRICS) | (set(all_defs) - {tentative_code})
    try:
        validate_expression(tentative_expression, allowed)
    except FormulaError as exc:
        raise ServiceError(exc.message, code=exc.code, status=422) from exc
    graph = {code: expression_references(expr) & set(all_defs) for code, expr in all_defs.items()}
    visiting: list[str] = []
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visited:
            return
        if node in visiting:
            start = visiting.index(node)
            cycle = " → ".join(visiting[start:] + [node])
            raise ServiceError(f"变量存在循环依赖：{cycle}", code="FORMULA_CYCLE", status=422)
        visiting.append(node)
        for dependency in sorted(graph.get(node, set())):
            if dependency in graph:
                visit(dependency)
        visiting.pop()
        visited.add(node)

    for node in sorted(graph):
        visit(node)


def create_public_variable(payload: dict[str, Any], created_by: str) -> dict[str, Any]:
    fields = _validate_fields(payload, creating=True)
    code = fields["code"]
    workspace_id = fields.get("workspace_id")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.public_variable WHERE code = ?", code)
        if cur.fetchone():
            raise ConflictError("变量编码已存在，请更换编码。", "PUBLIC_VARIABLE_CODE_EXISTS")
        if workspace_id is not None:
            cur.execute("SELECT 1 FROM dbo.project_workspace WHERE id = ?", workspace_id)
            if not cur.fetchone():
                raise NotFoundError("项目工作区不存在。", "WORKSPACE_NOT_FOUND")
        current = get_public_defs(conn=conn, workspace_id=workspace_id)
        _validate_graph(code, fields["expression"], current)
        cur.execute(
            "INSERT INTO dbo.public_variable (code, current_version, created_by, created_at, workspace_id) VALUES (?, 1, ?, ?, ?)",
            code, created_by, now, workspace_id,
        )
        cur.execute(
            "INSERT INTO dbo.public_variable_version (code, version, name, description, expression, format, value_type, created_by, created_at) "
            "VALUES (?, 1, ?, ?, ?, ?, 'number', ?, ?)",
            code, fields["name"], fields["description"] or None, fields["expression"], fields["format"], created_by, now,
        )
    return get_public_variable(code)


def update_public_variable(code: str, payload: dict[str, Any], created_by: str) -> dict[str, Any]:
    fields = _validate_fields(payload, code=code, creating=False)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT current_version, workspace_id FROM dbo.public_variable WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("变量不存在。", "PUBLIC_VARIABLE_NOT_FOUND")
        new_version = int(row[0]) + 1
        workspace_id = row[1]
        current = get_public_defs(conn=conn, workspace_id=workspace_id)
        others = {key: value for key, value in current.items() if key != code}
        _validate_graph(code, fields["expression"], others)
        cur.execute(
            "INSERT INTO dbo.public_variable_version (code, version, name, description, expression, format, value_type, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'number', ?, ?)",
            code, new_version, fields["name"], fields["description"] or None, fields["expression"], fields["format"], created_by, now,
        )
        cur.execute("UPDATE dbo.public_variable SET current_version = ? WHERE code = ?", new_version, code)
    return get_public_variable(code)
