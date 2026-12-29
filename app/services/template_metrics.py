"""表样可用的基础指标：数据层汇总与加工层结果。

这些指标由一次真实的演示数据集流水线计算，不是写死在界面里的展示数字。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from ..definitions import DATASET_SPEC
from ..engine.errors import EngineError, PipelineFailure
from ..engine.pipeline import execute_pipeline
from ..engine.frames import Frame
from .errors import ServiceError
from .report_builder import period_label
from .runtime import DemoRuntime


FORMATS = [
    {"value": "wan", "label": "万元（两位小数）"},
    {"value": "percent", "label": "百分比（两位小数）"},
    {"value": "integer", "label": "整数"},
    {"value": "number2", "label": "数值（两位小数）"},
    {"value": "text", "label": "文本"},
]
USER_FORMATS = {"wan", "percent", "integer", "number2"}

BASE_METRICS: list[dict[str, Any]] = [
    {
        "code": "data_period_label",
        "name": "本期归属期间",
        "layer": "data",
        "description": "表样参数中选择的期间，按中文年月展示",
        "format": "text",
        "valueType": "text",
        "formula": False,
    },
    {
        "code": "data_project_count",
        "name": "项目总数",
        "layer": "data",
        "description": "本期纳入的有效项目数量",
        "format": "integer",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "data_period_year",
        "name": "报告年度（数值）",
        "layer": "data",
        "description": "表样参数所选报告期间的年份，例如 2026；供跨期/同月公式自动取数使用",
        "format": "integer",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "data_period_month",
        "name": "报告月份（数值）",
        "layer": "data",
        "description": "表样参数所选报告期间的月份 1–12；供计划取当月/下月等公式使用",
        "format": "integer",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "data_period_month_start",
        "name": "报告月月初（YYYY-MM-01）",
        "layer": "data",
        "description": "由报告期间自动计算的当月第一天，供本期归属日期等文字型日期单元格引用",
        "format": "text",
        "valueType": "text",
        "formula": True,
    },
    {
        "code": "data_period_prev_month_start",
        "name": "报告期上月月初（YYYY-MM-01）",
        "layer": "data",
        "description": "由报告期间自动计算的上一自然月第一天，供“报告期上月”归属日期引用",
        "format": "text",
        "valueType": "text",
        "formula": True,
    },
    {
        "code": "data_contract_total",
        "name": "合同额合计",
        "layer": "data",
        "description": "项目主数据中有效项目合同额合计（万元）",
        "format": "wan",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "data_target_total",
        "name": "月度目标合计",
        "layer": "data",
        "description": "手工维护的当前修订版月度目标合计（万元，含待上报项目目标）",
        "format": "wan",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "data_actual_total",
        "name": "实际完成合计",
        "layer": "data",
        "description": "最新已接收 Excel 批次实际完成合计（万元，仅已上报项目）",
        "format": "wan",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "data_reported_count",
        "name": "已上报项目数",
        "layer": "data",
        "description": "已有实际完成值的项目数量",
        "format": "integer",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "proc_completion_rate",
        "name": "已上报完成率",
        "layer": "process",
        "description": "加工层结果：已上报项目实际完成 ÷ 对应目标（比例值）",
        "format": "percent",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "proc_variance",
        "name": "完成差额（已上报口径）",
        "layer": "process",
        "description": "加工层结果：已上报项目实际完成 − 对应目标（万元）",
        "format": "wan",
        "valueType": "number",
        "formula": True,
    },
    {
        "code": "proc_pending_count",
        "name": "待上报项目数",
        "layer": "process",
        "description": "加工层结果：本期尚无实际完成值的项目数量",
        "format": "integer",
        "valueType": "number",
        "formula": True,
    },
]

METRIC_BY_CODE = {item["code"]: item for item in BASE_METRICS}
TEXT_METRICS = {item["code"] for item in BASE_METRICS if item["valueType"] == "text"}
NUMERIC_METRICS = {item["code"] for item in BASE_METRICS if item["valueType"] == "number"}


def catalog() -> dict[str, Any]:
    return {
        "metrics": [dict(item) for item in BASE_METRICS],
        "formats": [dict(item) for item in FORMATS],
    }


def compute_frame(period: str) -> Frame:
    params = {"period": period, "keyword": ""}
    try:
        outcome = execute_pipeline(DATASET_SPEC, params, DemoRuntime())
    except PipelineFailure as failure:
        raise ServiceError(failure.public_message, code=failure.code, status=422) from failure
    except EngineError as exc:
        raise ServiceError(exc.public_message, code=exc.code, status=422) from exc
    return outcome.frame


def compute_base_metrics(period: str) -> dict[str, Any]:
    frame = compute_frame(period)
    rows = frame.rows
    project_count = len(rows)
    contract_total = _sum(rows, "contract_amount_yuan", require_present=False)
    target_total = _sum(rows, "target_amount_yuan", require_present=False)
    actual_total = _sum(rows, "actual_amount_yuan", require_present=False)
    reported_count = sum(1 for row in rows if row.get("actual_amount_yuan") is not None)
    pending_count = project_count - reported_count
    comparable_target = sum(
        (
            Decimal(row["target_amount_yuan"])
            for row in rows
            if row.get("actual_amount_yuan") is not None and row.get("target_amount_yuan") is not None
        ),
        Decimal("0"),
    )
    completion_rate = None
    variance = None
    if reported_count and comparable_target > 0 and actual_total is not None:
        completion_rate = (actual_total / comparable_target).quantize(
            Decimal("0.0000000001"), rounding=ROUND_HALF_UP
        )
        variance = ((actual_total - comparable_target) / Decimal("10000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    values: dict[str, Any] = {
        "data_period_label": period_label(period),
        **period_dimensions(period),
        "data_project_count": Decimal(project_count),
        "data_contract_total": _wan_or_none(contract_total),
        "data_target_total": _wan_or_none(target_total),
        "data_actual_total": _wan_or_none(actual_total) if reported_count else None,
        "data_reported_count": Decimal(reported_count),
        "proc_completion_rate": completion_rate,
        "proc_variance": variance,
        "proc_pending_count": Decimal(pending_count),
    }
    return values


def period_dimensions(period: str) -> dict[str, Any]:
    """报告期间派生维度：年份、月份及当月/上月月初文字，不依赖任何业务数据。"""

    report_year, report_month = int(period[:4]), int(period[5:7])
    prev_year, prev_month = (report_year - 1, 12) if report_month == 1 else (report_year, report_month - 1)
    return {
        "data_period_year": Decimal(report_year), "data_period_month": Decimal(report_month),
        "data_period_month_start": date(report_year, report_month, 1).isoformat(),
        "data_period_prev_month_start": date(prev_year, prev_month, 1).isoformat(),
    }


def format_value(value: Any, fmt: str) -> str:
    if value is None:
        return "—"
    if fmt == "text" or isinstance(value, str):
        return str(value)
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return str(value)
    if not number.is_finite():
        return "—"
    if fmt == "wan":
        amount = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return f"{amount:,.2f}"
    if fmt == "percent":
        percent = (number * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return f"{percent:,.2f}%"
    if fmt == "integer":
        whole = number.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return f"{int(whole):,}"
    if fmt == "number2":
        amount = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return f"{amount:,.2f}"
    return str(value)


def decimal_text(value: Any) -> str | None:
    if value is None or isinstance(value, str):
        return None if value is None else value
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return str(value)
    return format(number, "f")


def _sum(rows: list[dict[str, Any]], key: str, *, require_present: bool = True) -> Decimal | None:
    values = [Decimal(row[key]) for row in rows if row.get(key) is not None]
    return sum(values, Decimal("0")) if values else None


def _wan_or_none(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    # Keep full precision in calculation; display/export formats perform the rounding.
    return value / Decimal("10000")
