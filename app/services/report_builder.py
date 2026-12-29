from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from ..engine.frames import Frame


TONES = {
    "超额完成": "success",
    "正常推进": "primary",
    "需关注": "warning",
    "待上报": "muted",
}


def period_label(period: str) -> str:
    try:
        year, month = period.split("-")
        return f"{year}年{int(month):02d}月"
    except Exception:
        return period


def build_report_result(
    *,
    report: dict[str, Any],
    report_spec: dict[str, Any],
    frame: Frame,
    params: dict[str, Any],
    run_id: str,
    started_at: datetime,
    finished_at: datetime,
    duration_ms: int,
    created_by: str,
) -> dict[str, Any]:
    columns = report_spec["columns"]
    grouped_columns = [column for column in columns if column.get("group")]
    header_rows = _build_header_rows(columns)

    group_field = report_spec.get("group_by")
    groups: "OrderedDict[Any, list[dict[str, Any]]]" = OrderedDict()
    if group_field:
        for row in frame.rows:
            groups.setdefault(row.get(group_field), []).append(row)
    else:
        groups[None] = list(frame.rows)

    rows: list[dict[str, Any]] = []
    sequence = 0
    for group_value, group_rows in groups.items():
        for row in group_rows:
            sequence += 1
            rows.append(
                {
                    "kind": "detail",
                    "group": group_value,
                    "cells": [_format_cell(column, row, sequence) for column in columns],
                }
            )
        if group_field and group_rows:
            subtotal = _format_summary_row(
                columns,
                group_rows,
                f"{report_spec.get('subtotal_label', '小计')}｜{group_value or '未分类'}",
                kind="subtotal",
            )
            subtotal["group"] = group_value
            rows.append(subtotal)

    if frame.rows:
        rows.append(
            _format_summary_row(
                columns, frame.rows, report_spec.get("total_label", "合计"), kind="total"
            )
        )
        totals = _totals(frame.rows, columns)
    else:
        totals = {}

    detail_count = len(frame.rows)
    summary = _summary(report_spec, params, frame, columns, detail_count)
    footer_notes = []
    has_pending = any(row.get("actual_amount_yuan") is None for row in frame.rows)
    if has_pending and detail_count:
        footer_notes.append(
            "实际完成合计仅汇总已上报项目；合计完成率按已上报项目的实际完成 ÷ 对应目标计算，待上报项目不参与完成率汇总。"
        )
    footer_notes.append("金额由元换算为万元并保留两位小数，完成率保留两位小数；计算过程中不提前舍入。")

    return {
        "report": {
            "code": report["code"],
            "version": report["version"],
            "name": report["name"],
            "category": report_spec.get("category", "经营分析"),
            "eyebrow": report_spec.get("eyebrow", ""),
            "description": report_spec.get("description", report.get("description", "")),
            "owner": report.get("owner_name"),
        },
        "params": {
            "period": params.get("period"),
            "period_label": period_label(str(params.get("period", ""))),
            "keyword": params.get("keyword") or "",
        },
        "columns": [
            {
                "key": column["key"],
                "label": column["label"],
                "type": column["type"],
                "width": column.get("width", 120),
                "align": column.get("align", "left"),
            }
            for column in columns
        ],
        "headerRows": header_rows,
        "rows": rows,
        "rowCount": detail_count,
        "summary": summary,
        "meta": {
            "runId": run_id,
            "generatedAt": _iso(finished_at),
            "startedAt": _iso(started_at),
            "durationMs": duration_ms,
            "createdBy": created_by,
            "reportVersion": report["version"],
            "datasetVersion": report.get("dataset_version"),
            "mode": "on_demand",
        },
        "lineage": frame.lineage,
        "footerNotes": footer_notes,
    }


