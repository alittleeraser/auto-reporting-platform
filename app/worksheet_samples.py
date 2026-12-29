"""表样首版的内置示例：公共变量与“项目月度产值汇总表”。"""

from __future__ import annotations

from typing import Any


PUBLIC_VARIABLE_SEEDS: list[dict[str, str]] = [
    {
        "code": "pub_monthly_output_rate",
        "name": "月度产值完成率（已上报）",
        "description": "跨表复用的公共指标：已上报项目实际完成 ÷ 对应目标。待上报项目不参与分母。",
        "expression": "{{proc_completion_rate}}",
        "format": "percent",
    },
    {
        "code": "pub_monthly_output_gap",
        "name": "月度产值完成差额（已上报）",
        "description": "跨表复用的公共指标：已上报项目实际完成 − 对应目标，正数为超额、负数为缺口。",
        "expression": "{{proc_variance}}",
        "format": "wan",
    },
    {
        "code": "pub_m_bank_end",
        "name": "示范账套银行存款期末余额",
        "description": "凭证余额引用：示例账簿示范账套银行存款（1002 及子科目）截至模板期间的期末借方余额，单位由元换算为万元。",
        "expression": 'BAL("M", "1002", "END_DEBIT") / 10000',
        "format": "wan",
    },
    {
        "code": "pub_m_receivable_ytd_debit",
        "name": "示范账套应收账款本年累计借方",
        "description": "凭证余额引用：示例账簿示范账套应收账款（1122 及子科目）按自然年 1 月至截止月的本年累计借方发生额。",
        "expression": 'BAL("M", "1122", "YTD_DEBIT") / 10000',
        "format": "wan",
    },
]


STYLE_TITLE = {
    "bold": True,
    "fontSize": 22,
    "align": "center",
    "bg": "#eaf3ff",
    "color": "#123c76",
}
STYLE_SUBTITLE = {"fontSize": 11, "align": "center", "bg": "#f7fbff", "color": "#6b819e"}
STYLE_META_LABEL = {"bold": True, "fontSize": 11, "align": "center", "bg": "#f3f7fb", "color": "#536e8c"}
STYLE_META_VALUE = {"bold": True, "fontSize": 12, "align": "center", "bg": "#ffffff", "color": "#1d5fb5"}
STYLE_SECTION = {"bold": True, "fontSize": 13, "align": "left", "bg": "#e8f2ff", "color": "#1a57a8"}
STYLE_COLUMN = {"bold": True, "fontSize": 11, "align": "center", "bg": "#f0f5fb", "color": "#3f5b7c"}
STYLE_LABEL = {"bold": True, "fontSize": 12, "align": "left", "bg": "#f9fbfd", "color": "#3e5878"}
STYLE_DESC = {"fontSize": 10, "align": "left", "color": "#7f91a8"}
STYLE_VALUE_WAN = {"bold": True, "fontSize": 13, "align": "right", "bg": "#f3f9ff", "color": "#155bc7"}
STYLE_VALUE_INT = {"bold": True, "fontSize": 13, "align": "right", "bg": "#f3f9ff", "color": "#155bc7"}
STYLE_VALUE_PUBLIC = {"bold": True, "fontSize": 13, "align": "right", "bg": "#edf5ff", "color": "#0d55b8"}
STYLE_VALUE_LOCAL = {"bold": True, "fontSize": 13, "align": "right", "bg": "#eef9f7", "color": "#0b7268"}
STYLE_FOOTER = {"fontSize": 10, "align": "left", "color": "#8798ad", "bg": "#fbfdff", "italic": True}
STYLE_FORMULA_LABEL = {"bold": True, "fontSize": 10, "align": "right", "bg": "#fff8ec", "color": "#89601c"}
STYLE_FORMULA_VALUE = {"bold": True, "fontSize": 12, "align": "right", "bg": "#fff8ec", "color": "#97600d"}
STYLE_FORMULA_DESC = {"fontSize": 10, "align": "left", "bg": "#fffaf0", "color": "#99825e", "italic": True}


