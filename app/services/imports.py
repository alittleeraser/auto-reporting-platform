from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .. import db
from ..config import settings
from ..demo_data import (
    TEMPLATE_CODE,
    TEMPLATE_COLUMNS,
    TEMPLATE_SHEET,
    TEMPLATE_VERSION,
)
from .errors import ConflictError, NotFoundError, ServiceError
from .manual import PERIOD_RE
from .runtime import DemoRuntime


MAX_IMPORT_ROWS = 5000


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def safe_filename(filename: str | None) -> str:
    name = re.split(r"[\\/]", filename or "")[-1].strip()
    return name[:200] or "upload.xlsx"


def _wan(value: Any) -> str:
    amount = (Decimal(value) / Decimal("10000")).quantize(Decimal("0.01"))
    return f"{amount:,.2f}"


def _validation_error(errors: list[dict[str, Any]]) -> ServiceError:
    return ServiceError(
        f"Excel 校验未通过，共 {len(errors)} 项问题，未写入任何批次。",
        code="IMPORT_VALIDATION_FAILED",
        status=422,
        details={"errors": errors[:100]},
    )


def validate_workbook(data: bytes, filename: str) -> dict[str, Any]:
    if not data:
        raise ServiceError("上传的文件为空。", code="IMPORT_EMPTY_FILE", status=422)
    if len(data) > settings.max_upload_bytes:
        raise ServiceError("文件超过 5 MB 上限，请拆分后上传。", code="IMPORT_TOO_LARGE", status=413)
    if not filename.lower().endswith(".xlsx"):
        raise ServiceError("只支持 .xlsx 固定模板，请将旧版 .xls 另存为 .xlsx。", code="IMPORT_FILE_TYPE", status=422)

    errors: list[dict[str, Any]] = []
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ServiceError("无法打开该 Excel，文件可能已损坏或不是有效的 .xlsx。", code="IMPORT_BAD_FILE", status=422) from exc

    try:
        if TEMPLATE_SHEET not in wb.sheetnames:
            raise _validation_error(
                [{"row": 0, "column": "工作表", "message": f"缺少「{TEMPLATE_SHEET}」工作表"}]
            )
        ws = wb[TEMPLATE_SHEET]
        iterator = ws.iter_rows(values_only=True)
        try:
            raw_header = next(iterator)
        except StopIteration:
            raise _validation_error([{"row": 1, "column": "表头", "message": "工作表为空"}])
        header_values = list(raw_header)
        while header_values and (header_values[-1] is None or str(header_values[-1]).strip() == ""):
            header_values.pop()
        header = [str(value).strip() if value is not None else "" for value in header_values]
        if header != TEMPLATE_COLUMNS:
            raise _validation_error(
                [
                    {
                        "row": 1,
                        "column": "表头",
                        "message": "表头必须依次为：" + " / ".join(TEMPLATE_COLUMNS),
                    }
                ]
            )

        project_codes = {
            row["project_code"]
            for row in DemoRuntime().sql_query(
                "demo_sql",
                "SELECT project_code FROM dbo.project_master WHERE is_active = 1 ORDER BY project_code",
            ).rows
        }
        parsed: list[dict[str, Any]] = []
        seen_codes: dict[str, int] = {}
        expected_period: str | None = None
        data_rows_seen = 0
        for excel_row, values in enumerate(iterator, start=2):
            values = list(values)
            if all(value is None or (isinstance(value, str) and not value.strip()) for value in values):
                continue
            data_rows_seen += 1
            if data_rows_seen > MAX_IMPORT_ROWS:
                errors.append({"row": excel_row, "column": "数据行", "message": f"单批最多 {MAX_IMPORT_ROWS} 行"})
                break
            if len(values) > len(TEMPLATE_COLUMNS) and any(
                value is not None and str(value).strip() != ""
                for value in values[len(TEMPLATE_COLUMNS):]
            ):
                errors.append({"row": excel_row, "column": "模板", "message": "存在固定模板之外的列"})

            raw_code = values[0] if len(values) > 0 else None
            raw_period = values[1] if len(values) > 1 else None
            raw_amount = values[2] if len(values) > 2 else None
            raw_remark = values[3] if len(values) > 3 else None
            row_errors_before = len(errors)
            code = "" if raw_code is None else str(raw_code).strip()
            if not code:
                errors.append({"row": excel_row, "column": "项目编码", "message": "项目编码不能为空"})
            elif code not in project_codes:
                errors.append({"row": excel_row, "column": "项目编码", "message": "项目编码不存在或已停用"})
            elif code in seen_codes:
                errors.append(
                    {
                        "row": excel_row,
                        "column": "项目编码",
                        "message": f"与第 {seen_codes[code]} 行的项目编码重复",
                    }
                )
            else:
                seen_codes[code] = excel_row

            period = "" if raw_period is None else str(raw_period).strip()
            if not PERIOD_RE.match(period):
                errors.append({"row": excel_row, "column": "期间", "message": "期间应为 YYYY-MM，例如 2026-11"})
            else:
                if expected_period is None:
                    expected_period = period
                elif period != expected_period:
                    errors.append(
                        {"row": excel_row, "column": "期间", "message": f"一份文件只能包含一个期间（{expected_period}）"}
                    )

            amount: Decimal | None = None
            if raw_amount is None or (isinstance(raw_amount, str) and not raw_amount.strip()):
                errors.append({"row": excel_row, "column": "实际完成额（元）", "message": "实际完成额不能为空"})
            elif isinstance(raw_amount, bool):
                errors.append({"row": excel_row, "column": "实际完成额（元）", "message": "实际完成额必须是数字"})
            else:
                text = str(raw_amount).strip().replace(",", "")
                try:
                    amount = Decimal(text)
                except (InvalidOperation, ValueError):
                    amount = None
                if amount is None or not amount.is_finite():
                    errors.append({"row": excel_row, "column": "实际完成额（元）", "message": "实际完成额不是有效数字"})
                elif amount < 0:
                    errors.append({"row": excel_row, "column": "实际完成额（元）", "message": "实际完成额不能为负数"})
                elif amount > Decimal("999999999999.99"):
                    errors.append({"row": excel_row, "column": "实际完成额（元）", "message": "实际完成额超出允许范围"})
                elif amount != amount.quantize(Decimal("0.01")):
                    errors.append({"row": excel_row, "column": "实际完成额（元）", "message": "实际完成额最多保留两位小数"})
                else:
                    amount = amount.quantize(Decimal("0.01"))

            remark = "" if raw_remark is None else str(raw_remark).strip()
            if len(remark) > 200:
                errors.append({"row": excel_row, "column": "备注", "message": "备注不能超过 200 个字符"})

            if len(errors) == row_errors_before and code and period and amount is not None:
                parsed.append(
                    {
                        "row_no": excel_row,
                        "project_code": code,
                        "period": period,
                        "actual_amount_yuan": amount,
                        "remark": remark or None,
                    }
                )

        if data_rows_seen == 0:
            errors.append({"row": 2, "column": "数据行", "message": "模板中没有可导入的数据行"})
        if errors:
            raise _validation_error(errors)
        if not parsed or expected_period is None:
            raise _validation_error([{"row": 2, "column": "数据行", "message": "模板中没有可导入的数据行"}])
    finally:
        wb.close()

    return {
        "filename": filename,
        "period": expected_period,
        "rows": parsed,
        "row_count": len(parsed),
        "total_amount_yuan": sum((row["actual_amount_yuan"] for row in parsed), Decimal("0")),
        "file_hash": hashlib.sha256(data).hexdigest(),
    }


