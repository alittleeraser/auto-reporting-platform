"""上下文表样引擎：Dataset 行集 → 行上下文/期间度量/有序累计 → 表样输出。

核心区别：累计列不再读取“上一输出行”，而是在完整数据集范围内按显式分区、
排序与截止期计算。展示行可以筛选，累计基数不会随输出筛选而改变。
"""

from __future__ import annotations

import calendar
import copy
import json
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from . import dataset_store
from .errors import ServiceError
from .formula import FormulaError, evaluate_expression, validate_expression
from .numeric import is_numeric_format
from .export_safety import excel_safe_text, resolve_template_workbook, validate_template_filename

REF_RE = re.compile(r"\{\{\s*([a-z][a-z0-9_]{1,59})\s*\}\}")
BRACKET_REF_RE = re.compile(r"\[([A-Za-z_][A-Za-z0-9_]{1,59})\]")
TEMPLATE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,60}$")
COLUMN_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
FORMATS = {"number2": "#,##0.00", "integer": "#,##0", "percent": "0.00%", "date": "yyyy-mm-dd", "text": "@"}
FORMATS.update({f"number{places}": "#,##0." + ("0" * places if places else "") for places in range(9)})
FORMATS["number0"] = "#,##0"
MAX_COLUMNS = 80
CALENDAR_FIELDS = {"month_start", "month_end", "year", "month", "period", "month_index"}
AGGREGATE_OPS = {"sum", "count", "average", "min", "max"}
FUNDING_METRICS = {"账面资金余额", "账面期初余额", "现金流净额", "累计收入", "累计支出", "可用资金"}


def _bad(message: str, code: str = "CONTEXT_TEMPLATE_INVALID", status: int = 422) -> ServiceError:
    return ServiceError(message, code=code, status=status)


