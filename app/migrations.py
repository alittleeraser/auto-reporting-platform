"""版本化数据库迁移（只用于平台元数据库）。

`schema_meta.sql` 是历史基线；后续结构变化一律放在 `app/sql/migrations/NNN_*.sql`。
每个迁移只执行一次，并记录文件校验和，已应用迁移被修改时直接拒绝启动。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .services.input_schema import input_cell_keys


MIGRATIONS_DIR = Path(__file__).resolve().parent / "sql" / "migrations"
_MIGRATION_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


def _batches(sql: str) -> list[str]:
    return [
        batch.strip()
        for batch in re.split(r"^\s*GO\s*$", sql, flags=re.MULTILINE | re.IGNORECASE)
        if batch.strip()
    ]


def _migration_files() -> list[tuple[int, Path]]:
    items: list[tuple[int, Path]] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        match = _MIGRATION_NAME.match(path.name)
        if not match:
            raise RuntimeError(f"迁移文件名不合法：{path.name}")
        items.append((int(match.group(1)), path))
    versions = [version for version, _ in items]
    if len(versions) != len(set(versions)):
        raise RuntimeError("存在重复版本的数据库迁移")
    return items


def _ensure_history(conn: Any) -> None:
    cur = conn.cursor()
    cur.execute(
        "IF OBJECT_ID('dbo.schema_migration', 'U') IS NULL "
        "CREATE TABLE dbo.schema_migration ("
        "version INT NOT NULL PRIMARY KEY, name NVARCHAR(200) NOT NULL, "
        "checksum CHAR(64) NOT NULL, applied_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME())"
    )
    conn.commit()


def apply_migrations(conn: Any) -> list[int]:
    """应用所有待执行迁移并返回本次实际应用的版本号列表。"""

    _ensure_history(conn)
    cur = conn.cursor()
    cur.execute("DECLARE @lock_result INT; EXEC @lock_result = sp_getapplock @Resource = N'report_platform_schema_migrations', @LockMode = 'Exclusive', @LockOwner = 'Session', @LockTimeout = 30000; SELECT @lock_result")
    lock = cur.fetchone()
    if lock is None or int(lock[0]) < 0:
        raise RuntimeError("无法获取数据库迁移互斥锁，请确认没有另一个迁移进程在运行。")
    cur.execute("SELECT version, name, checksum FROM dbo.schema_migration")
    applied = {int(row[0]): (str(row[1]), str(row[2]).strip()) for row in cur.fetchall()}
    newly_applied: list[int] = []
    for version, path in _migration_files():
        sql = path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        if version in applied:
            name, recorded = applied[version]
            if recorded != checksum:
                raise RuntimeError(
                    f"数据库迁移 {version:03d}（{name}）在此前应用后内容发生变化；"
                    "请新增一个迁移，不要直接修改已发布的迁移文件。"
                )
            continue
        for batch in _batches(sql):
            cur.execute(batch)
        cur.execute(
            "INSERT INTO dbo.schema_migration (version, name, checksum) VALUES (?, ?, ?)",
            version,
            path.name,
            checksum,
        )
        conn.commit()
        newly_applied.append(version)
    return newly_applied


def backfill_legacy_template_inputs(conn: Any) -> int:
    """把升级前的无结构指纹手填值归到“当前发布版本优先”的结构。

    升级后首次保存即按草稿的新结构写入；本函数只处理 schema_key 为空的历史行，
    可重复执行。若历史模板尚无发布版本，则归到草稿结构。
    """

    cur = conn.cursor()
    cur.execute(
        "SELECT t.code, t.draft_json, v.spec_json FROM dbo.worksheet_template t "
        "LEFT JOIN dbo.worksheet_template_version v "
        "ON v.template_id = t.id AND v.version = t.published_version"
    )
    rows = cur.fetchall()
    updated = 0
    for code, draft_json, published_json in rows:
        raw = published_json if published_json is not None else draft_json
        try:
            spec = json.loads(raw)
        except (TypeError, ValueError):
            continue
        keys = input_cell_keys(spec)
        for cell_key, binding_key in keys.items():
            cur.execute(
                "UPDATE dbo.template_input_value SET schema_key = ? "
                "WHERE template_code = ? AND cell_key = ? AND (schema_key IS NULL OR schema_key = N'')",
                binding_key,
                str(code),
                cell_key,
            )
            updated += max(cur.rowcount, 0)
    conn.commit()
    return updated