def _public_batch(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "batchNo": row["batch_no"],
        "templateCode": row["template_code"],
        "period": row["period"].strip(),
        "filename": row["filename"],
        "fileHash": row["file_hash"],
        "rowCount": row["row_count"],
        "totalAmountWan": _wan(row["total_amount_yuan"]),
        "status": row["status"],
        "uploadedBy": row["uploaded_by"],
        "uploadedAt": _iso(row["uploaded_at"]),
    }


def upload_actuals(file_bytes: bytes, filename: str | None, uploaded_by: str) -> dict[str, Any]:
    clean_name = safe_filename(filename)
    if len(file_bytes) > settings.max_upload_bytes:
        raise ServiceError("文件超过 5 MB 上限，请拆分后上传。", code="IMPORT_TOO_LARGE", status=413)
    digest = hashlib.sha256(file_bytes).hexdigest()
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT batch_no FROM dbo.import_batch WHERE file_hash = ?", digest)
        duplicate = cur.fetchone()
        if duplicate:
            raise ConflictError(
                f"该文件内容已导入为批次 {duplicate[0]}，未重复接收。",
                "IMPORT_DUPLICATE",
            )
    validated = validate_workbook(file_bytes, clean_name)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = uuid.uuid4().hex + ".xlsx"
    target = settings.upload_dir / stored_name
    target.write_bytes(file_bytes)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        with db.meta_connection() as conn:
            cur = conn.cursor()
            temp_no = "TMP-" + uuid.uuid4().hex
            cur.execute(
                "INSERT INTO dbo.import_batch "
                "(batch_no, template_code, template_version, period, filename, stored_name, file_hash, row_count, total_amount_yuan, status, uploaded_by, uploaded_at) "
                "OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'accepted', ?, ?)",
                temp_no,
                TEMPLATE_CODE,
                TEMPLATE_VERSION,
                validated["period"],
                clean_name,
                stored_name,
                digest,
                validated["row_count"],
                validated["total_amount_yuan"],
                uploaded_by,
                now,
            )
            batch_id = int(cur.fetchone()[0])
            batch_no = f"IMP-{validated['period'].replace('-', '')}-{batch_id:04d}"
            cur.execute("UPDATE dbo.import_batch SET batch_no = ? WHERE id = ?", batch_no, batch_id)
            for row in validated["rows"]:
                cur.execute(
                    "INSERT INTO dbo.import_actual_value (batch_id, row_no, project_code, period, actual_amount_yuan, remark) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    batch_id,
                    row["row_no"],
                    row["project_code"],
                    row["period"],
                    row["actual_amount_yuan"],
                    row["remark"],
                )
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return get_batch(batch_id)


