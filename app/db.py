from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Iterator

import pyodbc

from .config import settings


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def connection_string(
    database: str,
    *,
    server: str | None = None,
    driver: str | None = None,
    auth_mode: str = "trusted",
    username: str = "",
    password: str = "",
) -> str:
    """按凭证导入项目相同的本机集成认证方式构造连接串。

    数据库名和服务器来自服务端配置或已加密保存的数据源登记，不接受浏览器提供连接串。
    """

    selected_driver = (driver or settings.sql_driver).strip()
    if not selected_driver.startswith("{"):
        selected_driver = "{" + selected_driver + "}"
    parts = [
        f"DRIVER={selected_driver}",
        f"SERVER={(server or settings.sql_server).strip()}",
        f"DATABASE={database.strip()}",
        "TrustServerCertificate=yes",
    ]
    if auth_mode == "sql":
        parts.extend([f"UID={username}", f"PWD={password}"])
    else:
        parts.append("Trusted_Connection=yes")
    return ";".join(parts) + ";"


def connect(
    database: str | None = None,
    *,
    autocommit: bool = False,
    server: str | None = None,
    driver: str | None = None,
    auth_mode: str = "trusted",
    username: str = "",
    password: str = "",
    timeout: int | None = None,
) -> pyodbc.Connection:
    return pyodbc.connect(
        connection_string(
            database or settings.meta_db,
            server=server,
            driver=driver,
            auth_mode=auth_mode,
            username=username,
            password=password,
        ),
        autocommit=autocommit,
        timeout=timeout or settings.sql_timeout_seconds,
    )


@contextmanager
def meta_connection(*, autocommit: bool = False) -> Iterator[pyodbc.Connection]:
    conn = connect(settings.meta_db, autocommit=autocommit)
    try:
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()


def checked_identifier(name: str) -> str:
    if not _IDENTIFIER.match(name):
        raise ValueError(f"不安全的 SQL 标识符：{name!r}")
    return name


def ensure_database(name: str) -> None:
    checked_identifier(name)
    master = connect("master", autocommit=True)
    try:
        cur = master.cursor()
        cur.execute("SELECT DB_ID(?)", name)
        row = cur.fetchone()
        if row is None or row[0] is None:
            cur.execute(f"CREATE DATABASE [{name}]")
    finally:
        master.close()


def drop_database(name: str) -> None:
    checked_identifier(name)
    master = connect("master", autocommit=True)
    try:
        cur = master.cursor()
        cur.execute(
            "SELECT 1 FROM sys.databases WHERE name = ? AND state_desc <> 'ONLINE'", name
        )
        cur.execute(
            f"IF DB_ID(?) IS NOT NULL BEGIN "
            f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
            f"DROP DATABASE [{name}]; END",
            name,
        )
    finally:
        master.close()


def execute_batches(conn: pyodbc.Connection, sql: str) -> None:
    """执行用单独一行 GO 分隔的 DDL 脚本。"""

    batches = re.split(r"^\s*GO\s*$", sql, flags=re.MULTILINE | re.IGNORECASE)
    cur = conn.cursor()
    for batch in batches:
        statement = batch.strip()
        if statement:
            cur.execute(statement)
    if not conn.autocommit:
        conn.commit()


def utc_now_sql() -> str:
    return "SYSUTCDATETIME()"