def _r2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _serialize(value: Any) -> Any:
    if isinstance(value, Decimal):
        if value == 0:
            return "0"
        return format(value.normalize(), "f")
    if isinstance(value, (date, datetime)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    return value


def _plain_options(spec: Any) -> None:
    if not isinstance(spec, dict):
        raise _bad("上下文表样定义必须是对象。")
    if spec.get("schemaVersion") != 1:
        raise _bad("暂只支持 schemaVersion=1。")
    if not isinstance(spec.get("dataset"), str) or not spec["dataset"]:
        raise _bad("必须指定 dataset。")
    regions = spec.get("repeatRegions")
    if not isinstance(regions, list) or not regions:
        raise _bad("至少需要一个重复区 repeatRegions。")
    seen_regions: set[str] = set()
    for region in regions:
        if not isinstance(region, dict) or not region.get("id") or region["id"] in seen_regions:
            raise _bad("重复区缺少唯一 id。")
        seen_regions.add(region["id"])
        columns = region.get("columns")
        if not isinstance(columns, list) or not (1 <= len(columns) <= MAX_COLUMNS):
            raise _bad(f"重复区 {region['id']} 需要 1–{MAX_COLUMNS} 列。")
        seen_columns: set[str] = set()
        for column in columns:
            if not isinstance(column, dict) or not COLUMN_CODE_RE.match(str(column.get("code") or "")) or column["code"] in seen_columns:
                raise _bad(f"重复区 {region['id']} 列编码不合法或重复。")
            seen_columns.add(column["code"])
            if not column.get("header") or column.get("format", "number2") not in FORMATS:
                raise _bad(f"列 {column['code']} 表头或格式不正确。")
            binding = column.get("binding")
            if not isinstance(binding, dict) or binding.get("kind") not in {"field", "constant", "formula", "period_metric", "window", "calendar_field", "aggregate"}:
                raise _bad(f"列 {column['code']} binding 不正确。")
            if binding["kind"] == "window" and binding.get("op") not in {"sum", "ratio", "count"}:
                raise _bad(f"列 {column['code']} window op 只支持 sum/ratio/count。")
        source = region.get("rowSource")
        if source is not None:
            if not isinstance(source, dict) or source.get("kind") != "calendar":
                raise _bad(f"重复区 {region['id']} rowSource 只支持 calendar。")
            if source.get("grain") != "month":
                raise _bad(f"重复区 {region['id']} 时间粒度目前只支持 month。")
            start = str(source.get("start") or "")
            if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", start):
                raise _bad(f"重复区 {region['id']} 的起始月份应为 YYYY-MM。")
            end = str(source.get("end") or "throughPeriod")
            if end != "throughPeriod" and not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", end):
                raise _bad(f"重复区 {region['id']} 的结束月份应为 YYYY-MM 或 throughPeriod。")
    params = spec.get("parameters") or []
    if not isinstance(params, list):
        raise _bad("parameters 必须为列表。")
    for p in params:
            if not isinstance(p, dict) or not COLUMN_CODE_RE.match(str(p.get("code") or "")):
                raise _bad("参数编码不合法。")
    export = spec.get("export")
    if export is not None:
        if not isinstance(export, dict):
            raise _bad("export 必须是对象。")
        if export.get("templateFile") is not None:
            try:
                validate_template_filename(export.get("templateFile"))
            except ValueError as exc:
                raise _bad(str(exc), "CONTEXT_EXPORT_TEMPLATE_INVALID") from exc


def validate_spec_shape(spec: Any) -> dict[str, Any]:
    _plain_options(spec)
    return spec


def normalize_expression(expression: Any, available_codes: set[str]) -> str:
    """把 DAX 风格的 [列编码] 规范为内部 {{列编码}}；未知方括号保留给校验器报错。"""

    text = str(expression or "")
    return BRACKET_REF_RE.sub(lambda m: "{{" + m.group(1) + "}}" if m.group(1) in available_codes else m.group(0), text)


def validate_context_spec(spec: Any, dataset_fields: list[dict[str, str]] | None = None, dataset_code: str | None = None) -> dict[str, Any]:
    """保存草稿/发布前静态校验字段、公式引用、窗口分区和依赖环，不执行数据计算。"""

    _plain_options(spec)
    if dataset_fields is None:
        dataset_fields = dataset_store.get_dataset(dataset_code or spec["dataset"])["fields"]
    raw_codes = {field["code"] for field in dataset_fields}
    numeric_raw = {field["code"] for field in dataset_fields if is_numeric_format(field["format"])}
    issues: list[dict[str, str]] = []

    def issue(path: str, message: str, code: str = "CONTEXT_DEFINITION_INVALID") -> None:
        issues.append({"path": path, "message": message, "code": code})

    param_codes: set[str] = set()
    for index, parameter in enumerate(spec.get("parameters") or []):
        code = str(parameter.get("code") or "")
        if code in param_codes:
            issue(f"parameters[{index}].code", f"参数编码重复：{code}", "CONTEXT_PARAMETER_DUPLICATE")
        param_codes.add(code)
        if not str(parameter.get("label") or "").strip():
            issue(f"parameters[{index}].label", "参数需要可读名称。")

    for region_index, region in enumerate(spec["repeatRegions"]):
        prefix = f"repeatRegions[{region_index}]"
        row_source = region.get("rowSource") or {}
        calendar_mode = row_source.get("kind") == "calendar"
        if calendar_mode:
            start = str(row_source.get("start") or "")
            end = str(row_source.get("end") or "throughPeriod")
            if end != "throughPeriod" and end < start:
                issue(f"{prefix}.rowSource.end", "结束月份不能早于起始月份。", "CONTEXT_CALENDAR_INVALID")
            if row_source.get("grain") != "month":
                issue(f"{prefix}.rowSource.grain", "当前只支持按月生成时间行。", "CONTEXT_CALENDAR_INVALID")
        selection = region.get("selection") or {}
        date_field = selection.get("asOfField")
        if not calendar_mode and date_field and date_field not in raw_codes:
            issue(f"{prefix}.selection.asOfField", f"期间字段不存在：{date_field}", "CONTEXT_FIELD_INVALID")
        range_mode = selection.get("range") or ("throughPeriod" if date_field else "all")
        if not calendar_mode and range_mode in {"throughPeriod", "currentPeriod"} and not date_field:
            issue(f"{prefix}.selection.asOfField", "使用期间范围时必须选择日期字段。", "CONTEXT_FILTER_INVALID")
        if not calendar_mode and range_mode not in {"throughPeriod", "currentPeriod", "all"}:
            issue(f"{prefix}.selection.range", f"不支持的取行范围：{range_mode}", "CONTEXT_FILTER_INVALID")
        for condition_index, condition in enumerate([] if calendar_mode else selection.get("filters") or []):
            path = f"{prefix}.selection.filters[{condition_index}]"
            if condition.get("field") not in raw_codes:
                issue(path + ".field", f"筛选字段不存在：{condition.get('field')}", "CONTEXT_FIELD_INVALID")
            if condition.get("op") not in {"eq", "ne", "in", "contains", "gt", "gte", "lt", "lte"}:
                issue(path + ".op", f"不支持的筛选操作：{condition.get('op')}", "CONTEXT_FILTER_INVALID")
            if "param" in condition and condition.get("param") not in param_codes:
                issue(path + ".param", f"筛选引用了未定义参数：{condition.get('param')}", "CONTEXT_PARAMETER_UNKNOWN")
        for order_index, order in enumerate(region.get("orderBy") or []):
            allowed_order = (CALENDAR_FIELDS | set()) if calendar_mode else raw_codes
            if order.get("field") not in allowed_order:
                issue(f"{prefix}.orderBy[{order_index}].field", f"排序字段不存在：{order.get('field')}", "CONTEXT_FIELD_INVALID")
        columns = region["columns"]
        col_by_code = {column["code"]: column for column in columns}
        col_codes = set(col_by_code)
        formula_codes = col_codes if calendar_mode else (numeric_raw | col_codes)
        allowed_order = CALENDAR_FIELDS if calendar_mode else raw_codes
        for column in columns:
            code = column["code"]
            path = f"{prefix}.columns.{code}"
            binding = column["binding"]
            kind = binding["kind"]
            if kind == "calendar_field":
                if not calendar_mode:
                    issue(path + ".kind", "calendar_field 只能用于日历分组重复区。", "CONTEXT_GROUP_INVALID")
                elif binding.get("field") not in CALENDAR_FIELDS:
                    issue(path + ".field", f"不支持的日历字段：{binding.get('field')}", "CONTEXT_FIELD_INVALID")
            elif kind == "aggregate":
                if not calendar_mode:
                    issue(path + ".kind", "aggregate 只能用于日历分组重复区。", "CONTEXT_GROUP_INVALID")
                if binding.get("op") not in AGGREGATE_OPS:
                    issue(path + ".op", f"不支持的聚合操作：{binding.get('op')}", "CONTEXT_AGGREGATE_INVALID")
                aggregate_date = binding.get("dateField")
                field_types = {field["code"]: field["format"] for field in dataset_fields}
                if aggregate_date not in raw_codes:
                    issue(path + ".dateField", f"聚合日期字段不存在：{aggregate_date}", "CONTEXT_FIELD_INVALID")
                elif field_types.get(aggregate_date) != "date":
                    issue(path + ".dateField", f"聚合字段 {aggregate_date} 必须是日期字段。", "CONTEXT_FIELD_INVALID")
                raw_expression = str(binding.get("expression") or "")
                if not raw_expression.strip() and binding.get("op") != "count":
                    issue(path + ".expression", "聚合需要逐行表达式。", "CONTEXT_FORMULA_INVALID")
                if raw_expression.strip():
                    unknown_brackets = sorted(set(BRACKET_REF_RE.findall(raw_expression)) - numeric_raw)
                    expression = normalize_expression(raw_expression, numeric_raw)
                    if unknown_brackets:
                        issue(path + ".expression", "聚合表达式引用了不存在的数值字段：" + "、".join(unknown_brackets), "CONTEXT_REFERENCE_NOT_FOUND")
                    else:
                        try:
                            validate_expression(expression, numeric_raw)
                        except FormulaError as exc:
                            issue(path + ".expression", f"聚合表达式有误：{exc.message}", exc.code)
            elif kind == "field":
                if calendar_mode:
                    issue(path + ".kind", "日历分组行没有原始事实字段；请改用 calendar_field 或 aggregate。", "CONTEXT_GROUP_INVALID")
                if binding.get("field") not in raw_codes:
                    issue(path + ".field", f"来源字段不存在：{binding.get('field')}", "CONTEXT_FIELD_INVALID")
            elif kind == "formula":
                raw_expression = str(binding.get("expression") or "")
                unknown_brackets = sorted(set(BRACKET_REF_RE.findall(raw_expression)) - formula_codes)
                expression = normalize_expression(raw_expression, formula_codes)
                if unknown_brackets:
                    issue(path + ".expression", "引用了不存在的字段或不可参与数值计算的列：" + "、".join(unknown_brackets), "CONTEXT_REFERENCE_NOT_FOUND")
                elif not expression.strip():
                    issue(path + ".expression", "行内公式不能为空。", "CONTEXT_FORMULA_INVALID")
                else:
                    try:
                        validate_expression(expression, formula_codes)
                    except FormulaError as exc:
                        issue(path + ".expression", f"公式有误：{exc.message}", exc.code)
            elif kind == "period_metric":
                resolver = binding.get("resolver")
                if resolver == "funding_metric":
                    if not calendar_mode:
                        issue(path + ".resolver", "资金期间度量当前需要配合按月日历重复区使用。", "CONTEXT_METRIC_INVALID")
                    if not str(binding.get("metric") or "").strip():
                        issue(path + ".metric", "请选择资金模型指标。", "CONTEXT_METRIC_INVALID")
                    if binding.get("scope", "本期") not in {"本期", "项目开累"}:
                        issue(path + ".scope", "资金指标范围只能是本期或项目开累。", "CONTEXT_METRIC_INVALID")
                elif resolver == "pl_main_revenue":
                    group_field = binding.get("dateField") or date_field
                    if not calendar_mode and group_field and group_field not in raw_codes:
                        issue(path + ".dateField", f"日期字段不存在：{group_field}", "CONTEXT_FIELD_INVALID")
                else:
                    issue(path + ".resolver", f"不支持的期间度量：{resolver}", "CONTEXT_METRIC_INVALID")
            elif kind == "window":
                op = binding.get("op")
                exprs = ["expression"] if op in {"sum", "count"} else ["numerator", "denominator"] if op == "ratio" else []
                window_allowed = numeric_raw | {c["code"] for c in columns if c["binding"]["kind"] != "window"}
                if not exprs:
                    issue(path + ".op", f"不支持的累计操作：{op}", "CONTEXT_WINDOW_INVALID")
                for key in exprs:
                    raw_expression = str(binding.get(key) or "")
                    unknown_brackets = sorted(set(BRACKET_REF_RE.findall(raw_expression)) - window_allowed)
                    expression = normalize_expression(raw_expression, window_allowed)
                    if unknown_brackets:
                        issue(path + "." + key, "累计表达式引用了不存在的字段或数值列：" + "、".join(unknown_brackets), "CONTEXT_REFERENCE_NOT_FOUND")
                    elif not expression.strip() and key != "expression":
                        issue(path + "." + key, "累计比率需要分子与分母。", "CONTEXT_FORMULA_INVALID")
                    elif expression.strip():
                        try:
                            validate_expression(expression, window_allowed)
                        except FormulaError as exc:
                            issue(path + "." + key, f"累计表达式有误：{exc.message}", exc.code)
                for order_index, order in enumerate(binding.get("orderBy") or region.get("orderBy") or []):
                    if order.get("field") not in allowed_order:
                        issue(path + f".orderBy[{order_index}]", f"累计排序字段不存在：{order.get('field')}", "CONTEXT_FIELD_INVALID")
                for partition_field in binding.get("partitionBy") or []:
                    if partition_field not in allowed_order and partition_field not in col_codes:
                        issue(path + ".partitionBy", f"累计分区字段不存在：{partition_field}", "CONTEXT_FIELD_INVALID")
        # 行内公式依赖环：字段/静态/期间度量无依赖，window 在完整行上下文计算后再求值。
        local = [column for column in columns if column["binding"]["kind"] != "window"]
        local_codes = {column["code"] for column in local}
        window_codes = col_codes - local_codes
        deps: dict[str, set[str]] = {}
        for column in local:
            binding = column["binding"]
            refs = set(REF_RE.findall(normalize_expression(binding.get("expression"), numeric_raw | col_codes))) if binding["kind"] == "formula" else set()
            deps[column["code"]] = (refs & col_codes) - numeric_raw
            if column["code"] in deps[column["code"]]:
                issue(f"{prefix}.columns.{column['code']}.expression", "行内公式不能直接引用自身。", "CONTEXT_FORMULA_CYCLE")
                deps[column["code"]].discard(column["code"])
            if deps[column["code"]] & window_codes:
                issue(f"{prefix}.columns.{column['code']}.expression", "行内公式不能引用窗口累计列；累计应在 window 绑定中定义。", "CONTEXT_FORMULA_DEPENDENCY_INVALID")
                deps[column["code"]] -= window_codes
        pending = {column["code"] for column in local}
        resolved_local: set[str] = set()
        while pending:
            progressed = False
            for code in list(pending):
                if deps[code].issubset(resolved_local):
                    pending.remove(code)
                    resolved_local.add(code)
                    progressed = True
            if not progressed:
                issue(prefix + ".columns", "行内公式存在循环依赖：" + "、".join(sorted(pending)), "CONTEXT_FORMULA_CYCLE")
                break
    return {"ok": not issues, "issues": issues, "dataset": spec["dataset"]}


def resolve_parameters(spec: dict[str, Any], supplied: dict[str, Any] | None) -> dict[str, str]:
    supplied = supplied or {}
    result: dict[str, str] = {}
    for parameter in spec.get("parameters") or []:
        code = parameter["code"]
        if code in supplied and supplied[code] is not None:
            value = str(supplied[code]).strip()
        else:
            value = str(parameter.get("default") or "").strip()
        if parameter.get("required") and not value:
            raise _bad(f"缺少必填参数：{parameter.get('label') or code}", "CONTEXT_PARAMETER_REQUIRED")
        result[code] = value
    unknown = sorted(set(supplied) - {p["code"] for p in spec.get("parameters") or []} - {k for k, v in supplied.items() if v is None})
    if unknown:
        raise _bad("存在未定义参数：" + "、".join(unknown), "CONTEXT_PARAMETER_UNKNOWN")
    return result


def _period_bounds(period: str) -> tuple[date, date]:
    if not isinstance(period, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise _bad("期间格式应为 YYYY-MM。", "PERIOD_INVALID")
    year, month = int(period[:4]), int(period[5:7])
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _order_specs(raw: Any) -> list[tuple[str, bool]]:
    result: list[tuple[str, bool]] = []
    for item in raw or [{"field": "seq", "direction": "asc"}]:
        if isinstance(item, str):
            result.append((item, True))
        elif isinstance(item, dict) and item.get("field"):
            result.append((str(item["field"]), str(item.get("direction") or "asc").lower() != "desc"))
    return result or [("seq", True)]


def _sort_rows(rows: list[dict[str, Any]], keyed: dict[str, dict[str, Any]], order: list[tuple[str, bool]]) -> list[dict[str, Any]]:
    result = sorted(rows, key=lambda row: str(row.get("__key__") or ""))
    for field, ascending in reversed(order):
        def sort_key(row: dict[str, Any]) -> tuple[int, Any]:
            value = keyed[row["__key__"]].get(field, row.get(field))
            if value is None:
                return (1, "")
            if isinstance(value, (date, datetime)):
                return (0, value.isoformat())
            if isinstance(value, Decimal):
                return (0, value)
            if isinstance(value, (int, float)):
                return (0, Decimal(str(value)))
            return (0, str(value))
        result.sort(key=sort_key, reverse=not ascending)
    return result


def _numeric_env(row: dict[str, Any], raw_fields: list[dict[str, str]], computed: dict[str, Any]) -> dict[str, Any]:
    env: dict[str, Any] = dict(row)
    for field in raw_fields:
        if is_numeric_format(field["format"]) and env.get(field["code"]) is None:
            env[field["code"]] = Decimal("0")
    env.update(computed)
    return env


def _eval(expression: str, env: dict[str, Any], label: str) -> Any:
    allowed = {key for key, value in env.items() if isinstance(value, (Decimal, int, float)) and not isinstance(value, bool)}
    try:
        return evaluate_expression(expression, env, allowed)
    except FormulaError as exc:
        raise _bad(f"列「{label}」计算失败：{exc.message}", "CONTEXT_FORMULA_EVALUATION") from exc


def _calendar_scope(source: dict[str, Any], period_end: date) -> list[dict[str, Any]]:
    """生成连续月份行（无事实的月份也保留），用于 GROUP BY 时间维度的表样。"""

    start_year, start_month = (int(part) for part in str(source["start"]).split("-"))
    end = str(source.get("end") or "throughPeriod")
    if end == "throughPeriod":
        end_year, end_month = period_end.year, period_end.month
    else:
        end_year, end_month = (int(part) for part in end.split("-"))
    result: list[dict[str, Any]] = []
    year, month = start_year, start_month
    while (year, month) <= (end_year, end_month):
        period_text = f"{year:04d}-{month:02d}"
        result.append({
            "__key__": f"calendar:{period_text}", "month_start": date(year, month, 1), "month_end": date(year, month, calendar.monthrange(year, month)[1]),
            "year": year, "month": month, "period": period_text, "month_index": len(result) + 1,
        })
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return result


def _aggregate_month(binding: dict[str, Any], calendar_row: dict[str, Any], raw_rows: list[dict[str, Any]], raw_fields: list[dict[str, str]], label: str) -> Any:
    """DAX SUMX/FILTER 的受控等价：按绑定日期字段取当月源行，对逐行表达式求值再聚合。"""

    op = binding.get("op") or "sum"
    start, end = calendar_row["month_start"], calendar_row["month_end"]
    date_field = binding.get("dateField")
    values: list[Decimal] = []
    count = 0
    for raw in raw_rows:
        when = raw.get(date_field)
        if isinstance(when, datetime):
            when = when.date()
        if not isinstance(when, date) or not (start <= when <= end):
            continue
        count += 1
        if op == "count":
            continue
        value = _eval(binding.get("expression") or "0", _numeric_env(raw, raw_fields, {}), label)
        if value is not None:
            values.append(Decimal(str(value)))
    if op == "count":
        return Decimal(count)
    if op == "sum":
        return sum(values, Decimal("0"))
    if not values:
        return None
    if op == "average":
        return sum(values, Decimal("0")) / Decimal(len(values))
    if op == "min":
        return min(values)
    if op == "max":
        return max(values)
    raise _bad(f"不支持的聚合操作：{op}", "CONTEXT_AGGREGATE_INVALID")


def _filter_value(row: dict[str, Any], condition: dict[str, Any], parameters: dict[str, str]) -> bool:
    field = condition.get("field")
    op = str(condition.get("op") or "eq")
    value = condition.get("value")
    if "param" in condition:
        value = parameters.get(str(condition["param"]), "")
    actual = row.get(field)
    if op == "eq":
        return str(_serialize(actual) or "") == str(value if value is not None else "")
    if op == "ne":
        return str(_serialize(actual) or "") != str(value if value is not None else "")
    if op == "in":
        return str(_serialize(actual) or "") in {str(x) for x in (value or [])}
    if op == "contains":
        return str(value or "") in str(actual or "")
    if actual is None or value is None or str(value) == "":
        return False
    try:
        if isinstance(actual, (date, datetime)):
            left, right = str(_serialize(actual)), str(value)[:10]
        elif isinstance(actual, (Decimal, int, float)):
            left, right = Decimal(str(actual)), Decimal(str(value))
        else:
            left, right = str(actual), str(value)
        return {"gt": left > right, "gte": left >= right, "lt": left < right, "lte": left <= right}[op]
    except Exception as exc:
        raise _bad(f"筛选条件不正确：{field}", "CONTEXT_FILTER_INVALID") from exc


def _monthly_pl_revenue(period: str, cache: dict[str, Decimal]) -> Decimal:
    if period not in cache:
        from .profit import ProfitRuntime
        value = ProfitRuntime(period).resolve("M", "主营业务收入", "本期")
        cache[period] = Decimal(str(value))
    return cache[period]


def evaluate(
    spec: dict[str, Any],
    period: str,
    *,
    parameters: dict[str, Any] | None = None,
    dataset_version: int | None = None,
    user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _plain_options(spec)
    period_start, period_end = _period_bounds(period)
    params = resolve_parameters(spec, parameters)
    dataset_code = spec["dataset"]
    dataset_meta = dataset_store.get_dataset(dataset_code, user)
    rows, target_version = dataset_store.materialize_rows(dataset_code, dataset_version, user=user)
    raw_fields = dataset_meta["fields"]
    primary_key = dataset_meta["primaryKey"]
    numeric_raw = {field["code"] for field in raw_fields if is_numeric_format(field["format"])}
    # DAX 风格的 [列编码] 在进入求值前统一为内部标签；不修改数据库中的原始定义。
    spec = copy.deepcopy(spec)
    all_column_codes = {column["code"] for region in spec["repeatRegions"] for column in region["columns"]}
    for region in spec["repeatRegions"]:
        for column in region["columns"]:
            binding = column["binding"]
            for key in ("expression", "numerator", "denominator"):
                if binding.get(key) is not None:
                    binding[key] = normalize_expression(binding[key], numeric_raw | all_column_codes)
    keyed: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(_serialize(row.get(primary_key)))
        row["__key__"] = key
        keyed[key] = row

    warnings: list[str] = []
    result_regions: dict[str, Any] = {}
    for region in spec["repeatRegions"]:
        region_id = region["id"]
        row_source = region.get("rowSource") or {}
        calendar_mode = row_source.get("kind") == "calendar"
        selection = region.get("selection") or {}
        date_field = selection.get("asOfField")
        range_mode = selection.get("range") or ("throughPeriod" if date_field else "all")
        if not calendar_mode and range_mode not in {"throughPeriod", "currentPeriod", "all"}:
            raise _bad(f"重复区 {region_id} range 不支持：{range_mode}")
        if not calendar_mode and date_field and date_field not in {f["code"] for f in raw_fields}:
            raise _bad(f"重复区 {region_id} 日期字段不存在：{date_field}")
        if calendar_mode:
            if row_source.get("grain") != "month":
                raise _bad(f"重复区 {region_id} 时间粒度目前只支持 month。", "CONTEXT_CALENDAR_INVALID")
            scope_rows = _calendar_scope(row_source, period_end)
            region_keyed = {row["__key__"]: row for row in scope_rows}
            order = _order_specs(region.get("orderBy")) if region.get("orderBy") else [("month_start", True)]
        else:
            scope_rows = list(rows)
            if date_field and range_mode in {"throughPeriod", "currentPeriod"}:
                scope_rows = [row for row in scope_rows if row.get(date_field) is not None and row[date_field] <= period_end]
            region_keyed = keyed
            order = _order_specs(region.get("orderBy"))
        sorted_scope = _sort_rows(scope_rows, region_keyed, order)

        columns = region["columns"]
        local_columns = [c for c in columns if c["binding"]["kind"] != "window"]
        window_columns = [c for c in columns if c["binding"]["kind"] == "window"]
        col_codes = {c["code"] for c in columns}
        deps: dict[str, set[str]] = {}
        for column in local_columns:
            binding = column["binding"]
            refs = set(REF_RE.findall(binding.get("expression") or "")) if binding["kind"] == "formula" else set()
            deps[column["code"]] = (refs & col_codes) - (set() if calendar_mode else numeric_raw) - {column["code"]}
        local_values: dict[str, dict[str, Any]] = {row["__key__"]: {} for row in sorted_scope}
        pl_cache: dict[str, Decimal] = {}
        # period_metric：日历行直接按月份取值；原始事实行保留 PL 的兼容映射（月内最后一行承载）。
        for column in local_columns:
            binding = column["binding"]
            if binding["kind"] != "period_metric":
                continue
            resolver = binding.get("resolver")
            if calendar_mode:
                for row in sorted_scope:
                    month = row["period"]
                    if resolver == "pl_main_revenue":
                        value: Any = _monthly_pl_revenue(month, pl_cache)
                    elif resolver == "funding_metric":
                        from .funding import FundingRuntime

                        try:
                            raw_value = FundingRuntime(month).resolve(str(binding.get("metric") or ""), str(binding.get("scope") or "本期"))
                            value = None if raw_value is None else Decimal(str(raw_value))
                        except ServiceError as exc:
                            if exc.code != "FUNDING_PERIOD_MISSING":
                                raise
                            value = None
                            note = f"资金模型缺少 {month} 数据，列「{column.get('header') or column['code']}」显示为空。"
                            if note not in warnings:
                                warnings.append(note)
                    else:
                        raise _bad(f"列 {column['code']} 不支持的期间度量：{resolver}", "CONTEXT_METRIC_INVALID")
                    local_values[row["__key__"]][column["code"]] = value
                deps[column["code"]] = set()
                continue
            if resolver != "pl_main_revenue":
                raise _bad(f"列 {column['code']} 不支持的期间度量：{resolver}", "CONTEXT_METRIC_INVALID")
            group_field = binding.get("dateField") or date_field or "confirm_date"
            last_by_month: dict[str, str] = {}
            for row in sorted_scope:
                when = row.get(group_field)
                if isinstance(when, (date, datetime)):
                    last_by_month[f"{when.year:04d}-{when.month:02d}"] = row["__key__"]
            for row in sorted_scope:
                local_values[row["__key__"]][column["code"]] = Decimal("0")
            for month, key in last_by_month.items():
                local_values[key][column["code"]] = _monthly_pl_revenue(month, pl_cache)
            deps[column["code"]] = set()

        pending = [c for c in local_columns if c["binding"]["kind"] != "period_metric"]
        for row in sorted_scope:
            key = row["__key__"]
            check: dict[str, Any] = {}
            pending_row = list(pending)
            while pending_row:
                progressed = False
                for column in list(pending_row):
                    code = column["code"]
                    binding = column["binding"]
                    if binding["kind"] == "formula" and not deps[code].issubset(local_values[key]):
                        continue
                    if binding["kind"] == "calendar_field":
                        field = binding.get("field")
                        if not calendar_mode or field not in CALENDAR_FIELDS:
                            raise _bad(f"列 {code} 不支持日历字段：{field}", "CONTEXT_FIELD_INVALID")
                        value = row.get(field)
                    elif binding["kind"] == "aggregate":
                        if not calendar_mode:
                            raise _bad(f"列 {code} 的 aggregate 只能用于日历重复区。", "CONTEXT_GROUP_INVALID")
                        value = _aggregate_month(binding, row, rows, raw_fields, column["header"])
                    elif binding["kind"] == "field":
                        field = binding.get("field")
                        if calendar_mode or field not in {f["code"] for f in raw_fields}:
                            raise _bad(f"列 {code} 引用了不存在字段：{field}", "CONTEXT_FIELD_INVALID")
                        value = row.get(field)
                    elif binding["kind"] == "constant":
                        raw = binding.get("value")
                        if raw not in (None, "") and is_numeric_format(column.get("format")):
                            try:
                                value = Decimal(str(raw))
                            except InvalidOperation:
                                value = None
                        else:
                            value = raw
                    else:
                        env = _numeric_env(row, [] if calendar_mode else raw_fields, local_values[key])
                        value = _eval(binding["expression"], env, column["header"])
                        if isinstance(value, (int, float)) and not isinstance(value, bool):
                            value = Decimal(str(value))
                    local_values[key][code] = value
                    check[code] = value
                    pending_row.remove(column)
                    progressed = True
                if not progressed:
                    names = "、".join(c["header"] for c in pending_row)
                    raise _bad(f"行内公式存在循环依赖：{names}", "CONTEXT_FORMULA_CYCLE")
            local_values[key].update(check)

        # 有序上下文：在完整 scopeRows 上按显式分区/排序累计，再映射回当前行。
        window_values: dict[str, dict[str, Any]] = {row["__key__"]: {} for row in sorted_scope}
        for column in window_columns:
            binding = column["binding"]
            op = binding["op"]
            partition_by = binding.get("partitionBy") or []
            window_order = _order_specs(binding.get("orderBy")) if binding.get("orderBy") else order
            window_rows = _sort_rows(scope_rows, region_keyed, window_order)
            state: dict[tuple[str, ...], dict[str, Any]] = defaultdict(lambda: {"sum": Decimal("0"), "count": 0, "num": Decimal("0"), "den": Decimal("0")})
            for row in window_rows:
                key = row["__key__"]
                env = _numeric_env(row, [] if calendar_mode else raw_fields, local_values[key])
                partition = tuple(str(_serialize(row.get(p)) if p in row else local_values[key].get(p)) for p in partition_by)
                bucket = state[partition]
                if op == "sum":
                    value = _eval(binding.get("expression") or "0", env, column["header"])
                    if value is not None:
                        bucket["sum"] += Decimal(str(value))
                    result_value: Any = bucket["sum"]
                elif op == "count":
                    if binding.get("expression") and _eval(binding["expression"], env, column["header"]) is None:
                        pass
                    else:
                        bucket["count"] += 1
                    result_value = Decimal(bucket["count"])
                else:
                    numerator = _eval(binding.get("numerator") or "0", env, column["header"])
                    denominator = _eval(binding.get("denominator") or "0", env, column["header"])
                    if numerator is not None:
                        bucket["num"] += Decimal(str(numerator))
                    if denominator is not None:
                        bucket["den"] += Decimal(str(denominator))
                    result_value = None if bucket["den"] == 0 else bucket["num"] / bucket["den"]
                window_values[key][column["code"]] = result_value

        output_rows = list(sorted_scope)
        if not calendar_mode and date_field and range_mode == "currentPeriod":
            output_rows = [row for row in output_rows if row.get(date_field) is not None and period_start <= row[date_field] <= period_end]
        elif not calendar_mode and date_field and range_mode == "all" and selection.get("withinPeriod"):
            output_rows = [row for row in output_rows if row.get(date_field) is not None and period_start <= row[date_field] <= period_end]
        for condition in ([] if calendar_mode else selection.get("filters") or []):
            output_rows = [row for row in output_rows if _filter_value(row, condition, params)]

        serialized_rows: list[dict[str, Any]] = []
        for row in output_rows:
            key = row["__key__"]
            merged = {**local_values[key], **window_values[key]}
            serialized: dict[str, Any] = {}
            for column in columns:
                value = merged.get(column["code"])
                if isinstance(value, Decimal) and column.get("format") == "integer" and value == value.to_integral_value():
                    value = int(value)
                else:
                    value = _serialize(value)
                serialized[column["code"]] = value
            serialized_rows.append(serialized)
        result_regions[region_id] = {
            "columns": [
                {key: column[key] for key in ("code", "header", "format", "width", "position", "export") if key in column}
                for column in columns
            ],
            "rows": serialized_rows,
            "rowCount": len(serialized_rows),
            "scopeRowCount": len(scope_rows),
            "rowKeys": [row["__key__"] for row in output_rows],
        }

    lookup_cells: list[dict[str, Any]] = []
    for cell in spec.get("lookupCells") or []:
        value_key = str(params.get(cell.get("parameter") or "", ""))
        match = keyed.get(value_key)
        found = match is not None and (cell.get("keyField") or primary_key) == primary_key
        if not found:
            warnings.append(f"LOOKUP「{cell.get('header') or cell.get('code')}」未找到发票号：{value_key or '（空）'}")
        value = match.get(cell.get("field")) if match is not None else None
        lookup_cells.append({"code": cell["code"], "header": cell.get("header") or cell["code"], "format": cell.get("format") or "text", "value": _serialize(value), "found": found})

    return {
        "mode": "preview", "templateCode": spec.get("code"), "templateName": spec.get("name"),
        "period": period, "datasetCode": dataset_code, "datasetVersion": target_version,
        "parameters": params, "regions": result_regions, "lookupCells": lookup_cells, "warnings": warnings,
        "pipeline": [
            {"step": "resolveDataset", "detail": f"{dataset_code} @ v{target_version}", "rowCount": len(rows)},
            {"step": "periodContext", "detail": f"{period_start.isoformat()} 至 {period_end.isoformat()}", "rowCount": sum(r["scopeRowCount"] for r in result_regions.values())},
            {"step": "contextMeasures", "detail": "行内公式 → 期间度量 → 有序累计 → 输出行集筛选 → 展示列", "rowCount": sum(r["rowCount"] for r in result_regions.values())},
        ],
    }


def to_workbook(result: dict[str, Any], spec: dict[str, Any]) -> tuple[bytes, str]:
    """输出 Excel。带旧上报模板的 spec 沿用其版式；其余生成通用表样。"""

    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from copy import copy
    import io
    from ..config import settings

    period = result["period"]
    export = spec.get("export") or {}
    region_id = export.get("region") or spec["repeatRegions"][0]["id"]
    region_result = result["regions"][region_id]
    region_spec = next(r for r in spec["repeatRegions"] if r["id"] == region_id)
    rows = region_result["rows"]
    template_file = export.get("templateFile")
    if template_file:
        try:
            path = resolve_template_workbook(template_file)
        except FileNotFoundError as exc:
            raise _bad(f"导出模板不存在：{template_file}", "CONTEXT_EXPORT_TEMPLATE_MISSING") from exc
        except ValueError as exc:
            raise _bad(str(exc), "CONTEXT_EXPORT_TEMPLATE_INVALID") from exc
        wf = load_workbook(path, data_only=False)
        ws = wf.worksheets[int(export.get("sheetIndex") or 1)]
        start = int(export.get("startRow") or region_spec.get("startRow") or 7)
        template_rows = [c for c in region_spec["columns"] if c.get("export", True)]
        last_old = ws.max_row
        last_row = last_old
        # 模板历史缓存行可能少于本次输出；找最后一个有样式的数据行。
        while last_row > start and all(ws.cell(last_row, c).value is None for c in range(1, ws.max_column + 1)):
            last_row -= 1
        style_row = max(last_row, start)
        styles = {c: copy(ws.cell(style_row, c)._style) for c in range(1, ws.max_column + 1)}
        fallback_style = styles.get(ws.max_column)
        row_height = ws.row_dimensions[style_row].height
        ws.delete_rows(start, max(0, last_old - start + 1))
        for i, row in enumerate(rows):
            rr = start + i
            for column in template_rows:
                position = int(column.get("position") or 0)
                if not position:
                    raise _bad(f"导出模板需要列 {column['code']} 的 position。", "CONTEXT_EXPORT_POSITION_MISSING")
                cell = ws.cell(rr, position)
                value = row.get(column["code"])
                if isinstance(value, str) and is_numeric_format(column.get("format")) and value not in ("", "—"):
                    try:
                        value = Decimal(value)
                    except InvalidOperation:
                        pass
                if isinstance(value, Decimal):
                    value = float(value)
                if isinstance(value, str):
                    value = excel_safe_text(value)
                cell.value = value
                # 固定上报模板只对已有列定义了版式；超出模板的附加列使用末尾列样式，至少保证可导出。
                cell._style = copy(styles.get(position, fallback_style))
                if column.get("format") == "date" and isinstance(value, str):
                    try:
                        cell.value = date.fromisoformat(value[:10])
                    except ValueError:
                        pass
                elif is_numeric_format(column.get("format")):
                    cell.number_format = FORMATS[column["format"]]
            if row_height:
                ws.row_dimensions[rr].height = row_height
        wf.properties.title = str(spec.get("name") or region_id)
        wf.properties.description = f"Dataset {result['datasetCode']} v{result['datasetVersion']} · 上下文表样 {result.get('templateVersion', 'draft')}"
        out = io.BytesIO()
        wf.save(out)
        name = str(export.get("filenamePattern") or (str(spec.get("name") or region_id) + "_{period}")).replace("{period}", period)
        return out.getvalue(), name + ".xlsx"

    # 通用最小导出：标题 + 列头 + 重复区行。
    wb = Workbook()
    ws = wb.active
    ws.title = str(spec.get("name") or "上下文表样")[:31]
    headers = [c for c in region_spec["columns"] if c.get("export", True)]
    ws.cell(1, 1, spec.get("name") or "上下文表样").font = Font(bold=True, size=15, color="FFFFFF")
    ws.cell(1, 1).fill = PatternFill("solid", fgColor="173F66")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    ws.cell(1, 1).alignment = Alignment(horizontal="center", vertical="center")
    thin = Side(style="thin", color="B7C7DA")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for index, column in enumerate(headers, start=1):
        cell = ws.cell(2, index, column["header"])
        cell.font = Font(bold=True, color="234B72")
        cell.fill = PatternFill("solid", fgColor="EAF3FC")
        cell.border = border
        ws.column_dimensions[cell.column_letter].width = max(10, min(50, float(column.get("width") or 130) / 7))
    for r_index, row in enumerate(rows, start=3):
        for c_index, column in enumerate(headers, start=1):
            value = row.get(column["code"])
            if isinstance(value, str) and column.get("format") == "date":
                try:
                    value = date.fromisoformat(value[:10])
                except ValueError:
                    pass
            elif isinstance(value, str) and is_numeric_format(column.get("format")) and value not in ("", "—"):
                try:
                    value = float(Decimal(value))
                except InvalidOperation:
                    pass
            cell = ws.cell(r_index, c_index, excel_safe_text(value))
            cell.number_format = FORMATS.get(column.get("format", "number2"), "@")
            cell.border = border
    wb.properties.description = f"Dataset {result['datasetCode']} v{result['datasetVersion']}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue(), f"{spec.get('name') or region_id}_{period}.xlsx"