def _build_header_rows(columns: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    top: list[dict[str, Any]] = []
    second: list[dict[str, Any]] = []
    index = 0
    while index < len(columns):
        column = columns[index]
        group = column.get("group")
        if group:
            end = index
            while end < len(columns) and columns[end].get("group") == group:
                end += 1
            span = end - index
            top.append({"label": group, "colSpan": span, "rowSpan": 1, "kind": "group"})
            for leaf in columns[index:end]:
                second.append(
                    {
                        "label": leaf["label"],
                        "colSpan": 1,
                        "rowSpan": 1,
                        "kind": "leaf",
                        "align": leaf.get("align", "left"),
                    }
                )
            index = end
        else:
            top.append(
                {
                    "label": column["label"],
                    "colSpan": 1,
                    "rowSpan": 2,
                    "kind": "single",
                    "align": column.get("align", "left"),
                }
            )
            index += 1
    return [top, second]


def _format_cell(column: dict[str, Any], row: dict[str, Any], sequence: int) -> dict[str, Any]:
    key, kind = column["key"], column["type"]
    value = sequence if kind == "index" else row.get(key)
    if kind == "index":
        return {"text": str(value)}
    if kind == "tag":
        text = str(value) if value is not None else "—"
        return {"text": text, "tone": TONES.get(text, "muted")}
    if kind == "wan":
        return {"text": _format_wan(value)}
    if kind == "percent":
        return {"text": _format_percent(value)}
    if value is None or value == "":
        return {"text": "—"}
    return {"text": str(value)}


def _format_summary_row(
    columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    label: str,
    *,
    kind: str = "subtotal",
) -> dict[str, Any]:
    aggregate_start = next(
        (index for index, column in enumerate(columns) if column.get("total")), len(columns)
    )
    label_span = aggregate_start
    cells: list[dict[str, Any]] = [{"text": label, "colSpan": label_span}]
    for column in columns[aggregate_start:]:
        total_kind = column.get("total")
        if total_kind == "sum":
            value = _sum_values(rows, column["key"])
            text = _format_wan(value)
        elif total_kind == "ratio":
            numerator_key, denominator_key = column.get("ratio_of", [None, None])
            numerator = _sum_values(rows, numerator_key, require_other=denominator_key)
            denominator = _sum_values(rows, denominator_key, require_other=numerator_key)
            ratio = None
            if numerator is not None and denominator not in (None, Decimal("0")):
                ratio = numerator / denominator
            text = _format_percent(ratio)
        else:
            text = "—"
        cells.append({"text": text, "tone": "summary"})
    return {"kind": kind, "cells": cells}


def _totals(rows: list[dict[str, Any]], columns: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for column in columns:
        if column.get("total") == "sum":
            result[column["key"]] = _sum_values(rows, column["key"])
    return result


def _sum_values(
    rows: list[dict[str, Any]], key: str | None, *, require_other: str | None = None
) -> Decimal | None:
    if not key:
        return None
    values: list[Decimal] = []
    for row in rows:
        value = row.get(key)
        if require_other is not None and row.get(require_other) is None:
            continue
        if value is not None:
            values.append(Decimal(value))
    return sum(values, Decimal("0")) if values else None


def _format_wan(value: Any) -> str:
    if value is None:
        return "—"
    amount = (Decimal(value) / Decimal("10000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{amount:,.2f}"


def _format_percent(value: Any) -> str:
    if value is None:
        return "—"
    percent = (Decimal(value) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{percent:,.2f}%"


def _summary(
    report_spec: dict[str, Any],
    params: dict[str, Any],
    frame: Frame,
    columns: list[dict[str, Any]],
    count: int,
) -> list[dict[str, str]]:
    if count == 0:
        return [
            {"label": "统计期间", "value": period_label(str(params.get("period", "")))},
            {"label": "纳入项目", "value": "0 个"},
            {"label": "月度目标", "value": "—"},
            {"label": "实际完成", "value": "—"},
            {"label": "已上报完成率", "value": "—"},
        ]

    def sum_for(key: str) -> Decimal | None:
        values = [Decimal(row[key]) for row in frame.rows if row.get(key) is not None]
        return sum(values, Decimal("0")) if values else None

    target = sum_for("target_amount_yuan")
    actual = sum_for("actual_amount_yuan")
    comparable_target = sum(
        (Decimal(row["target_amount_yuan"]) for row in frame.rows
         if row.get("actual_amount_yuan") is not None and row.get("target_amount_yuan") is not None),
        Decimal("0"),
    )
    rate = actual / comparable_target if actual is not None and comparable_target else None
    return [
        {"label": "统计期间", "value": period_label(str(params.get("period", "")))},
        {"label": "纳入项目", "value": f"{count} 个"},
        {"label": "月度目标", "value": f"{_format_wan(target)} 万元" if target is not None else "—"},
        {"label": "实际完成", "value": f"{_format_wan(actual)} 万元" if actual is not None else "—"},
        {"label": "已上报完成率", "value": _format_percent(rate)},
    ]


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
