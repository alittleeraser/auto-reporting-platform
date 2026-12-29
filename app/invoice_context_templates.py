"""收业主款场景的 Dataset 元数据与上下文表样种子。"""

from __future__ import annotations

from typing import Any

from .services.ledger_engine import SOURCE_FIELDS
from .services.owner_collection_full_ledger import build_definition as build_legacy_ledger


INVOICE_DATASET_CODE = "invoice_ledger"
INVOICE_DATASET_NAME = "发票台账事实"
INVOICE_DATASET_DESCRIPTION = (
    "收业主款发票事实表：每张发票一个业务主键 invoice_no。"
    "由合成演示发票基线生成，带派生日期字段；月度损益收入不再是发票字段，已改为期间度量。"
)
INVOICE_CONTEXT_CODE = "invoice_collection_context"
INVOICE_CONTEXT_NAME = "在建项目产值开票收款统计表（上下文版）"
INVOICE_LOOKUP_CODE = "invoice_lookup_context"
INVOICE_LOOKUP_NAME = "单票查询表（手填发票号）"
INVOICE_MONTH_CODE = "invoice_month_context"
INVOICE_MONTH_NAME = "本月开票明细表（自动期间）"


def invoice_dataset_fields() -> list[dict[str, str]]:
    # main_revenue_month 是旧引擎把月度损益挂到最后一张发票的版式补丁，不是事实字段。
    return [
        {"code": code, "label": label, "format": fmt}
        for code, label, fmt in SOURCE_FIELDS
        if code != "main_revenue_month"
    ]


def build_invoice_collection_context() -> dict[str, Any]:
    old = build_legacy_ledger()
    columns: list[dict[str, Any]] = []
    for source in old["columns"]:
        column = {key: source[key] for key in ("code", "header", "format", "width", "position", "export") if key in source}
        kind = source["type"]
        code = source["code"]
        if code == "outstanding_prepay":
            binding = {"kind": "window", "op": "sum", "expression": "{{received_prepay}} - {{prepay_ad}}", "orderBy": [{"field": "seq", "direction": "asc"}]}
        elif code == "ar_balance":
            binding = {"kind": "window", "op": "sum", "expression": "{{receivable_progress}} - {{received_total}}", "orderBy": [{"field": "seq", "direction": "asc"}]}
        elif code == "cum_receipt_ratio":
            binding = {"kind": "window", "op": "ratio", "numerator": "{{received_total}}", "denominator": "{{booked_gross}}", "orderBy": [{"field": "seq", "direction": "asc"}]}
        elif code == "cash_collection_ratio":
            binding = {"kind": "window", "op": "ratio", "numerator": "{{received_total}}", "denominator": "{{monthly_revenue}}", "orderBy": [{"field": "seq", "direction": "asc"}]}
        elif code == "monthly_revenue":
            binding = {"kind": "period_metric", "resolver": "pl_main_revenue", "dateField": "confirm_date", "emit": "last_in_group"}
        elif kind == "field":
            binding = {"kind": "field", "field": source["field"]}
        elif kind == "constant":
            binding = {"kind": "constant", "value": source.get("value")}
        else:
            binding = {"kind": "formula", "expression": source["expression"]}
        column["binding"] = binding
        columns.append(column)
    return {
        "schemaVersion": 1,
        "engine": "context",
        "code": INVOICE_CONTEXT_CODE,
        "name": INVOICE_CONTEXT_NAME,
        "description": "发票事实 Dataset 的完整历史开票收款统计；余额/比率为完整源表上的有序累计，可按期间截止且不随展示筛选改变。",
        "dataset": INVOICE_DATASET_CODE,
        "parameters": [],
        "repeatRegions": [
            {
                "id": "invoices",
                "selection": {"asOfField": "confirm_date", "range": "throughPeriod", "filters": []},
                "orderBy": [{"field": "seq", "direction": "asc"}],
                "columns": columns,
            }
        ],
        "export": {
            "region": "invoices",
            "templateFile": "owner_collection_statistics_template.xlsx",
            "sheetIndex": 1,
            "startRow": 7,
            "filenamePattern": "经济运行分析在建项目产值-开票-收款信息统计表-{period}",
        },
    }


