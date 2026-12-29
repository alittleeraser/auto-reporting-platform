"""可配置的递增台账引擎：按 UI 提交的列定义和新增行规则生成完整工作簿。"""

from __future__ import annotations

import calendar
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .. import db
from ..config import settings
from .errors import ServiceError
from .formula import FormulaError, evaluate_expression, validate_expression
from .export_safety import excel_safe_text, resolve_template_workbook


COLUMN_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
WINDOW_RE = re.compile(r"(PREV|RUNSUM)\(\s*[\"']([a-z][a-z0-9_]{1,39})[\"']\s*\)")
FORMATS = {"number2": "#,##0.00", "integer": "#,##0", "percent": "0.00%", "date": "yyyy-mm-dd", "text": "@"}

SOURCE_FIELDS = [
    ("invoice_no", "发票号", "text"), ("seq", "序号", "integer"), ("confirm_date", "确认日期", "date"),
    ("receipt_date", "收款日期", "date"), ("confirm_rate_frozen", "确认汇率", "number2"),
    ("receipt_rate_frozen", "收款汇率", "number2"), ("historical_rate", "历史汇率", "number2"),
    ("vat_rate", "增值税税率", "percent"), ("retention_rate", "保证金比例", "percent"),
    ("prepay_ratio", "预付款比例", "percent"), ("confirmed_gross_rub", "确认进度（含税，卢布）", "number2"),
    ("eff_net", "确认进度（不含税，卢布）", "number2"), ("eff_vat", "增值税额（卢布）", "number2"),
    ("eff_retention", "履约保证金（卢布）", "number2"), ("eff_prepay1", "抵扣预付1（卢布）", "number2"),
    ("eff_prepay2", "抵扣预付2（卢布）", "number2"), ("eff_prepay3", "抵扣预付3（卢布）", "number2"),
    ("makeup_prepay_offset_rub", "补扣预付款（卢布）", "number2"),
    ("eff_received_principal", "实收本金（卢布）", "number2"), ("eff_received_net", "实收不含税（卢布）", "number2"),
    ("eff_received_vat", "实收增值税（卢布）", "number2"), ("eff_received_gross", "实收含税（卢布）", "number2"),
    ("owner_fine_rub", "业主罚款（卢布）", "number2"), ("contract_name", "合同", "text"),
    ("confirm_year", "确认年份（派生）", "integer"), ("confirm_month", "确认月份（派生）", "integer"),
    ("prev_month_start", "报告期上月月初（派生）", "date"), ("apply_date", "申报日期（确认日期−7天）", "date"),
    ("month_start", "确认月份月初（派生）", "date"), ("main_revenue_month", "当月主营业务收入（PL，派生）", "number2"),
]


def source_options() -> dict[str, Any]:
    return {"source": "owner_collection_invoice", "sourceLabel": "收业主款台账（全局，每张发票一行）", "fields": [{"code": c, "label": l, "format": f} for c, l, f in SOURCE_FIELDS], "formats": [{"value": k, "label": {"number2": "两位小数", "integer": "整数", "percent": "百分比", "date": "日期", "text": "文本"}[k]} for k in FORMATS], "defaultColumns": [
        {"code": "invoice_no", "header": "发票号", "type": "field", "field": "invoice_no", "format": "text", "width": 170},
        {"code": "confirm_date", "header": "确认日期", "type": "field", "field": "confirm_date", "format": "date", "width": 110},
        {"code": "gross_rub", "header": "确认进度含税（卢布）", "type": "field", "field": "confirmed_gross_rub", "format": "number2", "width": 180},
        {"code": "gross_cny", "header": "确认进度含税（人民币）", "type": "formula", "expression": "ROUND({{gross_rub}} * {{confirm_rate_frozen}}, 2)", "format": "number2", "width": 180},
    ]}