def _batch_query(where: str = "", order: str = "ORDER BY uploaded_at DESC, id DESC") -> str:
    return (
        "SELECT id, batch_no, template_code, template_version, period, filename, stored_name, file_hash, "
        "row_count, total_amount_yuan, status, uploaded_by, uploaded_at FROM dbo.import_batch "
        + where + " " + order
    )


def get_batch(batch_id: int) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(_batch_query("WHERE id = ?", ""), batch_id)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("导入批次不存在。", "BATCH_NOT_FOUND")
        return _public_batch(dict(zip([column[0] for column in cur.description], row)))


def list_batches(limit: int = 60) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(_batch_query("", f"ORDER BY uploaded_at DESC, id DESC OFFSET 0 ROWS FETCH NEXT {limit} ROWS ONLY"))
        return [
            _public_batch(dict(zip([column[0] for column in cur.description], row)))
            for row in cur.fetchall()
        ]


def get_batch_file(batch_id: int) -> tuple[str, bytes]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT filename, stored_name FROM dbo.import_batch WHERE id = ?", batch_id)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("导入批次不存在。", "BATCH_NOT_FOUND")
    path: Path = settings.upload_dir / row[1]
    if not path.exists():
        raise NotFoundError("原始文件已不在上传目录中。", "BATCH_FILE_MISSING")
    return row[0], path.read_bytes()