def build_invoice_lookup_context() -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "engine": "context",
        "code": INVOICE_LOOKUP_CODE,
        "name": INVOICE_LOOKUP_NAME,
        "description": "固定列查询表：手填发票号作为报表参数，经 LOOKUP/行集筛选定位唯一发票，不改变底层事实表。",
        "dataset": INVOICE_DATASET_CODE,
        "parameters": [{"code": "invoice_no", "label": "发票号", "required": True, "default": "DEMO-INV-0107"}],
        "lookupCells": [
            {"code": "confirm_date", "header": "确认日期", "parameter": "invoice_no", "field": "confirm_date", "format": "date"},
            {"code": "receipt_date", "header": "收款日期", "parameter": "invoice_no", "field": "receipt_date", "format": "date"},
            {"code": "confirmed_gross_rub", "header": "确认进度含税（卢布）", "parameter": "invoice_no", "field": "confirmed_gross_rub", "format": "number2"},
            {"code": "contract_name", "header": "合同", "parameter": "invoice_no", "field": "contract_name", "format": "text"},
        ],
        "repeatRegions": [
            {
                "id": "selected_invoice",
                "selection": {"asOfField": "confirm_date", "range": "all", "filters": [{"field": "invoice_no", "op": "eq", "param": "invoice_no"}]},
                "orderBy": [{"field": "seq", "direction": "asc"}],
                "columns": [
                    {"code": "invoice_no", "header": "发票号", "format": "text", "width": 180, "binding": {"kind": "field", "field": "invoice_no"}},
                    {"code": "confirm_date", "header": "确认日期", "format": "date", "width": 110, "binding": {"kind": "field", "field": "confirm_date"}},
                    {"code": "receipt_date", "header": "收款日期", "format": "date", "width": 110, "binding": {"kind": "field", "field": "receipt_date"}},
                    {"code": "confirmed_gross_rub", "header": "确认进度含税（卢布）", "format": "number2", "width": 180, "binding": {"kind": "field", "field": "confirmed_gross_rub"}},
                    {"code": "confirm_rate", "header": "确认汇率", "format": "number2", "width": 100, "binding": {"kind": "field", "field": "confirm_rate_frozen"}},
                    {"code": "gross_cny", "header": "确认含税人民币", "format": "number2", "width": 160, "binding": {"kind": "formula", "expression": "ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)"}},
                    {"code": "eff_received_gross", "header": "实收含税（卢布）", "format": "number2", "width": 170, "binding": {"kind": "field", "field": "eff_received_gross"}},
                    {"code": "contract_name", "header": "合同", "format": "text", "width": 220, "binding": {"kind": "field", "field": "contract_name"}},
                ],
            }
        ],
    }


def build_invoice_month_context() -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "engine": "context",
        "code": INVOICE_MONTH_CODE,
        "name": INVOICE_MONTH_NAME,
        "description": "无需手填特征：报告期间自动筛出当月确认的发票；行内累计仍以项目全量截止期末为基数。",
        "dataset": INVOICE_DATASET_CODE,
        "parameters": [],
        "repeatRegions": [
            {
                "id": "current_month_invoices",
                "selection": {"asOfField": "confirm_date", "range": "currentPeriod", "filters": []},
                "orderBy": [{"field": "seq", "direction": "asc"}],
                "columns": [
                    {"code": "invoice_no", "header": "发票号", "format": "text", "width": 180, "binding": {"kind": "field", "field": "invoice_no"}},
                    {"code": "confirm_date", "header": "确认日期", "format": "date", "width": 120, "binding": {"kind": "field", "field": "confirm_date"}},
                    {"code": "receipt_date", "header": "收款日期", "format": "date", "width": 120, "binding": {"kind": "field", "field": "receipt_date"}},
                    {"code": "confirmed_gross_rub", "header": "确认进度含税（卢布）", "format": "number2", "width": 190, "binding": {"kind": "field", "field": "confirmed_gross_rub"}},
                    {"code": "gross_cny", "header": "确认含税人民币", "format": "number2", "width": 170, "binding": {"kind": "formula", "expression": "ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)"}},
                    {"code": "project_cumulative_confirmed_cny", "header": "截至本票累计确认人民币", "format": "number2", "width": 200, "binding": {"kind": "window", "op": "sum", "expression": "{{gross_cny}}", "orderBy": [{"field": "seq", "direction": "asc"}]}},
                ],
            }
        ],
    }


CONTEXT_TEMPLATES = (
    (INVOICE_CONTEXT_CODE, INVOICE_CONTEXT_NAME, build_invoice_collection_context),
    (INVOICE_LOOKUP_CODE, INVOICE_LOOKUP_NAME, build_invoice_lookup_context),
    (INVOICE_MONTH_CODE, INVOICE_MONTH_NAME, build_invoice_month_context),
)