def build_sample_spec() -> dict[str, Any]:
    rows, cols = 20, 8
    widths = [160, 122, 140, 144, 130, 202, 168, 154]
    merges: list[dict[str, int]] = []
    cells: dict[str, dict[str, Any]] = {}

    def merge(r1: int, c1: int, r2: int, c2: int) -> None:
        merges.append({"r1": r1, "c1": c1, "r2": r2, "c2": c2})

    def static(r: int, c: int, value: str, style: dict[str, Any] | None = None) -> None:
        item: dict[str, Any] = {"kind": "static", "value": value}
        if style:
            item["style"] = dict(style)
        cells[f"{r}:{c}"] = item

    def bound(r: int, c: int, variable: str, style: dict[str, Any] | None = None) -> None:
        item: dict[str, Any] = {"kind": "bound", "variable": variable}
        if style:
            item["style"] = dict(style)
        cells[f"{r}:{c}"] = item

    merge(0, 0, 0, 7)
    static(0, 0, "项目月度产值汇总表", STYLE_TITLE)
    merge(1, 0, 1, 7)
    static(1, 0, "经营分析摘要 · 按归属期间现场计算", STYLE_SUBTITLE)

    merge(2, 0, 2, 2)
    static(2, 0, "公式复核：总体目标缺口（目标 − 实际）", STYLE_FORMULA_LABEL)
    merge(2, 3, 2, 4)
    cells["2:3"] = {"kind": "formula", "formula": "D9-D10", "format": "wan", "style": dict(STYLE_FORMULA_VALUE)}
    merge(2, 5, 2, 7)
    static(2, 5, "公式单元格 · =D9-D10 · 引用月度目标与实际完成", STYLE_FORMULA_DESC)

    merge(3, 0, 3, 1)
    static(3, 0, "归属期间", STYLE_META_LABEL)
    merge(3, 2, 3, 3)
    bound(3, 2, "data_period_label", STYLE_META_VALUE)
    merge(3, 4, 3, 5)
    static(3, 4, "金额单位", STYLE_META_LABEL)
    merge(3, 6, 3, 7)
    static(3, 6, "万元", STYLE_META_VALUE)

    merge(5, 0, 5, 7)
    static(5, 0, "一、总体执行情况", STYLE_SECTION)
    merge(6, 0, 6, 2)
    static(6, 0, "指标", STYLE_COLUMN)
    merge(6, 3, 6, 4)
    static(6, 3, "本期值", STYLE_COLUMN)
    merge(6, 5, 6, 7)
    static(6, 5, "口径说明", STYLE_COLUMN)

    first_section = [
        ("合同额合计", "data_contract_total", STYLE_VALUE_WAN, "数据层 · 项目主数据合同额汇总"),
        ("月度目标合计", "data_target_total", STYLE_VALUE_WAN, "数据层 · 本期手工目标当前修订版"),
        ("实际完成合计", "data_actual_total", STYLE_VALUE_WAN, "数据层 · 已接收 Excel 批次，仅汇总已上报项目"),
        ("已上报完成率", "pub_monthly_output_rate", STYLE_VALUE_PUBLIC, "公共变量 · 已上报项目实际完成 ÷ 对应目标"),
        ("完成差额", "pub_monthly_output_gap", STYLE_VALUE_PUBLIC, "公共变量 · 已上报项目实际完成 − 对应目标"),
    ]
    for offset, (label, variable, style, description) in enumerate(first_section):
        r = 7 + offset
        merge(r, 0, r, 2)
        static(r, 0, label, STYLE_LABEL)
        merge(r, 3, r, 4)
        bound(r, 3, variable, style)
        merge(r, 5, r, 7)
        static(r, 5, description, STYLE_DESC)

    merge(13, 0, 13, 7)
    static(13, 0, "二、填表覆盖与目标缺口", STYLE_SECTION)
    second_section = [
        ("项目总数", "data_project_count", STYLE_VALUE_INT, "数据层 · 本期纳入的有效项目数量"),
        ("已上报项目数", "data_reported_count", STYLE_VALUE_INT, "数据层 · 已有实际完成值的项目数量"),
        ("待上报项目数", "proc_pending_count", STYLE_VALUE_INT, "加工层 · 尚无实际完成值的项目数量"),
        ("项目上报覆盖率", "local_report_coverage", STYLE_VALUE_LOCAL, "表内变量 · 已上报项目数 ÷ 项目总数"),
        (
            "总体目标缺口",
            "local_target_gap",
            STYLE_VALUE_LOCAL,
            "表内变量 · 月度目标合计 − 实际完成合计（含待上报目标）",
        ),
    ]
    for offset, (label, variable, style, description) in enumerate(second_section):
        r = 14 + offset
        merge(r, 0, r, 2)
        static(r, 0, label, STYLE_LABEL)
        merge(r, 3, r, 4)
        bound(r, 3, variable, style)
        merge(r, 5, r, 7)
        static(r, 5, description, STYLE_DESC)

    merge(19, 0, 19, 7)
    static(19, 0, "注：待上报项目不按零计入完成率；金额与百分比仅在展示时舍入。", STYLE_FOOTER)

    variables = [
        {
            "code": "local_report_coverage",
            "name": "项目上报覆盖率",
            "description": "已上报项目数 ÷ 项目总数，反映本期实际上报覆盖情况。",
            "expression": "{{data_reported_count}} / {{data_project_count}}",
            "format": "percent",
            "valueType": "number",
        },
        {
            "code": "local_target_gap",
            "name": "总体目标缺口",
            "description": "月度目标合计 − 实际完成合计；包含待上报项目目标，用于观察总体目标敞口。",
            "expression": "{{data_target_total}} - {{data_actual_total}}",
            "format": "wan",
            "valueType": "number",
        },
    ]
    return {
        "schemaVersion": 1,
        "rows": rows,
        "cols": cols,
        "colWidths": widths,
        "merges": merges,
        "variables": variables,
        "cells": cells,
    }
