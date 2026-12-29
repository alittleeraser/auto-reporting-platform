from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import pyodbc

from .. import db
from ..config import settings
from ..security import decrypt_secret, encrypt_secret
from .errors import ConflictError, NotFoundError, ServiceError


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def _row_dict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def list_sources() -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, code, name, kind, server, database_name, driver, auth_mode, username, "
            "description, last_test_at, last_test_status, last_test_message, created_by, created_at "
            "FROM dbo.data_source ORDER BY id"
        )
        return [_public_source(_row_dict(cur, row)) for row in cur.fetchall()]


def _public_source(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "kind": row["kind"],
        "server": row["server"],
        "databaseName": row["database_name"],
        "driver": row["driver"],
        "authMode": row["auth_mode"],
        "username": row.get("username") or "",
        "description": row.get("description") or "",
        "lastTestAt": _iso(row.get("last_test_at")),
        "lastTestStatus": row.get("last_test_status"),
        "lastTestMessage": row.get("last_test_message") or "",
        "createdBy": row.get("created_by") or "",
        "createdAt": _iso(row.get("created_at")),
    }


def create_source(payload: dict[str, Any], created_by: str) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    server = str(payload.get("server") or "").strip()
    database_name = str(payload.get("databaseName") or "").strip()
    auth_mode = str(payload.get("authMode") or "trusted").strip()
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    description = str(payload.get("description") or "").strip()
    if not name or not server or not database_name:
        raise ServiceError("请填写数据源名称、服务器和数据库名。", code="SOURCE_FIELDS_REQUIRED")
    if len(name) > 120 or len(server) > 200 or len(database_name) > 120:
        raise ServiceError("数据源名称、服务器或数据库名过长。", code="SOURCE_FIELD_TOO_LONG")
    if not re.match(r"^[A-Za-z0-9_.\-\\]+$", server):
        raise ServiceError("服务器地址包含不支持的字符。", code="SOURCE_SERVER_INVALID")
    if auth_mode not in ("trusted", "sql"):
        raise ServiceError("认证方式只支持 Windows 集成认证或 SQL Server 账号密码。", code="SOURCE_AUTH_INVALID")
    if auth_mode == "sql" and (not username or not password):
        raise ServiceError("SQL Server 认证需要填写账号和密码。", code="SOURCE_CREDENTIALS_REQUIRED")
    if len(description) > 500:
        raise ServiceError("说明不能超过 500 个字符。", code="SOURCE_DESCRIPTION_TOO_LONG")
    requested_code = str(payload.get("code") or "").strip()
    if requested_code:
        if not re.match(r"^[a-z][a-z0-9_]{2,39}$", requested_code):
            raise ServiceError("数据源编码需以小写字母开头，只含小写字母、数字和下划线。", code="SOURCE_CODE_INVALID")
        code = requested_code
    else:
        code = f"src_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{int(datetime.now().timestamp() * 1000) % 1000:03d}"
    cipher = encrypt_secret(password) if auth_mode == "sql" else None
    try:
        with db.meta_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO dbo.data_source (code, name, kind, server, database_name, driver, auth_mode, username, password_cipher, description, created_by) "
                "VALUES (?, ?, 'sqlserver', ?, ?, ?, ?, ?, ?, ?, ?)",
                code,
                name,
                server,
                database_name,
                settings.sql_driver,
                auth_mode,
                username or None,
                cipher,
                description or None,
                created_by,
            )
    except pyodbc.IntegrityError as exc:
        raise ConflictError("数据源登记失败：编码已存在。", "SOURCE_DUPLICATE") from exc
    return get_source_by_code(code)


def get_source_by_code(code: str, *, include_secret: bool = False) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.data_source WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("数据源不存在。", "SOURCE_NOT_FOUND")
        data = _row_dict(cur, row)
    if include_secret:
        return data
    return _public_source(data)


def test_source(source_id: int) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.data_source WHERE id = ?", source_id)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("数据源不存在。", "SOURCE_NOT_FOUND")
        source = _row_dict(cur, row)
    tested_at = datetime.now(timezone.utc).replace(tzinfo=None)
    status, message = "success", ""
    connection = None
    cursor = None
    try:
        password = decrypt_secret(source.get("password_cipher")) if source["auth_mode"] == "sql" else ""
        connection = db.connect(
            source["database_name"],
            server=source["server"],
            driver=source["driver"],
            auth_mode=source["auth_mode"],
            username=source.get("username") or "",
            password=password,
            timeout=5,
            autocommit=True,
        )
        cursor = connection.cursor()
        cursor.execute("SELECT DB_NAME(), @@SERVERNAME, @@VERSION")
        info = cursor.fetchone()
        message = f"连接成功 · {info[0]} @ {info[1]}"
    except Exception as exc:
        status = "failed"
        message = f"连接失败 · {str(exc).splitlines()[0][:300]}"
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE dbo.data_source SET last_test_at = ?, last_test_status = ?, last_test_message = ? WHERE id = ?",
            tested_at,
            status,
            message[:500],
            source_id,
        )
    updated = get_source_by_code(source["code"])
    return {"source": updated, "ok": status == "success", "message": message}
