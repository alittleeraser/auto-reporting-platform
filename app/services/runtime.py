from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Any

import pyodbc

from .. import db
from ..config import settings
from ..engine.errors import EngineError
from ..engine.frames import Frame
from ..security import decrypt_secret


logger = logging.getLogger("hengbao.runtime")


_SQL_HEAD = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)
_SQL_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|EXEC|EXECUTE|GRANT|REVOKE|DENY|BACKUP|RESTORE|INTO)\b",
    re.IGNORECASE,
)


def validate_readonly_sql(sql: str) -> None:
    text = (sql or "").strip()
    if not _SQL_HEAD.match(text):
        raise EngineError("SQL 来源只允许只读 SELECT / WITH 查询。", "SQL_NOT_READONLY")
    body = text.rstrip(";")
    if ";" in body:
        raise EngineError("SQL 来源只允许单条只读查询。", "SQL_MULTIPLE_STATEMENTS")
    if "--" in body or "/*" in body:
        raise EngineError("SQL 来源定义不能包含注释。", "SQL_COMMENT_NOT_ALLOWED")
    match = _SQL_FORBIDDEN.search(body)
    if match:
        raise EngineError(
            f"SQL 来源包含不允许的关键字：{match.group(1).upper()}", "SQL_NOT_READONLY"
        )


def get_source_secret(row: dict[str, Any]) -> str:
    auth_mode = row.get("auth_mode") or "trusted"
    if auth_mode == "sql":
        return decrypt_secret(row.get("password_cipher"))
    return ""


