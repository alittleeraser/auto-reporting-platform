"""可版本化 Dataset：类型化事实行、追加/修订导入与不可变变更日志。

Dataset 是上下文表样的输入资产，不是报表。每次实际变更产生一个新版本；
读取默认取当前版本，正式运行固定到某一个版本。行存储采用“主键 + 变更日志”：
upsert 覆盖该键此后可见的值，delete 让该键此后不可见，历史版本仍可重放。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .. import db
from ..config import settings
from .errors import ConflictError, NotFoundError, ServiceError
from .numeric import NUMBER_FORMATS, NUMERIC_FORMATS, canonical_decimal, parse_decimal
from .workspaces import ensure_access


# number0…number8 是建议展示/录入精度；所有数值类型都按实际输入小数位存储，绝不按 N 位四舍五入或截断。
DATASET_FORMATS = {"text", "date"} | set(NUMERIC_FORMATS)
CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,59}$")
FIELD_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
MAX_IMPORT_BYTES = 12 * 1024 * 1024
MAX_IMPORT_ROWS = 20_000


def _bad(message: str, code: str = "DATASET_INVALID", status: int = 422) -> ServiceError:
    return ServiceError(message, code=code, status=status)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _canonical_decimal(value: Decimal) -> str:
    return canonical_decimal(value)


def normalize_fields(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not (1 <= len(raw) <= 120):
        raise _bad("数据集需要 1–120 个字段。", "DATASET_FIELDS_INVALID")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise _bad(f"第 {index} 个字段格式不正确。", "DATASET_FIELDS_INVALID")
        code = str(item.get("code") or "").strip()
        label = str(item.get("label") or "").strip()
        fmt = str(item.get("format") or "text").strip()
        if not FIELD_CODE_RE.match(code) or not label or fmt not in DATASET_FORMATS or code in seen:
            raise _bad(f"第 {index} 个字段编码/名称/类型不正确或重复。", "DATASET_FIELDS_INVALID")
        seen.add(code)
        result.append({"code": code, "label": label[:80], "format": fmt})
    return result


def normalize_row_value(raw: Any, field: dict[str, str]) -> Any:
    """转为可 JSON 保存的规范值；空值保留为 None，数字保留 Decimal 字符串。"""

    fmt = field["format"]
    if raw is None:
        return None
    if isinstance(raw, str) and raw.strip() == "":
        return None
    if fmt == "text":
        return str(raw).strip()
    if fmt == "date":
        if isinstance(raw, datetime):
            return raw.date().isoformat()
        if isinstance(raw, date):
            return raw.isoformat()
        text = str(raw).strip()[:10]
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError as exc:
            raise ValueError(f"{field['label']} 应为 YYYY-MM-DD 日期") from exc
    if isinstance(raw, bool):
        raise ValueError(f"{field['label']} 不能是布尔值")
    text = str(raw).strip().replace(",", "")
    percent = False
    if text.endswith("%"):
        percent = True
        text = text[:-1].strip()
    try:
        number = parse_decimal(text)
    except ValueError as exc:
        raise ValueError(f"{field['label']} 不是有效数字：{raw}（{exc}）") from exc
    if percent and fmt == "percent":
        number = number / Decimal("100")
    if fmt == "integer":
        if number != number.to_integral_value():
            raise ValueError(f"{field['label']} 应为整数")
        return int(number)
    return _canonical_decimal(number)


def _typed_row(raw: dict[str, Any], fields: list[dict[str, str]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field in fields:
        value = raw.get(field["code"])
        if value is None:
            result[field["code"]] = None
        elif field["format"] == "date":
            result[field["code"]] = date.fromisoformat(str(value)[:10])
        elif field["format"] in NUMERIC_FORMATS:
            result[field["code"]] = Decimal(str(value))
        else:
            result[field["code"]] = str(value)
    return result


def _get_dataset_row(cur: Any, code: str) -> dict[str, Any]:
    cur.execute("SELECT * FROM dbo.dataset WHERE code = ?", code)
    row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"数据集不存在：{code}", "DATASET_NOT_FOUND")
    return _rowdict(cur, row)


def _materialize_raw(cur: Any, dataset_id: int, version: int | None) -> tuple[dict[str, dict[str, Any]], int]:
    cur.execute("SELECT current_version FROM dbo.dataset WHERE id = ?", dataset_id)
    current = int(cur.fetchone()[0])
    target = current if version is None else int(version)
    if target < 0 or target > current:
        raise _bad(f"数据集版本 {target} 不存在或晚于当前版本 {current}。", "DATASET_VERSION_INVALID")
    current_rows: dict[str, dict[str, Any]] = {}
    if target:
        cur.execute(
            "SELECT row_key, operation, data_json FROM dbo.dataset_row_change "
            "WHERE dataset_id = ? AND version <= ? ORDER BY version, id",
            dataset_id, target,
        )
        for key, operation, data_json in cur.fetchall():
            if operation == "delete":
                current_rows.pop(str(key), None)
            else:
                current_rows[str(key)] = json.loads(data_json)
    return current_rows, target


def create_dataset(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    code = str(payload.get("code") or "").strip().lower()
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    primary_key = str(payload.get("primaryKey") or payload.get("primary_key") or "").strip()
    fields = normalize_fields(payload.get("fields"))
    if not CODE_RE.match(code) or not name or len(name) > 160 or len(description) > 500:
        raise _bad("数据集编码、名称或说明不正确。", "DATASET_META_INVALID")
    if primary_key not in {item["code"] for item in fields}:
        raise _bad("数据集主键必须是一个已定义字段。", "DATASET_PRIMARY_KEY_INVALID")
    workspace_id = payload.get("workspaceId")
    if workspace_id is not None:
        workspace_id = int(workspace_id)
        ensure_access(user, workspace_id, write=True)
    display = str(user.get("display_name") or user.get("username") or "系统")
    now = _now()
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.dataset WHERE code = ?", code)
        if cur.fetchone():
            raise ConflictError("数据集编码已存在。", "DATASET_CODE_EXISTS")
        cur.execute(
            "INSERT INTO dbo.dataset (workspace_id, code, name, description, primary_key, fields_json, current_version, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
            workspace_id, code, name, description or None, primary_key, json.dumps(fields, ensure_ascii=False), display, now, now,
        )
    return get_dataset(code)


def get_dataset(code: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        row = _get_dataset_row(cur, code)
        if user is not None and row.get("workspace_id") is not None:
            ensure_access(user, int(row["workspace_id"]))
        cur.execute(
            "SELECT TOP (40) version, source_type, filename, note, added_count, updated_count, unchanged_count, deleted_count, row_count, created_by, created_at "
            "FROM dbo.dataset_version WHERE dataset_id = ? ORDER BY version DESC", row["id"],
        )
        versions = []
        for version in cur.fetchall():
            item = _rowdict(cur, version)
            item["createdAt"] = item["created_at"].isoformat() + "Z" if item.get("created_at") else None
            item.pop("created_at", None)
            versions.append(item)
    return {
        "code": row["code"], "name": row["name"], "description": row.get("description") or "", "workspaceId": row.get("workspace_id"),
        "primaryKey": row["primary_key"], "fields": json.loads(row["fields_json"]), "currentVersion": int(row["current_version"]),
        "createdBy": row["created_by"], "createdAt": row["created_at"].isoformat() + "Z" if row.get("created_at") else None,
        "updatedAt": row["updated_at"].isoformat() + "Z" if row.get("updated_at") else None, "versions": versions,
    }


def list_datasets(user: dict[str, Any]) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT code FROM dbo.dataset ORDER BY code")
        codes = [str(row[0]) for row in cur.fetchall()]
    result = []
    for code in codes:
        item = get_dataset(code, user)
        result.append({key: item[key] for key in ("code", "name", "description", "workspaceId", "primaryKey", "currentVersion", "updatedAt")} | {"fieldCount": len(item["fields"])})
    return result


def update_dataset(code: str, payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """编辑数据集名称/说明/归属工作区；尚无事实的 v0 数据集可继续调整主键和字段。"""
    with db.meta_connection() as conn:
        cur = conn.cursor()
        row = _get_dataset_row(cur, code)
        if row.get("workspace_id") is not None:
            ensure_access(user, int(row["workspace_id"]), write=True)
        name = str(payload.get("name") or "").strip()
        desc = str(payload.get("description") or "").strip()
        if not name or len(name) > 160 or len(desc) > 500:
            raise _bad("数据集名称不能为空且不超过160字符，说明不超过500字符。", "DATASET_META_INVALID")
        workspace_id = payload.get("workspaceId", row.get("workspace_id"))
        if workspace_id is not None:
            workspace_id = int(workspace_id)
            ensure_access(user, workspace_id, write=True)
        raw_fields = payload.get("fields")
        fields = normalize_fields(raw_fields) if raw_fields is not None else json.loads(row["fields_json"])
        primary_key = str(payload.get("primaryKey") or row["primary_key"]).strip()
        if primary_key not in {item["code"] for item in fields}:
            raise _bad("数据集主键必须是一个已定义字段。", "DATASET_PRIMARY_KEY_INVALID")
        if int(row["current_version"]) > 0 and (fields != json.loads(row["fields_json"]) or primary_key != row["primary_key"]):
            raise ConflictError("数据集已有事实版本，字段结构和主键已锁定以保护历史快照；仍可修改名称、说明和归属工作区。", "DATASET_STRUCTURE_LOCKED")
        cur.execute("UPDATE dbo.dataset SET name=?, description=?, workspace_id=?, primary_key=?, fields_json=?, updated_at=? WHERE id=?", name, desc or None, workspace_id, primary_key, json.dumps(fields, ensure_ascii=False), _now(), row["id"])
    return get_dataset(code, user)


def delete_dataset(code: str, user: dict[str, Any]) -> dict[str, Any]:
    """永久删除未被上下文表样引用的数据集及其版本/变更日志；已被引用时阻止。"""
    with db.meta_connection() as conn:
        cur = conn.cursor()
        row = _get_dataset_row(cur, code)
        if row.get("workspace_id") is not None:
            ensure_access(user, int(row["workspace_id"]), write=True)
        cur.execute("SELECT code,name,workspace_id FROM dbo.context_template WHERE dataset_code=? ORDER BY code", code)
        refs = cur.fetchall()
        if refs:
            names = "、".join(f"{r[0]}（{r[1]}）" for r in refs[:5])
            raise ConflictError(f"数据集仍被 {len(refs)} 张上下文表样引用：{names}。请先改绑或删除这些表样，再删除数据集。", "DATASET_IN_USE")
        cur.execute("SELECT code,name,draft_json FROM dbo.worksheet_template ORDER BY code")
        fixed_refs: list[str] = []
        for tcode, tname, draft in cur.fetchall():
            try: queries = json.loads(draft or "{}").get("datasetQueries") or []
            except Exception: queries = []
            if any(isinstance(q, dict) and q.get("dataset") == code for q in queries): fixed_refs.append(f"{tname}（{tcode}）")
            if fixed_refs and fixed_refs[-1].endswith(f"（{tcode}）"): continue
            cur.execute("SELECT v.spec_json FROM dbo.worksheet_template_version v INNER JOIN dbo.worksheet_template t ON t.id=v.template_id WHERE t.code=?", tcode)
            for (version_spec,) in cur.fetchall():
                try: old_queries = json.loads(version_spec or "{}").get("datasetQueries") or []
                except Exception: old_queries = []
                if any(isinstance(q, dict) and q.get("dataset") == code for q in old_queries):
                    fixed_refs.append(f"{tname}（{tcode}）"); break
        if fixed_refs:
            raise ConflictError("数据集仍被固定表样的具名汇总查询引用：" + "、".join(dict.fromkeys(fixed_refs)) + "。请先在表样取数向导/草稿中解除查询，再删除数据集。", "DATASET_IN_USE")
        cur.execute("SELECT COUNT(*) FROM dbo.dataset_version WHERE dataset_id=?", row["id"])
        versions = int(cur.fetchone()[0])
        cur.execute("DELETE FROM dbo.dataset_row_change WHERE dataset_id=?", row["id"])
        cur.execute("DELETE FROM dbo.dataset_version WHERE dataset_id=?", row["id"])
        cur.execute("DELETE FROM dbo.dataset WHERE id=?", row["id"])
    return {"deleted": True, "code": code, "name": row["name"], "deletedVersions": versions}


def materialize_rows(code: str, version: int | None = None, *, user: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], int]:
    """返回类型化、按主键首次出现顺序排列的行；Windows 等计算用显式 orderBy。"""

    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        dataset = _get_dataset_row(cur, code)
        if user is not None and dataset.get("workspace_id") is not None:
            ensure_access(user, int(dataset["workspace_id"]))
        raw_rows, target = _materialize_raw(cur, int(dataset["id"]), version)
        fields = json.loads(dataset["fields_json"])
        typed = [_typed_row(raw, fields) for raw in raw_rows.values()]
        return typed, target


def stored_rows(code: str, version: int | None = None, user: dict[str, Any] | None = None, *, limit: int | None = None, offset: int = 0) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        dataset = _get_dataset_row(cur, code)
        if user is not None and dataset.get("workspace_id") is not None:
            ensure_access(user, int(dataset["workspace_id"]))
        raw_rows, target = _materialize_raw(cur, int(dataset["id"]), version)
        fields = json.loads(dataset["fields_json"])
    all_rows = list(raw_rows.values())
    start = max(0, int(offset))
    rows = all_rows[start:start + int(limit)] if limit is not None else all_rows[start:]
    return {"code": code, "version": target, "primaryKey": dataset["primary_key"], "fields": fields, "rows": rows, "total": len(all_rows), "limit": int(limit) if limit is not None else len(rows), "offset": start}


def _changes_from_records(
    existing: dict[str, dict[str, Any]], records: list[dict[str, Any]], fields: list[dict[str, str]], primary_key: str, mode: str,
) -> tuple[list[tuple[str, str, dict[str, Any] | None]], dict[str, int]]:
    if not isinstance(records, list) or not records:
        raise _bad("需要至少一条数据行。", "DATASET_ROWS_EMPTY")
    if len(records) > MAX_IMPORT_ROWS:
        raise _bad(f"单次最多导入 {MAX_IMPORT_ROWS} 行。", "DATASET_IMPORT_TOO_LARGE")
    by_code = {item["code"]: item for item in fields}
    changes: list[tuple[str, str, dict[str, Any] | None]] = []
    seen: set[str] = set()
    counts = {"added": 0, "updated": 0, "unchanged": 0}
    for index, raw in enumerate(records, start=1):
        if not isinstance(raw, dict):
            raise _bad(f"第 {index} 行格式不正确。", "DATASET_ROW_INVALID")
        old = existing.get(str(raw.get(primary_key) or "").strip())
        normalized: dict[str, Any] = {}
        for field in fields:
            code = field["code"]
            if code in raw:
                try:
                    value = normalize_row_value(raw[code], field)
                except ValueError as exc:
                    raise _bad(f"第 {index} 行：{exc}", "DATASET_ROW_INVALID") from exc
            elif old is not None:
                value = old.get(code)
            else:
                value = None
            normalized[code] = value
        key = str(normalized.get(primary_key) or "").strip()
        if not key:
            raise _bad(f"第 {index} 行缺少主键 {primary_key}。", "DATASET_ROW_INVALID")
        if key in seen:
            raise ConflictError(f"本次提交中主键重复：{key}", "DATASET_DUPLICATE_KEY")
        seen.add(key)
        old = existing.get(key)
        if old is None:
            changes.append((key, "upsert", normalized))
            counts["added"] += 1
        elif old == normalized:
            counts["unchanged"] += 1
        elif mode == "append":
            raise ConflictError(f"主键 {key} 已存在且内容不同；追加导入不能覆盖，请显式使用修订/upsert。", "DATASET_KEY_CONFLICT")
        else:
            changes.append((key, "upsert", normalized))
            counts["updated"] += 1
    return changes, counts


def import_rows(
    code: str,
    records: list[dict[str, Any]],
    *,
    mode: str = "append",
    source_type: str = "manual",
    filename: str | None = None,
    file_hash: str | None = None,
    note: str = "",
    user_display: str = "系统",
    user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if mode not in {"append", "upsert"}:
        raise _bad("导入模式只能是 append（只追加）或 upsert（允许修订）。", "DATASET_IMPORT_MODE_INVALID")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.dataset WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"数据集不存在：{code}", "DATASET_NOT_FOUND")
        dataset = _rowdict(cur, row)
        if user is not None and dataset.get("workspace_id") is not None:
            ensure_access(user, int(dataset["workspace_id"]), write=True)
        fields = json.loads(dataset["fields_json"])
        existing, current_version = _materialize_raw(cur, int(dataset["id"]), None)
        changes, counts = _changes_from_records(existing, records, fields, dataset["primary_key"], mode)
        if not changes:
            return {"dataset": code, "version": current_version, "createdVersion": False, "added": 0, "updated": 0, "unchanged": counts["unchanged"], "deleted": 0, "rowCount": len(existing)}
        new_version = current_version + 1
        now = _now()
        row_count = len(existing) + counts["added"]
        cur.execute(
            "INSERT INTO dbo.dataset_version (dataset_id, version, source_type, filename, file_hash, note, added_count, updated_count, unchanged_count, deleted_count, row_count, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
            dataset["id"], new_version, source_type[:20], filename[:260] if filename else None, file_hash, note[:500] or None,
            counts["added"], counts["updated"], counts["unchanged"], row_count, user_display[:80], now,
        )
        for key, operation, normalized in changes:
            cur.execute(
                "INSERT INTO dbo.dataset_row_change (dataset_id, version, row_key, operation, data_json) VALUES (?, ?, ?, ?, ?)",
                dataset["id"], new_version, key[:160], operation, json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if normalized is not None else None,
            )
        cur.execute("UPDATE dbo.dataset SET current_version = ?, updated_at = ? WHERE id = ?", new_version, now, dataset["id"])
    return {"dataset": code, "version": new_version, "createdVersion": True, **counts, "deleted": 0, "rowCount": row_count}


def delete_rows(code: str, keys: list[str], *, note: str = "", user_display: str = "系统", user: dict[str, Any] | None = None) -> dict[str, Any]:
    keys = [str(key).strip() for key in keys if str(key).strip()]
    if not keys:
        raise _bad("需要至少一个主键。", "DATASET_ROWS_EMPTY")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.dataset WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"数据集不存在：{code}", "DATASET_NOT_FOUND")
        dataset = _rowdict(cur, row)
        if user is not None and dataset.get("workspace_id") is not None:
            ensure_access(user, int(dataset["workspace_id"]), write=True)
        existing, current_version = _materialize_raw(cur, int(dataset["id"]), None)
        actual = [key for key in keys if key in existing]
        if not actual:
            return {"dataset": code, "version": current_version, "createdVersion": False, "deleted": 0, "rowCount": len(existing)}
        new_version = current_version + 1
        now = _now()
        row_count = len(existing) - len(actual)
        cur.execute(
            "INSERT INTO dbo.dataset_version (dataset_id, version, source_type, filename, file_hash, note, added_count, updated_count, unchanged_count, deleted_count, row_count, created_by, created_at) "
            "VALUES (?, ?, 'manual', NULL, NULL, ?, 0, 0, 0, ?, ?, ?, ?)",
            dataset["id"], new_version, note[:500] or "按主键作废", len(actual), row_count, user_display[:80], now,
        )
        for key in actual:
            cur.execute(
                "INSERT INTO dbo.dataset_row_change (dataset_id, version, row_key, operation, data_json) VALUES (?, ?, ?, 'delete', NULL)",
                dataset["id"], new_version, key[:160],
            )
        cur.execute("UPDATE dbo.dataset SET current_version = ?, updated_at = ? WHERE id = ?", new_version, now, dataset["id"])
    return {"dataset": code, "version": new_version, "createdVersion": True, "deleted": len(actual), "rowCount": row_count}


def _parse_table(filename: str, content: bytes, fields: list[dict[str, str]]) -> list[dict[str, Any]]:
    lower = filename.lower()
    rows: list[list[Any]]
    if lower.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
            ws = wb.worksheets[0]
            rows = [list(row) for row in ws.iter_rows(values_only=True)]
            wb.close()
        except Exception as exc:
            raise _bad("无法解析 Excel 文件，请确认是有效的 .xlsx。", "DATASET_IMPORT_FILE_INVALID") from exc
    elif lower.endswith(".csv"):
        try:
            rows = [row for row in csv.reader(io.StringIO(content.decode("utf-8-sig")))]
        except Exception as exc:
            raise _bad("CSV 应为 UTF-8 编码。", "DATASET_IMPORT_FILE_INVALID") from exc
    else:
        raise _bad("仅支持 .xlsx 或 UTF-8 .csv。", "DATASET_IMPORT_FILE_INVALID")
    if not rows:
        raise _bad("导入文件为空。", "DATASET_IMPORT_EMPTY")
    aliases: dict[str, str] = {}
    for field in fields:
        aliases[field["code"]] = field["code"]
        aliases[field["label"]] = field["code"]
    headers = [str(value).strip() if value is not None else "" for value in rows[0]]
    mapping: dict[int, str] = {}
    unknown: list[str] = []
    for idx, header in enumerate(headers):
        if not header:
            continue
        code = aliases.get(header)
        if code is None:
            unknown.append(header)
        elif code in mapping.values():
            raise _bad(f"导入表头重复映射到字段：{code}", "DATASET_IMPORT_HEADER_INVALID")
        else:
            mapping[idx] = code
    if unknown:
        raise _bad("存在无法识别的列：" + "、".join(unknown) + "。请使用字段编码或已登记显示名称。", "DATASET_IMPORT_HEADER_INVALID")
    if not mapping:
        raise _bad("表头没有匹配到任何字段。", "DATASET_IMPORT_HEADER_INVALID")
    parsed: list[dict[str, Any]] = []
    for row_values in rows[1:]:
        if not row_values or all(value is None or str(value).strip() == "" for value in row_values):
            continue
        parsed.append({code: (row_values[idx] if idx < len(row_values) else None) for idx, code in mapping.items()})
        if len(parsed) > MAX_IMPORT_ROWS:
            raise _bad(f"单次最多导入 {MAX_IMPORT_ROWS} 行。", "DATASET_IMPORT_TOO_LARGE")
    if not parsed:
        raise _bad("没有可导入的数据行。", "DATASET_IMPORT_EMPTY")
    return parsed


def import_workbook(code: str, filename: str, content: bytes, *, mode: str, note: str, user: dict[str, Any]) -> dict[str, Any]:
    if not content or len(content) > MAX_IMPORT_BYTES:
        raise _bad("导入文件为空或超过 12 MB。", "DATASET_IMPORT_TOO_LARGE", 413)
    dataset = get_dataset(code, user)
    records = _parse_table(filename, content, dataset["fields"])
    digest = hashlib.sha256(content).hexdigest()
    display = str(user.get("display_name") or user.get("username") or "系统")
    result = import_rows(code, records, mode=mode, source_type="excel", filename=filename, file_hash=digest, note=note, user_display=display, user=user)
    if result.get("createdVersion"):
        target_dir = settings.upload_dir / "datasets" / code
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]+", "_", Path(filename).name)[-120:]
        (target_dir / f"v{result['version']}_{digest[:12]}_{safe_name}").write_bytes(content)
    result["fileHash"] = digest
    return result


def export_workbook(code: str, *, version: int | None = None, blank: bool = False, user: dict[str, Any] | None = None) -> tuple[bytes, str]:
    """导出可直接回填再导入的 xlsx。

    blank=True 仅字段表头（新建/追加干净底稿）；否则导出指定版本或当前最新版本的全部可见事实行。
    数值使用十进制文本写入，不转 float、不套固定小数位，从而完整保留 number4 等精度。
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    dataset = get_dataset(code, user)
    fields = dataset["fields"]
    rows: list[dict[str, Any]] = []
    target: int | None = None
    if not blank:
        data = stored_rows(code, version, user)
        rows, target = data["rows"], int(data["version"])
        if target < 1:
            raise _bad("当前数据集尚无可导出的版本；请先下载空白模板录入数据。", "DATASET_EXPORT_EMPTY", 409)
    wb = Workbook()
    ws = wb.active
    ws.title = "数据导入"
    ws.append([f["code"] for f in fields])
    header_fill = PatternFill("solid", fgColor="DCEBFA")
    header_font = Font(name="Microsoft YaHei", bold=True, color="1F4F78", size=11)
    for col, _field in enumerate(fields, start=1):
        cell = ws.cell(row=1, column=col)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col)].width = min(max(len(fields[col - 1]["code"]) + 4, 16), 34)
    ws.row_dimensions[1].height = 26
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(fields))}1"
    for row in rows:
        values: list[Any] = []
        for field in fields:
            value = row.get(field["code"])
            # 所有值按文本写出：防止长编号丢前导零、科学计数法、浮点误差；"=..." 也按普通文本而不成为公式。
            values.append("" if value is None else str(value))
        ws.append(values)
        for col in range(1, len(fields) + 1):
            cell = ws.cell(row=ws.max_row, column=col)
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="center")
            if fields[col - 1]["format"] == "text":
                cell.number_format = "@"
    help_ws = wb.create_sheet("字段说明")
    help_ws.append(["字段编码", "字段名称", "类型标识", "录入说明"])
    explanations: dict[str, str] = {
        "text": "文本：按原样保存，可含前导零；不要将编号改成 Excel 科学计数法。",
        "date": "日期：YYYY-MM-DD。",
        "integer": "整数：不接受小数。",
        "percent": "比例：填小数，如 65% 填 0.65；也可带 % 提交。",
    }
    for field in fields:
        fmt = field["format"]
        if fmt in NUMBER_FORMATS:
            places = int(fmt[6:])
            explanation = f"数值：建议 {places} 位小数；可录入更多位，实际值完整保留，不截断、不强制四舍五入。"
        else:
            explanation = explanations.get(fmt, fmt)
        help_ws.append([field["code"], field["label"], fmt, explanation])
    for col, width in enumerate((24, 28, 14, 88), start=1):
        help_ws.column_dimensions[get_column_letter(col)].width = width
    for cell in help_ws[1]:
        cell.fill = header_fill
        cell.font = header_font
    help_ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    tag = "空白导入模板" if blank else f"v{target}"
    safe = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "_", dataset["name"])[:60] or code
    return out.getvalue(), f"{safe}_{tag}_回填导入.xlsx"


def seed_dataset_from_rows(
    *, code: str, name: str, description: str, workspace_id: int | None, primary_key: str, fields: list[dict[str, str]], rows: list[dict[str, Any]], created_by: str = "系统初始化",
) -> bool:
    try:
        get_dataset(code)
        return False
    except ServiceError as exc:
        if getattr(exc, "code", None) != "DATASET_NOT_FOUND":
            raise
    create_dataset({"code": code, "name": name, "description": description, "workspaceId": workspace_id, "primaryKey": primary_key, "fields": fields}, {"username": "seed", "display_name": created_by, "role": "admin"})
    import_rows(code, rows, mode="upsert", source_type="seed", note="演示基线快照", user_display=created_by)
    return True
