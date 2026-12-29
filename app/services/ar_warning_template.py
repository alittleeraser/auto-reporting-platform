"""应收账款预警表表样构建器（数据口径来自源工作簿 Sheet2）。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
import re

from ..config import settings


CODE = "project_ultra_ar_warning"
NAME = "应收账款预警表"
SOURCE = settings.data_dir.parent / "data" / "report_templates" / "ar_warning_source.xlsx"

LABELS = [
    "债务人名称", "项目/合同名称", "合同额（不含税、万元）", "变更后合同总金额（含税、万元）", "项目开工日期", "预计（实际）完工日期",
    "合同约定产值申报条件", "申报产值归属时间（报告期上月）", "本月申报金额", "实际申报时间", "累计申报金额", "申报是否滞后", "申报滞后原因",
    "合同约定产值批复条件", "合同批复周期（天）", "经营部批复产值归属时间（报告期上月）", "经营部本月批复金额（含税）", "经营部累计批复金额（不含税）",
    "经营部累计批复金额（含税）", "财务部批复产值归属时间（报告期上月）", "财务部本月批复金额（含税）", "财务部累计批复金额（不含税）",
    "财务部累计批复金额（含税）", "实际批复时间", "批复是否滞后", "批复滞后原因", "经营数据与财务数据差异原因", "合同约定预收款条件",
    "合同约定预收比例", "实收预收款金额", "实际预收款比例", "合同负债工程款余额", "实际收取比例与合同约定差异", "收取预收款滞后原因",
    "本月开票金额（含税）", "本年开票金额（含税）", "开累已开票金额（含税）", "税率", "合同约定工程款收取条件", "合同约定收款周期（天）",
    "合同约定收款率", "本月已批复产值应收金额（经营部）", "开累已批复产值应收金额（经营部）", "本月已批复产值应收金额（财务部）",
    "开累已批复产值应收金额（财务部）", "本月收款归属时间", "本月收款实际周期（天）", "本月收款金额（资金）", "本月收款金额（票据）",
    "本月已抵扣预收款金额", "本月汇兑损益（含税）", "本月收款合计", "本年累计收款（资金）", "本年累计收款（票据）",
    "本年累计已抵扣预收款金额", "本年累计汇兑损益（含税）", "本年累计收款合计", "开累应收账款净额（应收账款含税−履约保证金）",
    "实际收款率（计量收款比）", "本月收款滞后周期（天）", "开累实际收款率与合同约定收款率差额", "开累实际收款率是否满足合同约定",
    "当月主营业务收入", "本年累计主营业务收入", "开工累计主营业务收入", "截至报告期累计支付款项", "营业收现比（当月）",
    "营业收现比（本年累计）", "营业收现比（开工累计）", "收入计量比", "支大于收情况", "预警级别", "贷款余额",
]

METAS = [("序号", "16"), ("所属分公司", "北海分公司"), ("项目代码", "PXZ000578001492"), ("项目编号", "CNCE7-CO-SCB-EN-2021-030")]


def _excel_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, (int, float)) and 30000 < value < 60000:
        return (date(1899, 12, 30) + timedelta(days=int(value))).strftime("%Y-%m-%d")
    return str(value)


def build_spec() -> dict[str, Any]:
    from openpyxl import load_workbook

    src = load_workbook(SOURCE, data_only=True)["Sheet2"]
    # sheet rows 2..5 are project metadata; E 1..73 are the 73 numbered output items.
    records: list[dict[str, Any]] = []
    for i, (label, default) in enumerate(METAS):
        records.append({"code": f"meta_{i+1}", "label": label, "instruction": "", "default": default, "fill": "可编辑默认值"})
    for n in range(1, 74):
        r = n + 5
        default = src.cell(r, 6).value
        instruction = "" if src.cell(r, 5).value is None else str(src.cell(r, 5).value)
        fill = "" if src.cell(r, 7).value is None else str(src.cell(r, 7).value)
        if default is None:
            default = "0" if "填0" in fill else ""
        if n in {5, 6, 8, 16, 20, 24, 46}:
            default = _excel_date(default)
        elif isinstance(default, float):
            default = ("%f" % default).rstrip("0").rstrip(".")
        else:
            default = str(default)
        records.append({"code": f"item_{n}", "label": LABELS[n - 1], "instruction": instruction, "default": default, "fill": fill, "item": n})

    variables = [
        ("local_ar_confirm_gross_cur_wan", "确认含税人民币（本期，万元）", 'ROUND(COLLECT("确认含税人民币", "本期") / 10000, 2)'),
        ("local_ar_confirm_gross_ytd_wan", "确认含税人民币（本年累计，万元）", 'ROUND(COLLECT("确认含税人民币", "本年累计") / 10000, 2)'),
        ("local_ar_confirm_gross_total_wan", "确认含税人民币（项目开累，万元）", 'ROUND(COLLECT("确认含税人民币", "项目开累") / 10000, 2)'),
        ("local_ar_confirm_net_total_wan", "确认不含税人民币（项目开累，万元）", 'ROUND(COLLECT("确认不含税人民币", "项目开累") / 10000, 2)'),
        ("local_ar_receipt_cash_cur_wan", "实收含税人民币（本期，万元）", 'ROUND(COLLECT("实收含税人民币", "本期") / 10000, 2)'),
        ("local_ar_receipt_cash_ytd_wan", "实收含税人民币（本年累计，万元）", 'ROUND(COLLECT("实收含税人民币", "本年累计") / 10000, 2)'),
        ("local_ar_prepay_deduct_cur_wan", "预付款抵扣人民币（本期，万元）", 'ROUND(COLLECT("预付款抵扣人民币", "本期") / 10000, 2)'),
        ("local_ar_prepay_deduct_ytd_wan", "预付款抵扣人民币（本年累计，万元）", 'ROUND(COLLECT("预付款抵扣人民币", "本年累计") / 10000, 2)'),
        ("local_ar_fx_cur_wan", "汇兑损益含税（本期，取绝对值，万元）", 'ROUND(ABS(COLLECT("汇兑损益含税", "本期")) / 10000, 2)'),
        ("local_ar_fx_ytd_wan", "汇兑损益含税（本年累计，取绝对值，万元）", 'ROUND(ABS(COLLECT("汇兑损益含税", "本年累计")) / 10000, 2)'),
        ("local_ar_net_receivable_total_wan", "开累应收账款含税减履约保证金（万元）", 'ROUND((COLLECT("确认含税人民币", "项目开累") - COLLECT("履约保证金人民币", "项目开累")) / 10000, 2)'),
        ("local_ar_revenue_month_wan", "主营业务收入（当月，万元）", 'ROUND(PL("主营业务收入", "本期") / 10000, 2)'),
        ("local_ar_revenue_ytd_wan", "主营业务收入（本年累计，万元）", 'ROUND(PL("主营业务收入", "本年累计") / 10000, 2)'),
        ("local_ar_revenue_total_wan", "主营业务收入（开工累计，万元）", 'ROUND(PL("主营业务收入", "项目开累") / 10000, 2)'),
    ]
    var_map = {code: name for code, name, _ in variables}
    spec_variables = [{"code": c, "name": n, "description": "", "expression": e, "format": "number2", "valueType": "number"} for c, n, e in variables]

    bound = {
        17: "local_ar_confirm_gross_cur_wan", 21: "local_ar_confirm_gross_cur_wan", 35: "local_ar_confirm_gross_cur_wan",
        36: "local_ar_confirm_gross_ytd_wan", 11: "local_ar_confirm_gross_total_wan", 19: "local_ar_confirm_gross_total_wan",
        23: "local_ar_confirm_gross_total_wan", 37: "local_ar_confirm_gross_total_wan", 18: "local_ar_confirm_net_total_wan", 22: "local_ar_confirm_net_total_wan",
        48: "local_ar_receipt_cash_cur_wan", 53: "local_ar_receipt_cash_ytd_wan", 50: "local_ar_prepay_deduct_cur_wan", 55: "local_ar_prepay_deduct_ytd_wan",
        51: "local_ar_fx_cur_wan", 56: "local_ar_fx_ytd_wan", 58: "local_ar_net_receivable_total_wan", 63: "local_ar_revenue_month_wan",
        64: "local_ar_revenue_ytd_wan", 65: "local_ar_revenue_total_wan",
    }
    def D(n: int) -> str:
        return f"D{n + 7}"
    formulas: dict[int, tuple[str, str]] = {
        9: (D(17), "number2"),
        31: (f"{D(30)}/{D(4)}", "percent"),
        33: (f"{D(31)}-{D(29)}", "percent"),
        42: (f"{D(17)}*{D(41)}", "number2"), 43: (f"{D(19)}*{D(41)}", "number2"),
        44: (f"{D(21)}*{D(41)}", "number2"), 45: (f"{D(23)}*{D(41)}", "number2"),
        52: (f"{D(48)}+{D(49)}+{D(50)}+{D(51)}", "number2"),
        57: (f"{D(53)}+{D(54)}+{D(55)}+{D(56)}", "number2"),
        59: (f"{D(58)}/{D(19)}", "percent"), 60: (f"{D(40)}-{D(47)}", "number2"),
        61: (f"{D(59)}-{D(41)}", "percent"),
        66: (f'{D(58)}+{D(32)}-(BAL("M","1001","END_DEBIT")+BAL("M","1002","END_DEBIT"))/10000-{D(73)}', "number2"),
        67: (f"{D(63)}/{D(52)}", "percent"), 68: (f"{D(57)}/{D(64)}", "percent"),
        69: (f"{D(58)}/{D(65)}", "percent"), 70: (f"{D(18)}/{D(65)}", "percent"),
        71: (f"{D(32)}+{D(58)}-{D(66)}", "number2"),
    }
    # text dates copied from item 8; keep as editable defaults (no date arithmetic in grid formulas).
    for n in (16, 20, 24, 46):
        records[n + 3]["default"] = records[8 + 3]["default"]

    rows_count = 3 + len(records) + 2
    spec: dict[str, Any] = {
        "schemaVersion": 1, "rows": rows_count, "cols": 6, "colWidths": [64, 310, 160, 210, 195, 185],
        "merges": [{"r1": 0, "c1": 0, "r2": 0, "c2": 5}, {"r1": 1, "c1": 0, "r2": 1, "c2": 5}],
        "variables": spec_variables, "publicVersions": {},
        "cells": {
            "0:0": {"kind": "static", "value": "应收账款预警表", "style": {"bold": True, "align": "center", "fontSize": 20, "color": "#ffffff", "bg": "#173f66"}},
            "1:0": {"kind": "static", "value": "按源工作簿 Sheet2 的 73 项填报说明建模；金额单位沿用原表（万元）。黄色为可编辑填报值，绿色为收业主款/损益等模型自动取数，蓝色为表内公式，灰色为可编辑默认内容。", "style": {"align": "left", "fontSize": 10, "color": "#637e9b", "bg": "#f3f7fc"}},
            "2:0": {"kind": "static", "value": "序号", "style": {"bold": True, "align": "center", "color": "#234b72", "bg": "#e6f0fb"}},
            "2:1": {"kind": "static", "value": "填报项目", "style": {"bold": True, "align": "left", "color": "#234b72", "bg": "#e6f0fb"}},
            "2:2": {"kind": "static", "value": "填表说明（原表编号）", "style": {"bold": True, "align": "center", "color": "#234b72", "bg": "#e6f0fb"}},
            "2:3": {"kind": "static", "value": "填报数据", "style": {"bold": True, "align": "right", "color": "#234b72", "bg": "#e6f0fb"}},
            "2:4": {"kind": "static", "value": "模板取值方式", "style": {"bold": True, "align": "left", "color": "#234b72", "bg": "#e6f0fb"}},
            "2:5": {"kind": "static", "value": "Sheet2填写方式", "style": {"bold": True, "align": "left", "color": "#234b72", "bg": "#e6f0fb"}},
        },
    }
    for index, rec in enumerate(records):
        r = 3 + index
        serial = rec.get("item", "—")
        spec["cells"][f"{r}:0"] = {"kind": "static", "value": str(serial), "style": {"align": "center", "fontSize": 10, "color": "#496a8d", "bg": "#f4f8fd"}}
        spec["cells"][f"{r}:1"] = {"kind": "static", "value": rec["label"], "style": {"align": "left", "fontSize": 10, "color": "#244865"}}
        spec["cells"][f"{r}:2"] = {"kind": "static", "value": rec["instruction"], "style": {"align": "center", "fontSize": 9, "color": "#7790a8"}}
        n = rec.get("item")
        if n in bound:
            spec["cells"][f"{r}:3"] = {"kind": "bound", "variable": bound[n], "style": {"align": "right", "fontSize": 10, "color": "#145b3b", "bg": "#def2e5"}}
            mode = "COLLECT/PL 自动取数"
        elif n in formulas:
            expr, fmt = formulas[n]
            spec["cells"][f"{r}:3"] = {"kind": "formula", "formula": expr, "format": fmt, "style": {"align": "right", "fontSize": 10, "color": "#1d5597", "bg": "#e7f1ff"}}
            mode = "表内公式"
        else:
            default = rec["default"]
            fmt = "text"
            if n is not None and re.fullmatch(r"-?\d+(?:\.\d+)?", default or ""):
                fmt = "percent" if n in {29, 41} else "number2"
            elif n == 31:
                fmt = "percent"
            spec["cells"][f"{r}:3"] = {"kind": "input", "format": fmt, "value": default, "style": {"align": "right" if fmt != "text" else "left", "fontSize": 10, "color": "#6b531f", "bg": "#fff7e0"}}
            mode = "可编辑默认值（固定内容）" if rec["fill"] == "固定内容" else "手工填写（预填原表示例）"
        spec["cells"][f"{r}:4"] = {"kind": "static", "value": mode, "style": {"align": "left", "fontSize": 9, "color": "#7390ab"}}
        spec["cells"][f"{r}:5"] = {"kind": "static", "value": rec["fill"] or "原表未注明，可手动填写", "style": {"align": "left", "fontSize": 9, "color": "#8ca0b5"}}
    spec["cells"][f"{rows_count-1}:0"] = {"kind": "static", "value": "说明：蓝色表内公式所引用的同一行黄色/绿色单元格均可追溯；金额自动取数统一由 COLLECT / PL / BAL 计算，随报表期间变化。", "style": {"align": "left", "fontSize": 10, "color": "#637e9b", "bg": "#f3f7fc"}}
    return spec
