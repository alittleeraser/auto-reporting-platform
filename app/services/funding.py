"""资金情况表月度语义模型：导入工具导出的 xlsx（人民币透视）→ FUND(...) 引用。"""

from __future__ import annotations

import hashlib
import io
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from .. import db
from .errors import ServiceError
from .numeric import parse_decimal


MAX_IMPORT_BYTES = 20 * 1024 * 1024
SHEET_NAME = "人民币透视"


def _money(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "0.00"
    if isinstance(value, bool):
        raise ValueError("布尔值不能作为金额")
    try:
        return format(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"非数字金额：{value}") from exc


def parse_funding_workbook(content: bytes) -> dict[str, Any]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    if SHEET_NAME not in wb.sheetnames:
        wb.close()
        raise ServiceError(f"资金情况表缺少「{SHEET_NAME}」工作表。", code="FUNDING_SHEET_MISSING", status=422)
    ws = wb[SHEET_NAME]
    rows = [list(row) for row in ws.iter_rows(values_only=True)]
    wb.close()
    # 定位日期表头：包含最多 datetime/date 的行（实证为第 3 行）。
    header_idx = None
    best = 0
    for index, row in enumerate(rows[:15]):
        count = sum(1 for value in row if isinstance(value, (datetime, date)))
        if count > best:
            best, header_idx = count, index
    if header_idx is None or best < 6:
        raise ServiceError("资金情况表表头不符合预期：找不到月度日期列。", code="FUNDING_HEADER_INVALID", status=422)
    header = rows[header_idx]
    period_cols: list[tuple[int, str]] = []
    for col, value in enumerate(header):
        if isinstance(value, (datetime, date)):
            period_cols.append((col, f"{value.year:04d}-{value.month:02d}"))
    cumulative_col = None
    for index, row in enumerate(rows[: header_idx + 1]):
        for col, value in enumerate(row):
            if isinstance(value, str) and value.strip() == "项目开累":
                cumulative_col = col
    if cumulative_col is None:
        raise ServiceError("资金情况表缺少「项目开累」列。", code="FUNDING_HEADER_INVALID", status=422)
    facts: dict[str, dict[str, dict[str, str]]] = {}
    metrics: list[str] = []
    for row in rows[header_idx + 1 :]:
        if len(row) <= cumulative_col:
            continue
        label = row[0].strip() if isinstance(row[0], str) else ""
        if not label:
            continue
        try:
            cumulative = _money(row[cumulative_col])
            current_values = {period: _money(row[col]) for col, period in period_cols}
        except ValueError as exc:
            raise ServiceError(f"资金情况表行「{label}」包含非数字金额：{exc}", code="FUNDING_VALUE_INVALID", status=422) from exc
        if label in facts:
            raise ServiceError(f"资金情况表存在重复指标行：{label}", code="FUNDING_METRIC_DUPLICATE", status=422)
        facts[label] = {period: {"current": current_values[period], "cumulative": cumulative} for _, period in period_cols}
        metrics.append(label)
    if not metrics or not period_cols:
        raise ServiceError("资金情况表没有可导入的月度数据。", code="FUNDING_EMPTY", status=422)
    periods = [period for _, period in period_cols]
    return {
        "source_sheet": SHEET_NAME, "metrics": metrics, "periods": periods,
        "period_from": min(periods), "period_to": max(periods), "facts": facts,
    }


def import_funding_workbook(filename: str, content: bytes, user: dict[str, Any]) -> dict[str, Any]:
    if not filename.lower().endswith(".xlsx"):
        raise ServiceError("仅支持资金工具导出的 .xlsx 文件。", code="FUNDING_FILE_INVALID", status=422)
    if not content or len(content) > MAX_IMPORT_BYTES:
        raise ServiceError("资金情况表文件为空或超过 20 MB。", code="FUNDING_FILE_INVALID", status=422)
    parsed = parse_funding_workbook(content)
    digest = hashlib.sha256(content).hexdigest()
    display = str(user.get("display_name") or user.get("username") or "")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO dbo.global_funding_snapshot (filename, file_hash, source_sheet, period_from, period_to, period_count, metric_count, imported_by, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            filename[:260], digest, parsed["source_sheet"], parsed["period_from"], parsed["period_to"], len(parsed["periods"]), len(parsed["metrics"]), display, now,
        )
        cur.execute("SELECT @@IDENTITY")
        snapshot_id = int(cur.fetchone()[0])
        for metric in parsed["metrics"]:
            for period in parsed["periods"]:
                fact = parsed["facts"][metric][period]
                cur.execute("SELECT 1 FROM dbo.global_funding_fact WHERE period=? AND metric=?", period, metric[:120])
                if cur.fetchone():
                    cur.execute(
                        "UPDATE dbo.global_funding_fact SET current_value=?, cumulative_value=?, snapshot_id=? WHERE period=? AND metric=?",
                        fact["current"], fact["cumulative"], snapshot_id, period, metric[:120],
                    )
                else:
                    cur.execute(
                        "INSERT INTO dbo.global_funding_fact (period, metric, current_value, cumulative_value, snapshot_id) VALUES (?, ?, ?, ?, ?)",
                        period, metric[:120], fact["current"], fact["cumulative"], snapshot_id,
                    )
    return {"snapshotId": snapshot_id, "filename": filename, "periodFrom": parsed["period_from"], "periodTo": parsed["period_to"], "periodCount": len(parsed["periods"]), "metricCount": len(parsed["metrics"])}


class FundingRuntime:
    def __init__(self, period: str):
        self.period = period
        self._facts: dict[str, tuple[str | None, str | None]] | None = None

    def _load(self) -> dict[str, tuple[str | None, str | None]]:
        if self._facts is not None:
            return self._facts
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute("SELECT metric, current_value, cumulative_value FROM dbo.global_funding_fact WHERE period = ?", self.period)
            rows = cur.fetchall()
        if not rows:
            raise ServiceError(f"全局资金模型尚未导入包含 {self.period} 的资金情况表，或该月不在导出文件中。", code="FUNDING_PERIOD_MISSING", status=422)
        self._facts = {str(metric): (current, cumulative) for metric, current, cumulative in rows}
        return self._facts

    def resolve(self, metric: str, kind: str) -> Decimal | None:
        facts = self._load()
        if metric not in facts:
            raise ServiceError(f"资金情况模型中没有指标：{metric}。", code="FUNDING_METRIC_NOT_FOUND", status=422)
        current, cumulative = facts[metric]
        value = current if kind == "本期" else cumulative
        return None if value is None else Decimal(str(value))


def list_snapshots() -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT TOP (20) * FROM dbo.global_funding_snapshot ORDER BY imported_at DESC, id DESC")
        cols = [c[0] for c in cur.description]
        items = []
        for raw in cur.fetchall():
            row = dict(zip(cols, raw))
            items.append({
                "id": row["id"], "filename": row["filename"], "hash": row["file_hash"], "sourceSheet": row["source_sheet"],
                "periodFrom": row["period_from"], "periodTo": row["period_to"], "periodCount": row["period_count"],
                "metricCount": row["metric_count"], "importedBy": row["imported_by"], "importedAt": row["imported_at"].isoformat() + "Z" if row["imported_at"] else None,
            })
        return items


DEFAULT_METRICS = [
    "账面期初余额", "进度款", "预付款", "收合作方款", "收支保证金", "贷款/调剂资金", "累计收入", "可用资金",
    "间接费用", "租车费", "房租", "机票", "签证等", "后勤物资", "行政其他费用", "HR其他费用", "薪酬支出",
    "国内员工工资及社保", "当地员工工资及社保", "中国籍境外个税", "分包工程款", "境内分包", "境外分包",
    "设备材料款", "材料", "机具费", "预制厂", "运费", "安全类费用", "QC检测费", "财务费用", "手续费",
    "汇兑损益", "利息收支", "税费", "增值税", "利润税", "其他税费", "其他支出", "上缴资金", "内部往来款",
    "费用报销", "换汇净损失", "累计支出", "现金流净额", "账面资金余额",
]


def funding_input_template(period: str) -> dict[str, Any]:
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="FUNDING_PERIOD_INVALID", status=422)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT period, metric, current_value, cumulative_value FROM dbo.global_funding_fact WHERE period = ?", period)
        facts = {str(row[1]): (row[2] or "", row[3] or "") for row in cur.fetchall()}
        cur.execute("SELECT DISTINCT period FROM dbo.global_funding_fact ORDER BY period DESC")
        periods = [str(row[0]) for row in cur.fetchall()]
    metrics = list(DEFAULT_METRICS)
    for metric in sorted(facts):
        if metric not in metrics:
            metrics.append(metric)
    return {
        "template": {"code": "funding_situation", "name": "资金情况表", "layout": "三列手工录入表：指标 / 本期 / 项目开累"},
        "period": period, "periods": periods,
        "columns": [{"code": "metric", "label": "指标"}, {"code": "current", "label": "本期数据"}, {"code": "cumulative", "label": "项目开累数据"}],
        "rows": [{"metric": metric, "current": facts.get(metric, ("", ""))[0], "cumulative": facts.get(metric, ("", ""))[1]} for metric in metrics],
    }


