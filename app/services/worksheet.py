"""固定网格表样：规范化、变量求值、草稿、发布与正式结果。"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .. import db
from ..engine.errors import EngineError
from .cell_formula import (
    CellFormula,
    CellFormulaError,
    cell_address,
    evaluate_cell_formula,
    parse_cell_formula,
)
from .errors import ConflictError, NotFoundError, ServiceError
from .formula import MAX_EXPRESSION_LENGTH, FormulaError, evaluate_expression, expression_references, validate_expression
from .input_schema import input_cell_keys, input_schema_key
from .numeric import parse_decimal
from .ledger import LedgerRuntime
from .funding import FundingRuntime
from .profit import ProfitRuntime
from .owner_collection_runtime import OwnerCollectionRuntime
from .manual import PERIOD_RE, list_periods
from .manual_inputs import _resolve_value_period as resolve_manual_value_period
from .public_variables import PUBLIC_CODE_RE, get_public_defs
from .dataset_queries import evaluate_query, normalize_queries
from .report_builder import period_label
from .template_metrics import (
    FORMATS,
    METRIC_BY_CODE,
    NUMERIC_METRICS,
    TEXT_METRICS,
    USER_FORMATS,
    catalog,
    compute_base_metrics,
    decimal_text,
    format_value,
)


logger = logging.getLogger("hengbao.worksheet")
LOCAL_CODE_RE = re.compile(r"^local_[a-z0-9_]{2,64}$")
CELL_KEY_RE = re.compile(r"^(\d+):(\d+)$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# 申报表存在横向22列的法定表样，宽度上限从16提升到32；高度仍为100行。
MAX_ROWS, MAX_COLS = 100, 32
MAX_LOCALS = 120
MAX_MERGES = 100
MAX_CELLS = 600
MAX_STATIC_LENGTH = 2000
MAX_INPUT_LENGTH = 64
MAX_TEXT_TEMPLATE_PARTS = 80
MAX_TEXT_TEMPLATE_LENGTH = 8000
TEXT_TEMPLATE_FORMATS = {"number2", "percent", "integer", "text"}
MAX_LOCAL_NAME = 80


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _checksum(spec: dict[str, Any]) -> str:
    raw = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _bad(message: str, code: str = "TEMPLATE_INVALID", details: Any = None) -> ServiceError:
    return ServiceError(message, code=code, status=422, details=details)


def _normalize_input_text(raw: Any, label: str = "手填值") -> str:
    if isinstance(raw, bool) or raw is None:
        raise _bad(f"{label}必须是数字。", "TEMPLATE_INPUT_INVALID")
    text = str(raw).strip().replace(",", "").replace("，", "")
    if not text:
        raise _bad(f"{label}不能为空。", "TEMPLATE_INPUT_INVALID")
    if len(text) > MAX_INPUT_LENGTH:
        raise _bad(f"{label}过长，最多 {MAX_INPUT_LENGTH} 个字符。", "TEMPLATE_INPUT_INVALID")
    try:
        number = parse_decimal(text)
        return format(number, "f")
    except ValueError as exc:
        raise _bad(f"{label}应为有效且量级合理的数字（{exc}）。", "TEMPLATE_INPUT_INVALID") from exc


def _integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _bad(f"{name} 必须是整数。")
    return value


def _normalize_style(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise _bad("单元格样式格式不正确。")
    result: dict[str, Any] = {}
    for key in ("bold", "italic", "underline"):
        if key in raw and raw[key] is not None:
            if not isinstance(raw[key], bool):
                raise _bad("单元格样式中的布尔属性不正确。")
            if raw[key]:
                result[key] = True
    if raw.get("align"):
        if raw["align"] not in {"left", "center", "right"}:
            raise _bad("单元格对齐方式只支持左、中、右。")
        result["align"] = raw["align"]
    if raw.get("valign"):
        if raw["valign"] not in {"top", "middle", "bottom"}:
            raise _bad("单元格垂直对齐方式不正确。")
        result["valign"] = raw["valign"]
    if raw.get("fontSize") is not None:
        size = _integer(raw["fontSize"], "字号")
        if not 9 <= size <= 32:
            raise _bad("字号需在 9–32 之间。")
        result["fontSize"] = size
    for key in ("color", "bg"):
        if raw.get(key):
            text = str(raw[key]).strip()
            if not HEX_RE.match(text):
                raise _bad("单元格颜色需使用 #RRGGBB 格式。")
            result[key] = text.lower()
    if raw.get("borderColor"):
        text = str(raw["borderColor"]).strip()
        if not HEX_RE.match(text):
            raise _bad("边框颜色需使用 #RRGGBB 格式。")
        result["borderColor"] = text.lower()
    if raw.get("borders") is not None:
        if not isinstance(raw["borders"], dict):
            raise _bad("单元格边框格式不正确。")
        allowed_borders = {"none", "thin", "medium", "thick", "dashed", "dotted", "double"}
        borders: dict[str, str] = {}
        for side in ("top", "right", "bottom", "left"):
            value = raw["borders"].get(side)
            if value is None:
                continue
            if value not in allowed_borders:
                raise _bad("单元格边框线型只支持 none、thin、medium、thick、dashed、dotted、double。")
            borders[side] = value
        if borders:
            result["borders"] = borders
    return result


def _normalize_merges(raw: Any, rows: int, cols: int) -> tuple[list[dict[str, int]], set[tuple[int, int]]]:
    if raw is None:
        return [], set()
    if not isinstance(raw, list) or len(raw) > MAX_MERGES:
        raise _bad("合并区域数量或格式不正确。")
    occupied: set[tuple[int, int]] = set()
    hidden: set[tuple[int, int]] = set()
    result: list[dict[str, int]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise _bad("合并区域格式不正确。")
        r1 = _integer(item.get("r1"), "合并起始行")
        c1 = _integer(item.get("c1"), "合并起始列")
        r2 = _integer(item.get("r2"), "合并结束行")
        c2 = _integer(item.get("c2"), "合并结束列")
        if not (0 <= r1 <= r2 < rows and 0 <= c1 <= c2 < cols):
            raise _bad("合并区域超出了表样网格范围。")
        if r1 == r2 and c1 == c2:
            raise _bad("一个单元格不需要合并。")
        covered = {(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)}
        if occupied & covered:
            raise _bad("存在相互重叠的合并区域，请先取消原合并。")
        occupied |= covered
        hidden |= covered - {(r1, c1)}
        result.append({"r1": r1, "c1": c1, "r2": r2, "c2": c2})
    return result, hidden


def _validate_cycle(graph: dict[str, set[str]], label: str) -> None:
    visiting: list[str] = []
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visited:
            return
        if node in visiting:
            start = visiting.index(node)
            cycle = " → ".join(visiting[start:] + [node])
            raise ServiceError(f"{label}存在循环依赖：{cycle}", code="FORMULA_CYCLE", status=422)
        visiting.append(node)
        for dependency in sorted(graph.get(node, set())):
            if dependency in graph:
                visit(dependency)
        visiting.pop()
        visited.add(node)

    for node in sorted(graph):
        visit(node)


def _normalize_local_variables(raw: Any, public_codes: set[str]) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_LOCALS:
        raise _bad("表内变量列表格式不正确或数量过多。")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise _bad("表内变量格式不正确。")
        code = str(item.get("code") or "").strip()
        if not LOCAL_CODE_RE.match(code):
            raise _bad(f"第 {index} 个表内变量的编码不合法，应以 local_ 开头并使用小写字母、数字、下划线。")
        if code in seen or code in public_codes or code in NUMERIC_METRICS:
            raise _bad(f"变量编码重复或与平台指标冲突：{code}")
        seen.add(code)
        name = str(item.get("name") or "").strip()
        if not name or len(name) > MAX_LOCAL_NAME:
            raise _bad(f"表内变量名称不能为空且不能超过 {MAX_LOCAL_NAME} 个字符。")
        description = str(item.get("description") or "").strip()
        if len(description) > 300:
            raise _bad(f"表内变量「{name}」的说明不能超过 300 个字符。")
        fmt = str(item.get("format") or "number2").strip()
        if fmt not in USER_FORMATS:
            raise _bad(f"表内变量「{name}」使用了不支持的展示格式。")
        expression = str(item.get("expression") or "").strip()
        if not expression:
            raise _bad(f"表内变量「{name}」缺少表达式。")
        result.append(
            {
                "code": code,
                "name": name,
                "description": description,
                "expression": expression,
                "format": fmt,
                "valueType": "number",
            }
        )
    local_codes = {item["code"] for item in result}
    graph: dict[str, set[str]] = {}
    for item in result:
        allowed = NUMERIC_METRICS | public_codes | (local_codes - {item["code"]})
        try:
            refs = validate_expression(item["expression"], allowed)
        except FormulaError as exc:
            raise _bad(f"表内变量「{item['name']}」：{exc.message}", exc.code)
        graph[item["code"]] = refs & local_codes
    _validate_cycle(graph, "表内变量")
    return result


def normalize_spec(spec: Any, public_defs: dict[str, dict[str, Any]] | set[str], *, user: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise _bad("表样定义必须是一个对象。")
    public_map = public_defs if isinstance(public_defs, dict) else {}
    public_codes = set(public_defs)
    rows = _integer(spec.get("rows"), "行数")
    cols = _integer(spec.get("cols"), "列数")
    if not (1 <= rows <= MAX_ROWS and 1 <= cols <= MAX_COLS):
        raise _bad(f"表样网格需在 1–{MAX_ROWS} 行、1–{MAX_COLS} 列范围内。")
    raw_widths = spec.get("colWidths")
    if raw_widths is None:
        widths = [128] * cols
    else:
        if not isinstance(raw_widths, list) or len(raw_widths) != cols:
            raise _bad("列宽设置必须与列数一致。")
        widths = []
        for width in raw_widths:
            value = _integer(width, "列宽")
            if not 60 <= value <= 320:
                raise _bad("列宽需在 60–320 像素之间。")
            widths.append(value)
    merges, covered = _normalize_merges(spec.get("merges"), rows, cols)
    dataset_queries = normalize_queries(spec.get("datasetQueries"), user=user)
    variables = _normalize_local_variables(spec.get("variables"), public_codes)
    local_codes = {item["code"] for item in variables}
    bindable = set(METRIC_BY_CODE) | set(public_codes) | local_codes
    raw_cells = spec.get("cells", {})
    if not isinstance(raw_cells, dict) or len(raw_cells) > MAX_CELLS:
        raise _bad("单元格集合格式不正确或数量过多。")
    cells: dict[str, dict[str, Any]] = {}
    parsed_formulas: dict[str, CellFormula] = {}
    for key, raw_cell in raw_cells.items():
        match = CELL_KEY_RE.match(str(key))
        if not match:
            raise _bad(f"单元格地址不正确：{key}")
        r, c = int(match.group(1)), int(match.group(2))
        if not (0 <= r < rows and 0 <= c < cols):
            raise _bad(f"单元格 {key} 超出了当前网格范围。")
        if (r, c) in covered:
            # 被合并覆盖的从属单元格不保存内容，避免出现看不见的隐藏值。
            continue
        if not isinstance(raw_cell, dict):
            raise _bad(f"单元格 {key} 格式不正确。")
        kind = raw_cell.get("kind")
        style = _normalize_style(raw_cell.get("style"))
        if kind == "static":
            raw_value = raw_cell.get("value", "")
            value = "" if raw_value is None else str(raw_value)
            if len(value) > MAX_STATIC_LENGTH:
                raise _bad(f"固定单元格 {key} 的内容不能超过 {MAX_STATIC_LENGTH} 个字符。")
            if not value and not style:
                continue
            item: dict[str, Any] = {"kind": "static", "value": value}
            if style:
                item["style"] = style
            cells[f"{r}:{c}"] = item
        elif kind == "bound":
            variable = str(raw_cell.get("variable") or "").strip()
            if not variable or variable not in bindable:
                raise _bad(f"绑定单元格 {key} 引用了不存在或尚未选择的变量。", "TEMPLATE_BINDING_INVALID")
            # 统一单元格模型：引用变量就是零则公式。旧 bound 定义在此无损迁移为 formula。
            if variable in METRIC_BY_CODE:
                fmt = str(METRIC_BY_CODE[variable].get("format") or "number2")
            elif variable in local_codes:
                fmt = str(next(v["format"] for v in variables if v["code"] == variable))
            else:
                fmt = str((public_map.get(variable) or {}).get("format") or "number2")
            if fmt not in USER_FORMATS | {"text"}:
                fmt = "number2"
            expression = "{{" + variable + "}}"
            try:
                parsed = parse_cell_formula(expression, rows, cols)
            except CellFormulaError as exc:
                raise _bad(f"公式单元格 {cell_address(r, c)}：{exc.message}", exc.code) from exc
            item = {"kind": "formula", "formula": parsed.text, "format": fmt}
            if style:
                item["style"] = style
            cells[f"{r}:{c}"] = item
            parsed_formulas[f"{r}:{c}"] = parsed
        elif kind == "formula":
            try:
                parsed = parse_cell_formula(str(raw_cell.get("formula") or ""), rows, cols)
            except CellFormulaError as exc:
                raise _bad(f"公式单元格 {cell_address(r, c)}：{exc.message}", exc.code) from exc
            unknown_variables = set(parsed.variables) - bindable
            if unknown_variables:
                raise _bad(f"公式单元格 {cell_address(r, c)} 引用了不存在或尚未选择的变量：{'、'.join(sorted(unknown_variables))}。", "TEMPLATE_BINDING_INVALID")
            fmt = str(raw_cell.get("format") or "number2").strip()
            if fmt not in USER_FORMATS | {"text"}:
                raise _bad(f"公式单元格 {cell_address(r, c)} 使用了不支持的展示格式。")
            item = {"kind": "formula", "formula": parsed.text, "format": fmt}
            if style:
                item["style"] = style
            cells[f"{r}:{c}"] = item
            parsed_formulas[f"{r}:{c}"] = parsed
        elif kind == "input":
            fmt = str(raw_cell.get("format") or "number2").strip()
            if fmt not in USER_FORMATS | {"text"}:
                raise _bad(f"手填单元格 {cell_address(r, c)} 使用了不支持的展示格式。")
            item = {"kind": "input", "format": fmt}
            default = raw_cell.get("value")
            if default is not None and str(default).strip() != "":
                if fmt == "text":
                    text = str(default).strip()
                    if len(text) > 500:
                        raise _bad(f"手填单元格 {key} 的文本默认值不能超过 500 个字符。")
                    item["value"] = text
                else:
                    item["value"] = _normalize_input_text(default, f"手填单元格 {key} 的默认值")
            if style:
                item["style"] = style
            cells[f"{r}:{c}"] = item
        elif kind == "textTemplate":
            raw_parts = raw_cell.get("parts")
            if not isinstance(raw_parts, list) or not raw_parts or len(raw_parts) > MAX_TEXT_TEMPLATE_PARTS:
                raise _bad(f"动态文字单元格 {key} 需要 1–{MAX_TEXT_TEMPLATE_PARTS} 个文字/数值段。", "TEXT_TEMPLATE_INVALID")
            parts: list[dict[str, Any]] = []
            literal_length = 0
            for index, raw_part in enumerate(raw_parts, start=1):
                if not isinstance(raw_part, dict):
                    raise _bad(f"动态文字单元格 {key} 第 {index} 段格式不正确。", "TEXT_TEMPLATE_INVALID")
                part_type = raw_part.get("type")
                if part_type == "text":
                    text = raw_part.get("text")
                    if not isinstance(text, str):
                        raise _bad(f"动态文字单元格 {key} 第 {index} 段应为文字。", "TEXT_TEMPLATE_INVALID")
                    literal_length += len(text)
                    if len(text) > MAX_TEXT_TEMPLATE_LENGTH:
                        raise _bad(f"动态文字单元格 {key} 的单段文字过长。", "TEXT_TEMPLATE_INVALID")
                    if text:
                        parts.append({"type": "text", "text": text})
                elif part_type == "value":
                    expression = str(raw_part.get("expression") or "").strip()
                    if not expression:
                        raise _bad(f"动态文字单元格 {key} 第 {index} 段缺少数值表达式。", "TEXT_TEMPLATE_INVALID")
                    if len(expression) > MAX_EXPRESSION_LENGTH:
                        raise _bad(f"动态文字单元格 {key} 第 {index} 段表达式过长。", "TEXT_TEMPLATE_EXPRESSION_INVALID")
                    try:
                        validate_expression(
                            expression,
                            set(NUMERIC_METRICS) | set(public_codes) | local_codes,
                        )
                    except FormulaError as exc:
                        raise _bad(f"动态文字单元格 {key} 第 {index} 段表达式有误：{exc.message}", "TEXT_TEMPLATE_EXPRESSION_INVALID") from exc
                    fmt = str(raw_part.get("format") or "number2").strip()
                    if fmt not in TEXT_TEMPLATE_FORMATS:
                        raise _bad(f"动态文字单元格 {key} 第 {index} 段使用了不支持的数值格式。", "TEXT_TEMPLATE_INVALID")
                    parts.append({"type": "value", "expression": expression, "format": fmt})
                else:
                    raise _bad(f"动态文字单元格 {key} 第 {index} 段的类型只能是文字或数值。", "TEXT_TEMPLATE_INVALID")
            if literal_length > MAX_TEXT_TEMPLATE_LENGTH:
                raise _bad(f"动态文字单元格 {key} 的固定文字合计不能超过 {MAX_TEXT_TEMPLATE_LENGTH} 个字符。", "TEXT_TEMPLATE_INVALID")
            if not parts:
                raise _bad(f"动态文字单元格 {key} 至少需要一段文字或数值。", "TEXT_TEMPLATE_INVALID")
            item = {"kind": "textTemplate", "parts": parts}
            if style:
                item["style"] = style
            cells[f"{r}:{c}"] = item
        else:
            raise _bad(f"单元格 {key} 的类型只支持固定内容（static）、手填输入（input）、公式（formula，含变量引用）或动态文字（textTemplate）。")
    if parsed_formulas:
        anchors: dict[tuple[int, int], tuple[int, int]] = {}
        for merge in merges:
            for rr in range(merge["r1"], merge["r2"] + 1):
                for cc in range(merge["c1"], merge["c2"] + 1):
                    anchors[(rr, cc)] = (merge["r1"], merge["c1"])
        formula_coords = {tuple(int(part) for part in key.split(":")) for key in parsed_formulas}
        graph: dict[str, set[str]] = {}
        for key, parsed in parsed_formulas.items():
            r, c = (int(part) for part in key.split(":"))
            dependencies: set[str] = set()
            for rr, cc in parsed.refs:
                target = anchors.get((rr, cc), (rr, cc))
                if target in formula_coords:
                    dependencies.add(cell_address(*target))
            graph[cell_address(r, c)] = dependencies
        _validate_cycle(graph, "公式单元格")
    return {
        "schemaVersion": 1,
        "rows": rows,
        "cols": cols,
        "colWidths": widths,
        "merges": merges,
        "variables": variables,
        "datasetQueries": dataset_queries,
        "cells": cells,
    }


def _scope_label(scope: str) -> str:
    return {
        "data": "数据层指标",
        "process": "加工层指标",
        "local": "表内变量",
        "public": "公共变量",
    }.get(scope, scope)


def _evaluate_spec(
    spec: dict[str, Any],
    period: str,
    public_defs: dict[str, dict[str, Any]],
    input_values: dict[str, str] | None = None,
    workspace_id: int | None = None,
    *,
    user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        base_values = compute_base_metrics(period)
    except ServiceError:
        raise
    except EngineError as exc:
        raise ServiceError(exc.public_message, code=exc.code, status=422) from exc
    numeric_base = {code: base_values.get(code) for code in NUMERIC_METRICS}
    provided_inputs = dict(input_values or {})
    input_sources: dict[tuple[int, int], str] = {}
    ledger_runtime: LedgerRuntime | None = None

    def balance_resolver(book: str, account: str, metric: str, options: dict[str, Any]) -> Any:
        nonlocal ledger_runtime
        if ledger_runtime is None:
            ledger_runtime = LedgerRuntime(period)
        return ledger_runtime.resolve(book, account, metric, options)

    project_input_cache: dict[tuple[str, str], Any] = {}
    project_input_missing: list[str] = []

    def input_resolver(table_code: str, field_code: str) -> Any:
        cache_key = (table_code, field_code)
        if cache_key in project_input_cache:
            return project_input_cache[cache_key]
        if workspace_id is None:
            raise ServiceError("当前表样尚未归属项目工作区，不能引用项目输入。", code="PROJECT_INPUT_NOT_FOUND", status=422)
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT t.id,t.carry_forward,f.id FROM dbo.project_input_table t "
                "INNER JOIN dbo.project_input_field f ON f.table_id=t.id "
                "WHERE t.workspace_id=? AND t.code=? AND f.code=?",
                int(workspace_id), table_code, field_code,
            )
            row = cur.fetchone()
            if row is None:
                raise ServiceError(
                    f"项目输入不存在：{table_code}.{field_code}（工作区 {workspace_id}）。",
                    code="PROJECT_INPUT_NOT_FOUND", status=422,
                )
            table_id, carry_forward, field_id = int(row[0]), bool(row[1]), int(row[2])
            source_period = period
            cur.execute("SELECT TOP (1) v.period FROM dbo.project_input_value v INNER JOIN dbo.project_input_field f ON f.id=v.field_id WHERE f.table_id=? AND v.period=? AND LTRIM(RTRIM(v.value))<>''", table_id, period)
            if cur.fetchone() is None and carry_forward:
                cur.execute("SELECT MAX(v.period) FROM dbo.project_input_value v INNER JOIN dbo.project_input_field f ON f.id=v.field_id WHERE f.table_id=? AND v.period<? AND LTRIM(RTRIM(v.value))<>''", table_id, period)
                previous = cur.fetchone()[0]
                if previous:
                    source_period = str(previous).strip()
            cur.execute("SELECT value FROM dbo.project_input_value WHERE field_id=? AND period=?", field_id, source_period)
            value_row = cur.fetchone()
        if value_row is None or value_row[0] is None or str(value_row[0]).strip() == "":
            project_input_missing.append(f"{table_code}.{field_code}")
            project_input_cache[cache_key] = None
            return None
        value = Decimal(str(value_row[0]))
        project_input_cache[cache_key] = value
        return value

    funding_runtime: FundingRuntime | None = None

    def funding_resolver(metric: str, kind: str) -> Any:
        nonlocal funding_runtime
        if funding_runtime is None:
            funding_runtime = FundingRuntime(period)
        return funding_runtime.resolve(metric, kind)

    profit_runtime: ProfitRuntime | None = None

    def profit_resolver(book: str, metric: str, scope: str, currency: str | None = None) -> Any:
        nonlocal profit_runtime
        if profit_runtime is None:
            profit_runtime = ProfitRuntime(period)
        return profit_runtime.resolve(book, metric, scope, currency)

    collection_runtime: OwnerCollectionRuntime | None = None

    def collection_resolver(metric: str, scope: str) -> Any:
        nonlocal collection_runtime
        if collection_runtime is None:
            collection_runtime = OwnerCollectionRuntime(period)
        return collection_runtime.resolve(metric, scope)

    manual_cache: dict[tuple[str, str, str], Any] = {}

    def manual_resolver(table_code: str, row_code: str, column_code: str) -> Any:
        # 月度矩阵便捷引用：@month=报告月，@month+1=下月，@month-1=上月；跨年越界返回0。
        if column_code.startswith("@month"):
            try:
                offset = int(column_code[6:] or "0")
            except ValueError:
                offset = 0
            target_month = int(period[5:7]) + offset
            if not 1 <= target_month <= 12:
                return Decimal("0")
            column_code = f"m{target_month:02d}"
        key = (table_code, row_code, column_code)
        if key in manual_cache:
            return manual_cache[key]
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute("SELECT id,columns_json,carry_forward FROM dbo.manual_input_template WHERE code=? AND (builtin=0 OR code=?)", table_code, table_code)
            template_row = cur.fetchone()
            if template_row is None:
                raise ServiceError(f"全局手工录入表不存在：{table_code}", code="MANUAL_INPUT_NOT_FOUND", status=422)
            if not column_code:
                import json as _json
                cols = _json.loads(template_row[1] or "[]")
                if len(cols) == 1:
                    column_code = cols[0].get("code") or "value"
            source_period, _inherited_from, _period_stored = resolve_manual_value_period(cur, int(template_row[0]), period, bool(template_row[2]))
            cur.execute(
                "SELECT value FROM dbo.manual_input_value WHERE template_id=? AND period=? AND row_code=? AND col_code=?",
                template_row[0], source_period, row_code, column_code,
            )
            row = cur.fetchone()
        if row is None or row[0] in (None, ""):
            value = None
        else:
            try:
                value = Decimal(str(row[0]))
            except InvalidOperation as exc:
                raise ServiceError(f"全局手工录入表 {table_code}.{row_code}.{column_code} 的值不是有效数字，请修正录入值。", code="MANUAL_INPUT_VALUE_INVALID", status=422) from exc
        manual_cache[key] = value
        return value

    query_defs = {str(q["code"]): q for q in (spec.get("datasetQueries") or [])}
    dataset_query_cache: dict[str, Any] = {}

    def dataset_resolver(query_code: str) -> Any:
        query = query_defs.get(query_code)
        if query is None:
            raise FormulaError(f"当前表样不存在具名数据集查询：{query_code}。请使用取数向导重新选择。", "DATASET_QUERY_NOT_FOUND")
        if query_code not in dataset_query_cache:
            dataset_query_cache[query_code] = evaluate_query(query, period, user=user)
        return dataset_query_cache[query_code]

    public_values: dict[str, Any] = {}
    public_resolving: set[str] = set()
    used_public: set[str] = set()

    def resolve_public(code: str) -> Any:
        if code in public_values:
            used_public.add(code)
            return public_values[code]
        definition = public_defs.get(code)
        if definition is None:
            raise ServiceError(f"公共变量不存在或版本缺失：{code}", code="PUBLIC_VARIABLE_NOT_FOUND", status=422)
        used_public.add(code)
        if code in public_resolving:
            raise ServiceError(f"公共变量存在循环依赖：{code}", code="FORMULA_CYCLE", status=422)
        public_resolving.add(code)
        try:
            refs = expression_references(definition["expression"])
            values: dict[str, Any] = {}
            for ref in refs:
                if ref in NUMERIC_METRICS:
                    values[ref] = numeric_base.get(ref)
                elif ref in public_defs:
                    values[ref] = resolve_public(ref)
                else:
                    raise FormulaError(f"引用了不可用的变量：{ref}", "FORMULA_REFERENCE_UNAVAILABLE")
            value = evaluate_expression(definition["expression"], values, set(refs), balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver)
        except FormulaError as exc:
            raise ServiceError(
                f"公共变量「{definition['name']}」计算失败：{exc.message}",
                code="TEMPLATE_EVALUATION_FAILED",
                status=422,
            ) from exc
        finally:
            public_resolving.discard(code)
        public_values[code] = value
        return value

    local_defs = {item["code"]: item for item in spec.get("variables", [])}
    local_values: dict[str, Any] = {}
    local_resolving: set[str] = set()

    def resolve_local(code: str) -> Any:
        if code in local_values:
            return local_values[code]
        definition = local_defs.get(code)
        if definition is None:
            raise ServiceError(f"表内变量不存在：{code}", code="LOCAL_VARIABLE_NOT_FOUND", status=422)
        if code in local_resolving:
            raise ServiceError(f"表内变量存在循环依赖：{code}", code="FORMULA_CYCLE", status=422)
        local_resolving.add(code)
        try:
            refs = expression_references(definition["expression"])
            values: dict[str, Any] = {}
            for ref in refs:
                if ref in NUMERIC_METRICS:
                    values[ref] = numeric_base.get(ref)
                elif ref in public_defs:
                    values[ref] = resolve_public(ref)
                elif ref in local_defs:
                    values[ref] = resolve_local(ref)
                else:
                    raise FormulaError(f"引用了不可用的变量：{ref}", "FORMULA_REFERENCE_UNAVAILABLE")
            value = evaluate_expression(definition["expression"], values, set(refs), balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        except FormulaError as exc:
            raise ServiceError(
                f"表内变量「{definition['name']}」计算失败：{exc.message}",
                code="TEMPLATE_EVALUATION_FAILED",
                status=422,
            ) from exc
        finally:
            local_resolving.discard(code)
        local_values[code] = value
        return value

    for local_code in local_defs:
        resolve_local(local_code)

    def evaluate_numeric_piece(expression: str) -> Any:
        refs = expression_references(expression)
        values: dict[str, Any] = {}
        for ref in refs:
            if ref in NUMERIC_METRICS:
                values[ref] = numeric_base.get(ref)
            elif ref in public_defs:
                values[ref] = resolve_public(ref)
            elif ref in local_defs:
                values[ref] = resolve_local(ref)
            else:
                raise FormulaError(f"引用了不可用的变量：{ref}", "FORMULA_REFERENCE_UNAVAILABLE")
        return evaluate_expression(expression, values, set(refs), balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)

    def public_info(code: str) -> dict[str, Any]:
        definition = public_defs[code]
        return {
            "code": code,
            "name": definition["name"],
            "scope": "public",
            "scopeLabel": "公共变量",
            "description": definition.get("description") or "",
            "expression": definition["expression"],
            "format": definition["format"],
            "version": definition["version"],
        }

    def local_info(code: str) -> dict[str, Any]:
        definition = local_defs[code]
        return {
            "code": code,
            "name": definition["name"],
            "scope": "local",
            "scopeLabel": "表内变量",
            "description": definition.get("description") or "",
            "expression": definition["expression"],
            "format": definition["format"],
            "version": None,
        }

    anchors: dict[tuple[int, int], tuple[int, int]] = {}
    for merge in spec.get("merges", []):
        for rr in range(merge["r1"], merge["r2"] + 1):
            for cc in range(merge["c1"], merge["c2"] + 1):
                anchors[(rr, cc)] = (merge["r1"], merge["c1"])
    rows_count, cols_count = int(spec["rows"]), int(spec["cols"])
    parsed_formulas: dict[tuple[int, int], CellFormula] = {}
    for key, cell in spec.get("cells", {}).items():
        if cell.get("kind") == "formula":
            r, c = (int(part) for part in key.split(":"))
            try:
                parsed_formulas[(r, c)] = parse_cell_formula(cell["formula"], rows_count, cols_count)
            except CellFormulaError as exc:
                raise ServiceError(
                    f"公式单元格 {cell_address(r, c)}：{exc.message}",
                    code="TEMPLATE_EVALUATION_FAILED",
                    status=422,
                ) from exc

    def resolve_cell_variable(code: str) -> Any:
        """公式统一后的变量解析：内置指标、公共变量、表内变量均可直接引用。"""

        if code in local_defs:
            return resolve_local(code)
        if code in public_defs:
            return resolve_public(code)
        if code in base_values:
            return base_values[code]
        raise ServiceError(f"公式引用了不存在的变量：{code}。", code="TEMPLATE_BINDING_INVALID", status=422)

    cell_cache: dict[tuple[int, int], Any] = {}
    cell_visiting: set[tuple[int, int]] = set()
    bound_infos: dict[tuple[int, int], dict[str, Any]] = {}

    def resolve_cell(r: int, c: int) -> Any:
        point = anchors.get((r, c), (r, c))
        if point in cell_cache:
            return cell_cache[point]
        if point in cell_visiting:
            raise ServiceError(
                f"公式单元格存在循环引用：{cell_address(*point)}",
                code="FORMULA_CYCLE",
                status=422,
            )
        rr, cc = point
        cell = spec.get("cells", {}).get(f"{rr}:{cc}") or {"kind": "static", "value": ""}
        kind = cell.get("kind")
        cell_visiting.add(point)
        try:
            if kind == "static":
                text = str(cell.get("value") or "").strip()
                if not text:
                    value: Any = None
                else:
                    try:
                        value = Decimal(text.replace(",", ""))
                    except InvalidOperation as exc:
                        raise CellFormulaError(
                            f"单元格 {cell_address(rr, cc)} 是文本，不能直接参与数值公式；请只引用数字单元格。",
                            "CELL_FORMULA_NOT_NUMERIC",
                        ) from exc
            elif kind == "bound":
                variable = cell["variable"]
                if variable in METRIC_BY_CODE:
                    metric = METRIC_BY_CODE[variable]
                    value = base_values.get(variable)
                    scope = "data" if metric["layer"] == "data" else "process"
                    info = {
                        "code": variable,
                        "name": metric["name"],
                        "scope": scope,
                        "scopeLabel": _scope_label(scope),
                        "description": metric["description"],
                        "expression": None,
                        "format": metric["format"],
                        "version": None,
                    }
                elif variable in local_defs:
                    value = resolve_local(variable)
                    info = local_info(variable)
                elif variable in public_defs:
                    value = resolve_public(variable)
                    info = public_info(variable)
                else:
                    raise ServiceError(
                        f"绑定单元格引用了不存在的变量：{variable}",
                        code="TEMPLATE_BINDING_INVALID",
                        status=422,
                    )
                bound_infos[point] = info
            elif kind == "input":
                key = f"{rr}:{cc}"
                if key in provided_inputs:
                    text = provided_inputs[key]
                    input_sources[point] = "period"
                elif str(cell.get("value") or "").strip():
                    text = str(cell["value"])
                    input_sources[point] = "default"
                else:
                    text = ""
                    input_sources[point] = "empty"
                if not text:
                    value = None
                elif cell.get("format") == "text":
                    value = text
                else:
                    try:
                        value = Decimal(text.replace(",", ""))
                    except InvalidOperation as exc:
                        raise CellFormulaError(
                            f"手填单元格 {cell_address(rr, cc)} 的值不是有效数字。",
                            "CELL_FORMULA_NOT_NUMERIC",
                        ) from exc
            elif kind == "formula":
                parsed = parsed_formulas.get(point)
                if parsed is None:
                    raise CellFormulaError("公式定义缺失。")

                def resolve_range(r1: int, c1: int, r2: int, c2: int) -> list[Any]:
                    seen: set[tuple[int, int]] = set()
                    result: list[Any] = []
                    for row_index in range(r1, r2 + 1):
                        for col_index in range(c1, c2 + 1):
                            target = anchors.get((row_index, col_index), (row_index, col_index))
                            if target in seen:
                                continue
                            seen.add(target)
                            result.append(resolve_cell(*target))
                    return result

                try:
                    value = evaluate_cell_formula(parsed, resolve_cell, resolve_range, balance_resolver, variable_resolver=resolve_cell_variable)
                except CellFormulaError as exc:
                    raise ServiceError(
                        f"公式单元格 {cell_address(rr, cc)} 计算失败：{exc.message}",
                        code="TEMPLATE_EVALUATION_FAILED",
                        status=422,
                    ) from exc
            else:
                value = None
        finally:
            cell_visiting.discard(point)
        cell_cache[point] = value
        return value

    values_map: dict[str, dict[str, Any]] = {}
    input_values_map: dict[str, dict[str, Any]] = {}
    text_template_warnings: list[str] = []
    for key, cell in spec.get("cells", {}).items():
        r, c = (int(part) for part in key.split(":"))
        if cell.get("kind") == "bound":
            value = resolve_cell(r, c)
            info = bound_infos[(r, c)]
            values_map[key] = {
                "text": format_value(value, info["format"]),
                "raw": decimal_text(value),
                "kind": "bound",
                "variable": info,
            }
        elif cell.get("kind") == "formula":
            value = resolve_cell(r, c)
            item: dict[str, Any] = {
                "text": format_value(value, cell.get("format", "number2")),
                "raw": decimal_text(value),
                "kind": "formula",
                "formula": "=" + cell["formula"],
            }
            parsed_cell = parsed_formulas.get((r, c))
            if parsed_cell and len(parsed_cell.variables) == 1 and parsed_cell.text in parsed_cell.variables:
                # 统一的公式在预览元数据里仍保留变量来源卡（名称、范围、版本、表达式）。
                variable = next(iter(parsed_cell.variables))
                info: dict[str, Any] | None = None
                if variable in local_defs:
                    info = local_info(variable)
                elif variable in public_defs:
                    info = public_info(variable)
                elif variable in METRIC_BY_CODE:
                    metric = METRIC_BY_CODE[variable]
                    scope = "data" if metric["layer"] == "data" else "process"
                    info = {"code": variable, "name": metric["name"], "scope": scope, "scopeLabel": _scope_label(scope), "description": metric["description"], "expression": None, "format": metric["format"], "version": None}
                if info is not None:
                    item["variable"] = info
            values_map[key] = item
        elif cell.get("kind") == "input":
            value = resolve_cell(r, c)
            text = format_value(value, cell.get("format", "number2"))
            values_map[key] = {
                "text": text,
                "raw": decimal_text(value),
                "kind": "input",
                "format": cell.get("format", "number2"),
            }
            input_values_map[key] = {
                "value": (value if isinstance(value, str) else decimal_text(value)) or "",
                "formatted": text,
                "provided": value is not None,
                "source": input_sources.get((r, c), "empty"),
                "default": cell.get("value") or None,
            }
        elif cell.get("kind") == "textTemplate":
            rendered_parts: list[dict[str, Any]] = []
            final_pieces: list[str] = []
            missing_slots = 0
            for index, part in enumerate(cell.get("parts", []), start=1):
                if part.get("type") == "text":
                    text = part.get("text") or ""
                    rendered_parts.append({"type": "text", "text": text})
                    final_pieces.append(text)
                    continue
                try:
                    piece_value = evaluate_numeric_piece(part["expression"])
                except FormulaError as exc:
                    raise ServiceError(
                        f"动态文字单元格 {cell_address(r, c)} 第 {index} 段计算失败：{exc.message}",
                        code="TEMPLATE_EVALUATION_FAILED",
                        status=422,
                    ) from exc
                piece_text = format_value(piece_value, part.get("format", "number2"))
                if piece_value is None:
                    missing_slots += 1
                final_pieces.append(piece_text)
                rendered_parts.append(
                    {
                        "type": "value",
                        "text": piece_text,
                        "raw": decimal_text(piece_value),
                        "expression": part["expression"],
                        "format": part.get("format", "number2"),
                    }
                )
            final_text = "".join(final_pieces)
            if len(final_text) > MAX_TEXT_TEMPLATE_LENGTH * 2:
                raise ServiceError(
                    f"动态文字单元格 {cell_address(r, c)} 渲染结果过长，请缩短文字或拆分到多个单元格。",
                    code="TEMPLATE_EVALUATION_FAILED",
                    status=422,
                )
            values_map[key] = {
                "text": final_text,
                "raw": final_text,
                "kind": "textTemplate",
                "parts": rendered_parts,
            }
            if missing_slots:
                text_template_warnings.append(
                    f"动态文字单元格 {cell_address(r, c)} 有 {missing_slots} 个数值段为空，已显示「—」。"
                )

    variable_values: dict[str, dict[str, Any]] = {}
    for code, definition in local_defs.items():
        current_value = local_values.get(code)
        variable_values[code] = {
            **local_info(code),
            "formatted": format_value(current_value, definition["format"]),
            "raw": decimal_text(current_value),
        }
    for code in sorted(used_public):
        definition = public_defs[code]
        current_value = public_values.get(code)
        variable_values[code] = {
            **public_info(code),
            "formatted": format_value(current_value, definition["format"]),
            "raw": decimal_text(current_value),
        }

    warnings: list[str] = []
    warnings.extend(text_template_warnings)
    if project_input_missing:
        warnings.append(
            f"本期有 {len(set(project_input_missing))} 个项目手工输入未填写（{'、'.join(sorted(set(project_input_missing))[:6])}），相关公式按空白处理。"
        )
    missing_inputs = [cell_address(*point) for point, source in input_sources.items() if source == "empty"]
    if missing_inputs:
        warnings.append(
            f"本期还有 {len(missing_inputs)} 个手填单元格未填写（{'、'.join(missing_inputs[:8])}）；相关公式可能不完整，请先补填并保存。"
        )
    pending = base_values.get("proc_pending_count")
    if pending is not None and pending > 0:
        warnings.append(
            f"本期有 {int(pending)} 个待上报项目；实际完成合计与已上报完成率仅按已上报项目统计。"
        )
    if base_values.get("data_target_total") is None and base_values.get("data_contract_total") is not None:
        warnings.append("本期月度目标尚未维护，目标相关指标显示为空；其余指标仍按本期已发生数据计算，可先预览或稍后在「手工数据」补维护。")
    return {
        "values": values_map,
        "variableValues": variable_values,
        "inputValues": input_values_map,
        "warnings": warnings,
        "periodLabel": period_label(period),
    }


def preview_expression(expression: str, period: str, workspace_id: int | None = None, query: dict[str, Any] | None = None, fmt: str = "number2", user: dict[str, Any] | None = None) -> dict[str, Any]:
    """取数向导写前实时预览：使用与表样相同的只读公式/领域模型/具名数据集查询引擎，不写草稿。"""
    from .manual import PERIOD_RE
    if not PERIOD_RE.match(period):
        raise _bad("预览期间应为 YYYY-MM。", "PREVIEW_PERIOD_INVALID")
    if fmt not in USER_FORMATS:
        fmt = "number2"
    public_defs = get_public_defs(workspace_id=workspace_id)
    queries = normalize_queries([query], user=user) if query else []
    spec = {"rows": 1, "cols": 1, "colWidths": [80], "merges": [], "variables": [{"code": "local_live_preview", "name": "实时预览", "description": "取数向导写前预览", "expression": str(expression or "").strip(), "format": fmt, "valueType": "number"}], "datasetQueries": queries, "cells": {}}
    _normalize_local_variables(spec["variables"], set(public_defs))
    evaluated = _evaluate_spec(spec, period, public_defs, {}, workspace_id, user=user)
    item = evaluated["variableValues"]["local_live_preview"]
    return {"expression": str(expression), "period": period, "formatted": item["formatted"], "raw": item["raw"], "format": fmt, "warnings": [w for w in evaluated.get("warnings", []) if "手工输入未填写" in w or "手填单元格" in w]}


def _template_row(cur: Any, code: str) -> dict[str, Any]:
    cur.execute("SELECT * FROM dbo.worksheet_template WHERE code = ?", code)
    row = cur.fetchone()
    if row is None:
        raise NotFoundError("表样不存在。", "TEMPLATE_NOT_FOUND")
    return _rowdict(cur, row)


def _detail_from_row(row: dict[str, Any]) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        published = None
        if row.get("published_version") is not None:
            cur.execute(
                "SELECT version, published_by, published_at, checksum FROM dbo.worksheet_template_version "
                "WHERE template_id = ? AND version = ?",
                row["id"],
                row["published_version"],
            )
            version_row = cur.fetchone()
            if version_row:
                item = _rowdict(cur, version_row)
                published = {
                    "version": item["version"],
                    "publishedBy": item["published_by"],
                    "publishedAt": _iso(item["published_at"]),
                    "checksum": item["checksum"],
                }
    return {
        "template": {
            "code": row["code"],
            "name": row["name"],
            "description": row.get("description") or "",
            "owner": row["owner_name"],
            "createdBy": row["created_by"],
            "createdAt": _iso(row["created_at"]),
            "workspaceId": row.get("workspace_id"),
        },
        "draft": json.loads(row["draft_json"]),
        "draftRevision": row["draft_revision"],
        "draftUpdatedBy": row["draft_updated_by"],
        "draftUpdatedAt": _iso(row["draft_updated_at"]),
        "publishedVersion": row.get("published_version"),
        "published": published,
        "workspaceId": row.get("workspace_id"),
        "periods": list_periods(),
        "catalog": catalog(),
    }


def list_templates(workspace_id: int | None = None) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        if workspace_id is None:
            cur.execute("SELECT code, name, description, owner_name, published_version, draft_updated_at, workspace_id FROM dbo.worksheet_template ORDER BY id")
        else:
            cur.execute("SELECT code, name, description, owner_name, published_version, draft_updated_at, workspace_id FROM dbo.worksheet_template WHERE workspace_id = ? ORDER BY id", int(workspace_id))
        return [
            {
                "code": row[0],
                "name": row[1],
                "description": row[2] or "",
                "owner": row[3],
                "publishedVersion": row[4],
                "draftUpdatedAt": _iso(row[5]),
                "workspaceId": row[6],
            }
            for row in cur.fetchall()
        ]


def get_template_detail(code: str) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        row = _template_row(cur, code)
    return _detail_from_row(row)


def update_template_metadata(code: str, name: str, description: str, user_display: str = "") -> dict[str, Any]:
    """更新固定表样的名称与说明；编码及草稿/发布版本内容保持不变。"""
    clean_name = str(name or "").strip()
    clean_description = str(description or "").strip()
    if not clean_name:
        raise _bad("表样名称不能为空。", "TEMPLATE_NAME_REQUIRED")
    if len(clean_name) > 160:
        raise _bad("表样名称不能超过 160 个字符。", "TEMPLATE_NAME_TOO_LONG")
    if len(clean_description) > 500:
        raise _bad("表样说明不能超过 500 个字符。", "TEMPLATE_DESCRIPTION_TOO_LONG")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM dbo.worksheet_template WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("表样不存在。", "TEMPLATE_NOT_FOUND")
        cur.execute(
            "UPDATE dbo.worksheet_template SET name = ?, description = ? WHERE id = ?",
            clean_name,
            clean_description or None,
            row[0],
        )
    logger.info("固定表样信息已更新 code=%s by=%s", code, user_display)
    return get_template_detail(code)


def delete_template(code: str, user_display: str = "") -> dict[str, Any]:
    """永久删除固定表样及其草稿版本、手填值、正式运行与结果快照。

    表样定义和结果均为元数据库资产；此操作不可恢复。API 仅管理员可调用，
    前端要求输入表样编码再次确认。Dataset/外部数据源和项目输入表不受影响。
    """

    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, name, workspace_id FROM dbo.worksheet_template WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("表样不存在或已被删除。", "TEMPLATE_NOT_FOUND")
        template_id, name, workspace_id = row[0], row[1], row[2]
        cur.execute("SELECT COUNT(*) FROM dbo.worksheet_template_version WHERE template_id = ?", template_id)
        versions = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM dbo.template_input_value WHERE template_code = ?", code)
        inputs = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM dbo.template_run WHERE template_code = ?", code)
        runs = int(cur.fetchone()[0])
        cur.execute("DELETE FROM dbo.template_result WHERE run_id IN (SELECT id FROM dbo.template_run WHERE template_code = ?)", code)
        cur.execute("DELETE FROM dbo.template_run WHERE template_code = ?", code)
        cur.execute("DELETE FROM dbo.template_input_value WHERE template_code = ?", code)
        cur.execute("DELETE FROM dbo.worksheet_template_version WHERE template_id = ?", template_id)
        cur.execute("DELETE FROM dbo.worksheet_template WHERE id = ?", template_id)
    logger.info("固定表样已删除 code=%s by=%s versions=%s runs=%s inputs=%s", code, user_display, versions, runs, inputs)
    return {"deleted": True, "code": code, "name": name, "workspaceId": workspace_id, "deletedVersions": versions, "deletedRuns": runs, "deletedInputRows": inputs}


def create_template(
    *, code: str, name: str, description: str, owner_name: str, spec: dict[str, Any], created_by: str,
    workspace_id: int | None = None,
) -> dict[str, Any]:
    if not re.match(r"^[a-z][a-z0-9_]{2,60}$", code):
        raise _bad("表样编码不合法。")
    with db.meta_connection(autocommit=True) as ws_conn:
        ws_cur = ws_conn.cursor()
        if workspace_id is None:
            ws_cur.execute("SELECT id FROM dbo.project_workspace WHERE is_default = 1")
        else:
            ws_cur.execute("SELECT id FROM dbo.project_workspace WHERE id = ?", int(workspace_id))
        ws_row = ws_cur.fetchone()
    if ws_row is None:
        raise ServiceError("项目工作区不存在或未初始化默认工作区。", code="WORKSPACE_NOT_FOUND", status=422)
    workspace_id = int(ws_row[0])
    public_defs = get_public_defs(workspace_id=workspace_id)
    normalized = normalize_spec(spec, public_defs)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.worksheet_template WHERE code = ?", code)
        if cur.fetchone():
            raise ConflictError("表样编码已存在。", "TEMPLATE_CODE_EXISTS")
        cur.execute(
            "INSERT INTO dbo.worksheet_template "
            "(code, name, description, owner_name, draft_json, draft_revision, draft_updated_by, draft_updated_at, created_by, created_at, workspace_id) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
            code,
            name,
            description or None,
            owner_name,
            json.dumps(normalized, ensure_ascii=False),
            created_by,
            now,
            created_by,
            now,
            workspace_id,
        )
    return get_template_detail(code)


def save_draft(code: str, spec: Any, base_revision: int, user_display: str, *, user: dict[str, Any] | None = None) -> dict[str, Any]:
    current = get_template_detail(code)
    public_defs = get_public_defs(workspace_id=current.get("workspaceId"))
    normalized = normalize_spec(spec, public_defs, user=user)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, draft_revision FROM dbo.worksheet_template WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("表样不存在。", "TEMPLATE_NOT_FOUND")
        if int(row[1]) != int(base_revision):
            raise ConflictError("表样草稿已被其他操作更新，请刷新后在最新草稿上继续编辑。", "TEMPLATE_DRAFT_CONFLICT")
        cur.execute(
            "UPDATE dbo.worksheet_template SET draft_json = ?, draft_revision = draft_revision + 1, draft_updated_by = ?, draft_updated_at = ? WHERE id = ?",
            json.dumps(normalized, ensure_ascii=False),
            user_display,
            now,
            row[0],
        )
    return get_template_detail(code)


def _input_cell_keys(spec: dict[str, Any]) -> list[str]:
    keys = [key for key, cell in (spec.get("cells") or {}).items() if cell.get("kind") == "input"]
    return sorted(keys, key=lambda key: tuple(int(part) for part in key.split(":")))


def _stored_inputs(code: str, period: str, spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    binding_keys = input_cell_keys(spec)
    if not binding_keys:
        return {}
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT cell_key, schema_key, value, updated_by, updated_at FROM dbo.template_input_value "
            "WHERE template_code = ? AND period = ? ORDER BY cell_key",
            code,
            period,
        )
        rows = []
        for row in cur.fetchall():
            row = _rowdict(cur, row) if not isinstance(row, tuple) else None
            if row is None:
                # pyodbc.Row 支持按列名访问，统一转换为 dict。
                columns = [column[0] for column in cur.description]
                row = dict(zip(columns, row))
            # 同一坐标可能同时保存数字、文字等不同格式的值，只取与本次结构匹配的一条。
            if str(row.get("schema_key") or "").strip() == binding_keys.get(str(row.get("cell_key"))):
                rows.append(row)
    return {
        str(item["cell_key"]): {
            "value": str(item["value"]),
            "updatedBy": item.get("updated_by") or "",
            "updatedAt": _iso(item.get("updated_at")),
        }
        for item in rows
    }


def get_template_inputs(code: str, period: str) -> dict[str, Any]:
    if not isinstance(period, str) or not PERIOD_RE.match(period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID", status=422)
    detail = get_template_detail(code)
    cells = detail["draft"].get("cells") or {}
    required = _input_cell_keys(detail["draft"])
    schema_key = input_schema_key(detail["draft"])
    stored = _stored_inputs(code, period, detail["draft"])
    items: dict[str, dict[str, Any]] = {}
    for key in required:
        cell = cells[key]
        fmt = cell.get("format", "number2")
        if key in stored:
            raw = stored[key]["value"]
            if fmt == "text":
                text = raw
            else:
                try:
                    text = format_value(Decimal(raw), fmt)
                except Exception:
                    text = raw
            items[key] = {
                "value": raw,
                "text": text,
                "updatedBy": stored[key]["updatedBy"],
                "updatedAt": stored[key]["updatedAt"],
                "source": "period",
            }
        elif cell.get("value"):
            raw = cell["value"]
            items[key] = {
                "value": raw,
                "text": raw if fmt == "text" else format_value(Decimal(raw), fmt),
                "updatedBy": "",
                "updatedAt": None,
                "source": "default",
            }
    return {
        "period": period,
        "inputSchemaKey": schema_key,
        "items": items,
        "requiredKeys": required,
        "missingKeys": [key for key in required if key not in items],
    }


def set_template_inputs(code: str, period: str, values: dict[str, Any], user_display: str) -> dict[str, Any]:
    if not isinstance(period, str) or not PERIOD_RE.match(period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID", status=422)
    if not isinstance(values, dict):
        raise _bad("手填值应为单元格到数值的映射。", "TEMPLATE_INPUT_INVALID")
    detail = get_template_detail(code)
    allowed = set(_input_cell_keys(detail["draft"]))
    input_formats = {key: (detail["draft"].get("cells") or {}).get(key, {}).get("format", "number2") for key in allowed}
    binding_keys = input_cell_keys(detail["draft"])
    normalized: dict[str, str] = {}
    for key, raw in values.items():
        if key not in allowed:
            raise _bad(f"单元格 {key} 不是当前草稿中的手填输入格，不能保存手填值。", "TEMPLATE_INPUT_INVALID")
        if raw is None or str(raw).strip() == "":
            normalized[key] = ""
        elif input_formats.get(key) == "text":
            text = str(raw).strip()
            if len(text) > 500:
                raise _bad(f"单元格 {key} 的文本不能超过 500 个字符。", "TEMPLATE_INPUT_INVALID")
            normalized[key] = text
        else:
            normalized[key] = _normalize_input_text(raw, f"手填单元格 {key} ")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        for key, raw in normalized.items():
            schema_key = binding_keys[key]
            cur.execute(
                "DELETE FROM dbo.template_input_value WHERE template_code = ? AND period = ? AND cell_key = ? AND schema_key = ?",
                code,
                period,
                key,
                schema_key,
            )
            if raw:
                cur.execute(
                    "INSERT INTO dbo.template_input_value (template_code, period, cell_key, schema_key, value, updated_by, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    code,
                    period,
                    key,
                    schema_key,
                    raw,
                    user_display,
                    now,
                )
    return get_template_inputs(code, period)


def _input_values_for_eval(code: str, period: str, spec: dict[str, Any]) -> dict[str, str]:
    """只读取与本次计算所用表样结构指纹一致的手填值。"""

    return {key: item["value"] for key, item in _stored_inputs(code, period, spec).items()}


def validate_local_variable(code: str, payload: dict[str, Any], user_display: str | None = None) -> dict[str, Any]:
    # code 仅用于校验模板存在；实际验证完整的临时表内变量列表。
    current = get_template_detail(code)
    public_defs = get_public_defs(workspace_id=current.get("workspaceId"))
    variables = payload.get("variables")
    normalized = _normalize_local_variables(variables if isinstance(variables, list) else [], set(public_defs))
    return {"ok": True, "count": len(normalized)}


def preview_template(code: str, spec: Any, period: str, user: dict[str, Any]) -> dict[str, Any]:
    current = get_template_detail(code)
    if not PERIOD_RE.match(period or ""):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID", status=422)
    public_defs = get_public_defs(workspace_id=current.get("workspaceId"))
    normalized = normalize_spec(spec, public_defs, user=user)
    evaluated = _evaluate_spec(normalized, period, public_defs, _input_values_for_eval(code, period, normalized), current.get("workspaceId"), user=user)
    return {
        "mode": "preview",
        "templateCode": code,
        "templateName": current["template"]["name"],
        "period": period,
        "periodLabel": period_label(period),
        "spec": normalized,
        "evaluatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "publicVersions": {key: value["version"] for key, value in public_defs.items()},
        "inputSchemaKey": input_schema_key(normalized),
        **evaluated,
    }


def publish_template(code: str, base_revision: int, user_display: str, *, user: dict[str, Any] | None = None) -> dict[str, Any]:
    current = get_template_detail(code)
    public_defs = get_public_defs(workspace_id=current.get("workspaceId"))
    if not current["periods"]:
        raise ServiceError("当前没有可用的归属期间，无法验证并发布表样。", code="TEMPLATE_NO_PERIOD", status=422)
    normalized = normalize_spec(current["draft"], public_defs, user=user)
    preview_period = current["periods"][0]
    _evaluate_spec(normalized, preview_period, public_defs, _input_values_for_eval(code, preview_period, normalized), current.get("workspaceId"), user=user)
    pinned = copy.deepcopy(normalized)
    pinned["publicVersions"] = {key: value["version"] for key, value in public_defs.items()}
    checksum = _checksum(pinned)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, draft_revision FROM dbo.worksheet_template WITH (UPDLOCK, HOLDLOCK) WHERE code = ?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("表样不存在。", "TEMPLATE_NOT_FOUND")
        if int(row[1]) != int(base_revision):
            raise ConflictError("表样草稿已有更新，请刷新并预览后再发布。", "TEMPLATE_DRAFT_CONFLICT")
        cur.execute("SELECT COALESCE(MAX(version), 0) FROM dbo.worksheet_template_version WHERE template_id = ?", row[0])
        version = int(cur.fetchone()[0]) + 1
        cur.execute(
            "INSERT INTO dbo.worksheet_template_version (template_id, version, name, description, spec_json, checksum, published_by, published_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            row[0],
            version,
            current["template"]["name"],
            current["template"]["description"] or None,
            json.dumps(pinned, ensure_ascii=False),
            checksum,
            user_display,
            now,
        )
        cur.execute("UPDATE dbo.worksheet_template SET published_version = ? WHERE id = ?", version, row[0])
    return get_template_detail(code)


def run_template(code: str, period: str, user: dict[str, Any]) -> dict[str, Any]:
    if not PERIOD_RE.match(period or ""):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID", status=422)
    current = get_template_detail(code)
    if current["publishedVersion"] is None or not current["published"]:
        raise ServiceError("表样尚未发布，请先预览并发布一个版本。", code="TEMPLATE_NOT_PUBLISHED", status=409)
    version = current["publishedVersion"]
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT v.spec_json, v.name, v.description, v.published_at FROM dbo.worksheet_template_version v "
            "INNER JOIN dbo.worksheet_template t ON t.id = v.template_id WHERE t.code = ? AND v.version = ?",
            code,
            version,
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("已发布表样版本不存在。", "TEMPLATE_VERSION_NOT_FOUND")
        rowdict = _rowdict(cur, row)
    spec = json.loads(rowdict["spec_json"])
    pinned_versions = spec.get("publicVersions")
    if not isinstance(pinned_versions, dict):
        public_defs = get_public_defs(workspace_id=current.get("workspaceId"))
    else:
        public_defs = get_public_defs(pinned_versions)
    created_by = user.get("display_name") or user.get("username") or "未知用户"
    started = datetime.now(timezone.utc)
    run_id = f"TRUN-{started.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2).upper()}"
    input_schema = input_schema_key(spec)
    workspace_id = current.get("workspaceId")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO dbo.template_run (id, template_code, template_version, period, status, started_at, created_by, workspace_id, input_schema_key) "
            "VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?)",
            run_id,
            code,
            version,
            period,
            started.replace(tzinfo=None),
            created_by,
            workspace_id,
            input_schema,
        )
    try:
        evaluated = _evaluate_spec(spec, period, public_defs, _input_values_for_eval(code, period, spec), workspace_id, user=user)
    except Exception as exc:
        finished = datetime.now(timezone.utc)
        error_code = exc.code if isinstance(exc, ServiceError) else "TEMPLATE_RUN_INTERNAL_ERROR"
        message = exc.message if isinstance(exc, ServiceError) else "表样生成发生内部错误，请查看服务端日志。"
        if not isinstance(exc, ServiceError):
            logger.exception("Unexpected template run failure %s", run_id)
        with db.meta_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE dbo.template_run SET status = 'failed', finished_at = ?, duration_ms = DATEDIFF(millisecond, started_at, ?), error_code = ?, error_message = ? WHERE id = ?",
                finished.replace(tzinfo=None),
                finished.replace(tzinfo=None),
                error_code[:80],
                message[:800],
                run_id,
            )
        if isinstance(exc, ServiceError):
            raise
        raise ServiceError(message, code=error_code, status=500) from exc
    finished = datetime.now(timezone.utc)
    duration_ms = max(0, int((finished - started).total_seconds() * 1000))
    result = {
        "mode": "official",
        "runId": run_id,
        "templateCode": code,
        "templateName": current["template"]["name"],
        "templateVersion": version,
        "period": period,
        "periodLabel": period_label(period),
        "spec": spec,
        "generatedAt": finished.isoformat().replace("+00:00", "Z"),
        "durationMs": duration_ms,
        "createdBy": created_by,
        "evaluatedAt": finished.isoformat().replace("+00:00", "Z"),
        "publicVersions": {key: value["version"] for key, value in public_defs.items()},
        "inputSchemaKey": input_schema,
        **evaluated,
    }
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE dbo.template_run SET status = 'success', finished_at = ?, duration_ms = ? WHERE id = ?",
            finished.replace(tzinfo=None),
            duration_ms,
            run_id,
        )
        cur.execute(
            "INSERT INTO dbo.template_result (run_id, result_json, created_at) VALUES (?, ?, ?)",
            run_id,
            json.dumps(result, ensure_ascii=False),
            finished.replace(tzinfo=None),
        )
    return {"runId": run_id, "status": "success", "result": result}


def list_template_runs(code: str, limit: int = 12) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 100))
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            f"SELECT TOP ({limit}) r.id, r.template_code, r.template_version, r.period, r.status, r.started_at, r.finished_at, r.duration_ms, r.created_by, r.error_code, r.error_message, "
            "CASE WHEN EXISTS (SELECT 1 FROM dbo.template_result s WHERE s.run_id = r.id) THEN 1 ELSE 0 END AS has_snapshot "
            "FROM dbo.template_run r WHERE r.template_code = ? ORDER BY r.started_at DESC",
            code,
        )
        return [
            {
                "id": item["id"],
                "templateCode": item["template_code"],
                "templateVersion": item["template_version"],
                "period": item["period"].strip(),
                "periodLabel": period_label(item["period"].strip()),
                "status": item["status"],
                "startedAt": _iso(item["started_at"]),
                "finishedAt": _iso(item["finished_at"]),
                "durationMs": item["duration_ms"],
                "createdBy": item["created_by"],
                "errorCode": item["error_code"],
                "errorMessage": item["error_message"],
                "hasSnapshot": bool(item["has_snapshot"]),
            }
            for item in (_rowdict(cur, row) for row in cur.fetchall())
        ]


def get_template_run_result(run_id: str) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT r.status, r.template_code, COALESCE(r.workspace_id, t.workspace_id) AS workspace_id "
            "FROM dbo.template_run r LEFT JOIN dbo.worksheet_template t ON t.code = r.template_code WHERE r.id = ?",
            run_id,
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("表样运行记录不存在。", "TEMPLATE_RUN_NOT_FOUND")
        if row[0] != "success":
            raise NotFoundError("本次表样运行没有成功结果。", "TEMPLATE_RUN_NOT_SUCCESS")
        cur.execute("SELECT result_json FROM dbo.template_result WHERE run_id = ?", run_id)
        result = cur.fetchone()
        if result is None:
            raise NotFoundError("表样结果快照不存在。", "TEMPLATE_SNAPSHOT_NOT_FOUND")
        return {
            "runId": run_id,
            "templateCode": str(row[1]),
            "workspaceId": int(row[2]) if row[2] is not None else None,
            "result": json.loads(result[0]),
        }