class DemoRuntime:
    """一次运行独享的读取上下文；只在内存中持有本次读取的数据帧。"""

    def __init__(self) -> None:
        self._manual_cache: dict[str, Frame] = {}
        self._excel_cache: dict[tuple[str, str], Frame] = {}

    def sql_query(self, source_code: str, sql: str) -> Frame:
        validate_readonly_sql(sql)
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, code, name, server, database_name, driver, auth_mode, username, password_cipher "
                "FROM dbo.data_source WHERE code = ?",
                source_code,
            )
            record = cur.fetchone()
        if record is None:
            raise EngineError(f"未登记的数据源：{source_code}", "SOURCE_NOT_FOUND")
        source = dict(zip([column[0] for column in cur.description], record))
        password = get_source_secret(source)
        conn = None
        cursor = None
        try:
            conn = db.connect(
                source["database_name"],
                server=source["server"],
                driver=source["driver"],
                auth_mode=source["auth_mode"],
                username=source.get("username") or "",
                password=password,
                timeout=settings.sql_timeout_seconds,
                autocommit=True,
            )
            cursor = conn.cursor()
            cursor.execute(sql)
            if cursor.description is None:
                raise EngineError("数据源查询没有返回结果集。", "SQL_NO_RESULT")
            columns = [column[0] for column in cursor.description]
            raw_rows = cursor.fetchmany(settings.max_query_rows + 1)
            if len(raw_rows) > settings.max_query_rows:
                raise EngineError(
                    f"数据源返回超过本次运行上限 {settings.max_query_rows:,} 行，请缩小取数范围或下推筛选条件。",
                    "SQL_ROW_LIMIT",
                )
            rows = [dict(zip(columns, row)) for row in raw_rows]
        except EngineError:
            raise
        except pyodbc.Error as exc:
            logger.warning("SQL source %s failed: %s", source_code, exc)
            detail = str(exc.args[1] if len(exc.args) > 1 else exc).splitlines()[0][:240]
            raise EngineError(
                f"数据源「{source['name']}」读取失败：{detail}", "SQL_SOURCE_FAILED"
            ) from exc
        finally:
            if cursor is not None:
                cursor.close()
            if conn is not None:
                conn.close()
        lineage = [
            {
                "kind": "sql",
                "label": "SQL Server",
                "name": "项目与合同基础",
                "detail": f"{source['name']} · {source['database_name']}",
                "version": "实时读取",
                "source_code": source["code"],
            }
        ]
        return Frame(columns, rows, lineage)

    def manual_targets(self, period: str) -> Frame:
        if period in self._manual_cache:
            return self._manual_cache[period]
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT TOP (1) id, period, revision_no, note, created_by, created_at "
                "FROM dbo.manual_revision WHERE period = ? ORDER BY revision_no DESC",
                period,
            )
            revision = cur.fetchone()
            if revision is None:
                # 下一期尚未维护目标是正常状态：表样仍可预览，目标相关值显示为空，
                # 不能因为手工目标未录入就把整个期间从可选范围里藏起来。
                frame = Frame(
                    ["project_code", "target_amount_yuan"],
                    [],
                    [{"kind": "manual", "label": "手工维护", "name": "月度目标", "detail": "本期尚未维护", "version": None}],
                    [f"{_period_text(period)}尚未维护月度目标，目标相关指标显示为空；请到「手工数据」保存本期目标。"],
                )
                self._manual_cache[period] = frame
                return frame
            revision_columns = [column[0] for column in cur.description]
            revision_row = dict(zip(revision_columns, revision))
            cur.execute(
                "SELECT project_code, target_amount_yuan FROM dbo.manual_target_value "
                "WHERE revision_id = ? ORDER BY project_code",
                revision_row["id"],
            )
            rows = [
                {"project_code": row[0], "target_amount_yuan": Decimal(row[1])}
                for row in cur.fetchall()
            ]
        lineage = [
            {
                "kind": "manual",
                "label": "手工维护",
                "name": "月度目标",
                "detail": f"第 {revision_row['revision_no']} 版 · {revision_row['created_by']}",
                "version": f"revision:{revision_row['id']}",
                "revision_id": revision_row["id"],
                "revision_no": revision_row["revision_no"],
                "created_at": _iso(revision_row["created_at"]),
            }
        ]
        frame = Frame(
            ["project_code", "target_amount_yuan"], rows, lineage,
            ["月度目标来自手工维护版本，保存新版本不会覆盖旧版本。"],
        )
        self._manual_cache[period] = frame
        return frame

    def excel_batch(self, template: str, period: str) -> Frame:
        key = (template, period)
        if key in self._excel_cache:
            return self._excel_cache[key]
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT TOP (1) id, batch_no, filename, uploaded_by, uploaded_at, row_count "
                "FROM dbo.import_batch WHERE template_code = ? AND period = ? AND status = 'accepted' "
                "ORDER BY uploaded_at DESC, id DESC",
                template,
                period,
            )
            batch = cur.fetchone()
            if batch is None:
                frame = Frame(
                    ["project_code", "actual_amount_yuan"],
                    [],
                    [
                        {
                            "kind": "excel",
                            "label": "Excel 批次",
                            "name": "实际完成",
                            "detail": "本期尚无已接收批次",
                            "version": None,
                        }
                    ],
                    ["本期实际完成尚无已接收的 Excel 批次，实际完成与完成率显示为「—」。"],
                )
                self._excel_cache[key] = frame
                return frame
            batch_columns = [column[0] for column in cur.description]
            batch_row = dict(zip(batch_columns, batch))
            cur.execute(
                "SELECT project_code, actual_amount_yuan FROM dbo.import_actual_value "
                "WHERE batch_id = ? ORDER BY row_no",
                batch_row["id"],
            )
            rows = [
                {"project_code": row[0], "actual_amount_yuan": Decimal(row[1])}
                for row in cur.fetchall()
            ]
        lineage = [
            {
                "kind": "excel",
                "label": "Excel 批次",
                "name": "实际完成",
                "detail": f"{batch_row['batch_no']} · {batch_row['filename']}",
                "version": batch_row["batch_no"],
                "batch_id": batch_row["id"],
                "row_count": batch_row["row_count"],
                "uploaded_by": batch_row["uploaded_by"],
                "uploaded_at": _iso(batch_row["uploaded_at"]),
            }
        ]
        frame = Frame(["project_code", "actual_amount_yuan"], rows, lineage)
        self._excel_cache[key] = frame
        return frame


def _period_text(period: str) -> str:
    year, _, month = period.partition("-")
    return f"{year}年{int(month):02d}月" if month.isdigit() else period


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.isoformat()