def save_funding_values(period: str, rows: list[dict[str, Any]], user: dict[str, Any]) -> dict[str, Any]:
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="FUNDING_PERIOD_INVALID", status=422)
    cleaned: list[tuple[str, str | None, str | None]] = []
    seen: set[str] = set()
    for item in rows or []:
        metric = str(item.get("metric") or "").strip()
        if not metric or metric in seen:
            continue
        seen.add(metric)
        def norm(value: Any) -> str | None:
            text = str(value if value is not None else "").replace(",", "").strip()
            if not text:
                return None
            try:
                return format(parse_decimal(text), "f")
            except ValueError as exc:
                raise ServiceError(f"「{metric}」的数值格式不正确：{exc}。", code="FUNDING_VALUE_INVALID", status=422) from exc
        cleaned.append((metric[:120], norm(item.get("current")), norm(item.get("cumulative"))))
    display = str(user.get("display_name") or user.get("username") or "")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT TOP (1) id FROM dbo.global_funding_snapshot ORDER BY id DESC")
        row = cur.fetchone()
        if row:
            snapshot_id = int(row[0])
        else:
            cur.execute("INSERT INTO dbo.global_funding_snapshot (filename, file_hash, source_sheet, period_from, period_to, period_count, metric_count, imported_by, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", f"手工录入 {period}", "0" * 64, "手工录入", period, period, 1, len(cleaned), display, now)
            cur.execute("SELECT @@IDENTITY"); snapshot_id = int(cur.fetchone()[0])
        for metric, current, cumulative in cleaned:
            cur.execute("SELECT 1 FROM dbo.global_funding_fact WHERE period=? AND metric=?", period, metric)
            exists = bool(cur.fetchone())
            if current is None and cumulative is None:
                if exists:
                    cur.execute("DELETE FROM dbo.global_funding_fact WHERE period=? AND metric=?", period, metric)
            elif exists:
                cur.execute("UPDATE dbo.global_funding_fact SET current_value=?, cumulative_value=?, snapshot_id=? WHERE period=? AND metric=?", current, cumulative, snapshot_id, period, metric)
            else:
                cur.execute("INSERT INTO dbo.global_funding_fact (period, metric, current_value, cumulative_value, snapshot_id) VALUES (?, ?, ?, ?, ?)", period, metric, current, cumulative, snapshot_id)
    return {"period": period, "savedRows": len([x for x in cleaned if x[1] is not None or x[2] is not None])}