def _clean_columns(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not (1 <= len(raw) <= 60):
        raise ServiceError("台账至少需要 1 列、最多 60 列。", code="LEDGER_COLUMNS_INVALID", status=422)
    result, seen = [], set()
    field_codes = {c for c, _, _ in SOURCE_FIELDS}
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ServiceError("列定义格式不正确。", code="LEDGER_COLUMNS_INVALID", status=422)
        code = str(item.get("code") or "").strip()
        header = str(item.get("header") or "").strip()
        kind = item.get("type")
        fmt = item.get("format") or "number2"
        if not COLUMN_KEY_RE.match(code):
            raise ServiceError(f"第 {index} 列编码需小写字母开头，只含小写字母/数字/下划线（2–40位）。", code="LEDGER_COLUMN_CODE_INVALID", status=422)
        if code in seen:
            raise ServiceError(f"列编码重复：{code}", code="LEDGER_COLUMN_CODE_INVALID", status=422)
        if not header:
            raise ServiceError(f"第 {index} 列缺少表头名称。", code="LEDGER_COLUMNS_INVALID", status=422)
        if kind not in {"field", "formula", "constant"} or fmt not in FORMATS:
            raise ServiceError(f"第 {index} 列类型或格式不正确。", code="LEDGER_COLUMNS_INVALID", status=422)
        out = {"code": code, "header": header[:80], "type": kind, "format": fmt, "width": min(max(int(item.get("width") or 130), 60), 360)}
        if "position" in item and item.get("position") not in (None, ""):
            pos = int(item["position"])
            if not (1 <= pos <= 100):
                raise ServiceError(f"第 {index} 列的输出位置不正确。", code="LEDGER_COLUMNS_INVALID", status=422)
            out["position"] = pos
        if item.get("export") is False:
            out["export"] = False
        if kind == "field":
            if item.get("field") not in field_codes:
                raise ServiceError(f"第 {index} 列选择了未知来源字段。", code="LEDGER_COLUMN_FIELD_INVALID", status=422)
            out["field"] = item["field"]
        elif kind == "formula":
            expression = str(item.get("expression") or "").strip()
            if not expression:
                raise ServiceError(f"第 {index} 列公式为空。", code="LEDGER_COLUMNS_INVALID", status=422)
            out["expression"] = expression
        else:
            out["value"] = item.get("value")
        seen.add(code)
        result.append(out)
    # 校验公式引用：列之间允许前向引用，由计算阶段按依赖顺序求解并检测循环。
    numeric_sources = {c for c, _, f in SOURCE_FIELDS if f != "text"}
    available = set(numeric_sources)
    available.update(col["code"] for col in result if col["type"] in {"formula", "constant"} or col["format"] not in {"text", "date"})
    for col in result:
        if col["type"] == "formula":
            probe = WINDOW_RE.sub("0", col["expression"])
            try:
                validate_expression(probe, set(available))
            except FormulaError as exc:
                raise ServiceError(f"列「{col['header']}」公式不正确：{exc.message}", code="LEDGER_FORMULA_INVALID", status=422) from exc
    return result


def _clean_rules(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    period_field = raw.get("periodField") or "confirm_date"
    if period_field not in {"confirm_date", "receipt_date"}:
        raise ServiceError("新增行归属月份只能按确认日期或收款日期。", code="LEDGER_RULES_INVALID", status=422)
    result = {"source": "owner_collection_invoice", "periodField": period_field, "sort": "seq", "rowMode": "one_per_invoice", "granularity": "每张符合条件的发票生成一行，按 seq 升序；完整视图从项目开始生成到报表期末。"}
    if raw.get("templateStartRow") not in (None, ""):
        win = int(raw["templateStartRow"])
        if not (2 <= win <= 200):
            raise ServiceError("模板起始行不正确。", code="LEDGER_RULES_INVALID", status=422)
        result["templateStartRow"] = win
    return result


def validate_definition(columns: Any, rules: Any = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    return _clean_columns(columns), _clean_rules(rules)


def _month_revenue(period: str) -> Decimal:
    from .profit import ProfitRuntime
    return ProfitRuntime(period).resolve("主营业务收入", "本期")


def _row_source(period: str | None, period_field: str = "confirm_date") -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.vw_owner_collection_invoice_calc ORDER BY seq")
        cols = [c[0] for c in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    if period:
        y, m = (int(p) for p in period.split("-")[:2])
        end = date(y, m, calendar.monthrange(y, m)[1])
        rows = [r for r in rows if r.get(period_field) is not None and r[period_field] <= end]
    last_month_row: dict[str, int] = {}
    for index, row in enumerate(rows):
        d = row.get("confirm_date")
        if not d:
            continue
        key = f"{d.year:04d}-{d.month:02d}"
        row["confirm_year"] = d.year
        row["confirm_month"] = d.month
        row["month_start"] = date(d.year, d.month, 1)
        row["prev_month_start"] = date(d.year - 1, 12, 1) if d.month == 1 else date(d.year, d.month - 1, 1)
        row["apply_date"] = d - timedelta(days=7)
        row["main_revenue_month"] = Decimal("0")
        last_month_row[key] = index
    for key, index in last_month_row.items():
        rows[index]["main_revenue_month"] = _month_revenue(key)
    return rows


def compute(columns: list[dict[str, Any]], rules: dict[str, Any], period: str | None) -> list[dict[str, Any]]:
    pf = rules.get("periodField") or "confirm_date"
    rows = _row_source(period, pf)
    # 期间字段为空的行不进入该台账口径；默认源按 confirm_date，确认日期必有。
    rows = [r for r in rows if r.get(pf) is not None]
    output: list[dict[str, Any]] = []
    running: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    previous: dict[str, Any] | None = None
    col_codes = {c["code"] for c in columns}
    raw_numeric = {c for c, _, f in SOURCE_FIELDS if f not in {"text", "date"}}
    deps: dict[str, set[str]] = {}
    for c in columns:
        refs = set(re.findall(r"\{\{\s*([a-z][a-z0-9_]{1,39})\s*\}\}", c.get("expression") or "")) if c["type"] == "formula" else set()
        if c["type"] == "formula":
            refs.update(m.group(1) for m in re.finditer(r'RUNSUM\(\s*["\']([a-z][a-z0-9_]{1,39})["\']\s*\)', c.get("expression") or ""))
        deps[c["code"]] = (refs & col_codes) - raw_numeric - {c["code"]}
    for raw in rows:
        current: dict[str, Any] = dict(raw)
        check: dict[str, Any] = {}
        pending = list(columns)
        while pending:
            progressed = False
            for col in list(pending):
                if col["type"] == "formula" and not deps[col["code"]].issubset(check):
                    continue
                pending.remove(col)
                progressed = True
                key = col["code"]
                if col["type"] == "field":
                    value = raw.get(col["field"])
                elif col["type"] == "constant":
                    value = col.get("value")
                    if value not in (None, "") and col["format"] in {"number2", "integer", "percent"}:
                        try:
                            value = Decimal(str(value))
                        except InvalidOperation:
                            value = None
                else:
                    expression = col["expression"]
                    step1 = re.sub(r"RUNSUM\(\s*[\"']([a-z][a-z0-9_]{1,39})[\"']\s*\)", lambda m: str(running.get(m.group(1), Decimal("0"))), expression)
                    step2 = re.sub(r"PREV\(\s*[\"']([a-z][a-z0-9_]{1,39})[\"']\s*\)", lambda m: str((previous or {}).get(m.group(1)) or Decimal("0")), step1)
                    env = {**raw, **check}
                    # 来源数值字段为空时按 0 参与公式（例如历史发票缺少历史汇率）。
                    for field_code, _, field_format in SOURCE_FIELDS:
                        if field_format not in {"text", "date"} and env.get(field_code) is None:
                            env[field_code] = Decimal("0")
                    allowed = {k for k, v in env.items() if isinstance(v, (Decimal, int, float)) and not isinstance(v, bool)}
                    try:
                        value = evaluate_expression(step2, env, allowed)
                    except FormulaError as exc:
                        raise ServiceError(f"列「{col['header']}」计算失败：{exc.message}", code="LEDGER_FORMULA_EVALUATION", status=422) from exc
                check[key] = value
                current[key] = value
                if isinstance(value, (Decimal, int, float)):
                    running[key] += Decimal(str(value))
            if not progressed:
                names = "、".join(c["header"] for c in pending)
                raise ServiceError(f"列公式存在循环依赖：{names}", code="LEDGER_FORMULA_CYCLE", status=422)
        output.append(current)
        previous = current
    return output


def generate_declarative(ledger: dict[str, Any], period: str | None) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    columns = ledger["columns"]
    rules = ledger["rules"]
    rows = compute(columns, rules, period)
    if ledger.get("templateFile"):
        return _generate_template_ledger(ledger, rows, period)
    wb = Workbook()
    ws = wb.active
    ws.title = ledger["name"][:31] or "递增台账"
    total_cols = len(columns)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    ws.cell(1, 1, ledger["name"]).font = Font(bold=True, size=15, color="FFFFFF")
    ws.cell(1, 1).fill = PatternFill("solid", fgColor="173F66")
    ws.cell(1, 1).alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30
    thin = Side(style="thin", color="B7C7DA")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for ci, col in enumerate(columns, start=1):
        cell = ws.cell(2, ci, col["header"])
        cell.font = Font(bold=True, color="234B72")
        cell.fill = PatternFill("solid", fgColor="EAF3FC")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
        ws.column_dimensions[cell.column_letter].width = max(10, col["width"] / 7)
    ws.freeze_panes = "A3"
    for ri, row in enumerate(rows, start=3):
        for ci, col in enumerate(columns, start=1):
            value = row.get(col["code"])
            cell = ws.cell(ri, ci, excel_safe_text(value))
            cell.number_format = FORMATS.get(col["format"], "General")
            cell.border = border
            if col["format"] in {"number2", "integer", "percent"}:
                cell.alignment = Alignment(horizontal="right")
            if col["format"] == "date" and isinstance(value, date):
                cell.number_format = "yyyy-mm-dd"
    exports = settings.data_dir / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    label = period or "latest"
    target = exports / f"{ledger['code']}-{label}.xlsx"
    wb.save(target)
    return target


def _generate_template_ledger(ledger: dict[str, Any], rows: list[dict[str, Any]], period: str | None) -> Path:
    from copy import copy
    from openpyxl import load_workbook

    try:
        template = resolve_template_workbook(ledger["templateFile"])
    except (FileNotFoundError, ValueError) as exc:
        raise ServiceError(f"台账版式模板不存在或文件名不合法：{ledger['templateFile']}", code="LEDGER_TEMPLATE_MISSING", status=422) from exc
    wf = load_workbook(template, data_only=False)
    wv = load_workbook(template, data_only=True)
    ws = wf.worksheets[1]
    cached = wv.worksheets[1]
    start = int((ledger.get("rules") or {}).get("templateStartRow") or 7)
    last_old = ws.max_row
    styles = {c: copy(ws.cell(last_old, c)._style) for c in range(1, ws.max_column + 1)}
    row_height = ws.row_dimensions[last_old].height
    ws.delete_rows(start, max(0, ws.max_row - start + 1))
    exported = sorted((c for c in ledger["columns"] if c.get("export", True)), key=lambda c: int(c.get("position") or 999))
    next_position = max((int(c.get("position") or 0) for c in exported), default=0) + 1
    for i, row in enumerate(rows):
        rr = start + i
        for col in exported:
            c = int(col.get("position") or next_position)
            if not col.get("position"):
                next_position += 1
            value = row.get(col["code"])
            if isinstance(value, Decimal):
                value = float(value)
            cell = ws.cell(rr, c)
            cell.value = excel_safe_text(value)
            cell._style = copy(styles[c])
        if row_height:
            ws.row_dimensions[rr].height = row_height
    exports = settings.data_dir / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    label = period or "latest"
    target = exports / f"经济运行分析在建项目产值-开票-收款信息统计表-{label}.xlsx"
    wf.save(target)
    return target
