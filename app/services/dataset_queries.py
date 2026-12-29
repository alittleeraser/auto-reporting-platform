"""固定表样的受控数据集具名查询：只读、版本固定、声明式聚合，不执行用户 SQL。"""
from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .errors import ServiceError
from .formula import FormulaError
from .numeric import is_numeric_format

QUERY_CODE_RE = re.compile(r"^dq_[a-z0-9_]{2,50}$")
AGGREGATIONS = {"sum": "求和 SUM", "avg": "平均 AVG", "min": "最小 MIN", "max": "最大 MAX", "count": "非空计数 COUNT"}
PERIODS = {"currentPeriod": "本期", "yearToDate": "本年累计", "upToPeriod": "截止本期末", "all": "全部数据"}
OPS = {"eq": "等于", "ne": "不等于", "gt": "大于", "gte": "大于等于", "lt": "小于", "lte": "小于等于", "contains": "包含文字"}


def _bad(message: str, code: str = "DATASET_QUERY_INVALID") -> ServiceError:
    return ServiceError(message, code=code, status=422)


def _source_dataset(code: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    from . import dataset_store

    try:
        detail = dataset_store.get_dataset(code, user)
    except ServiceError as exc:
        if exc.code in {"WORKSPACE_ACCESS_DENIED", "WORKSPACE_READ_ONLY"}:
            raise
        raise _bad(f"数据集查询引用了不存在的数据集：{code}") from exc
    if int(detail.get("currentVersion") or 0) < 1:
        raise _bad(f"数据集 {code} 还没有已导入的版本，不能创建汇总查询。")
    return detail


def normalize_queries(raw: Any, *, user: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """规范化查询定义；数据集版本首次创建时固定，后续保存草稿保持原固定版本。"""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 30:
        raise _bad("数据集具名查询必须是最多30项的数组。")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise _bad(f"第{index}个数据集查询格式不正确。")
        code = str(item.get("code") or "").strip()
        if not QUERY_CODE_RE.match(code) or code in seen:
            raise _bad(f"第{index}个数据集查询编码应为 dq_ 开头的小写字母/数字/下划线，且不可重复。")
        seen.add(code)
        name = str(item.get("name") or "").strip()
        if not name or len(name) > 80:
            raise _bad(f"数据集查询 {code} 的名称不能为空且不超过80字符。")
        dataset_code = str(item.get("dataset") or "").strip()
        detail = _source_dataset(dataset_code, user)
        fields = {f["code"]: f for f in detail["fields"]}
        metric = str(item.get("metric") or "").strip()
        if metric not in fields or not is_numeric_format(fields[metric]["format"]):
            raise _bad(f"数据集查询 {code} 的汇总指标必须是该数据集的数值字段。")
        agg = str(item.get("aggregation") or "sum").strip().lower()
        if agg not in AGGREGATIONS:
            raise _bad(f"数据集查询 {code} 的聚合方式不支持。")
        period_mode = str(item.get("periodMode") or "currentPeriod").strip()
        if period_mode not in PERIODS:
            raise _bad(f"数据集查询 {code} 的期间方式不支持。")
        date_field = str(item.get("dateField") or "").strip()
        if date_field and (date_field not in fields or fields[date_field]["format"] != "date"):
            raise _bad(f"数据集查询 {code} 的期间日期字段不是日期类型。")
        if period_mode != "all" and not date_field:
            raise _bad(f"数据集查询 {code} 选择按报告期间筛选时必须指定日期字段。")
        version = item.get("datasetVersion")
        current_version = int(detail["currentVersion"])
        if version is None:
            version = current_version
        try:
            version = int(version)
        except (TypeError, ValueError) as exc:
            raise _bad(f"数据集查询 {code} 的固定版本不正确。") from exc
        if version < 1 or version > current_version:
            raise _bad(f"数据集查询 {code} 固定的数据集版本 v{version} 不存在。")
        raw_filters = item.get("filters") or []
        if not isinstance(raw_filters, list) or len(raw_filters) > 8:
            raise _bad(f"数据集查询 {code} 最多支持8个筛选条件（AND）。")
        filters: list[dict[str, str]] = []
        for condition in raw_filters:
            if not isinstance(condition, dict):
                raise _bad(f"数据集查询 {code} 的筛选条件格式不正确。")
            field = str(condition.get("field") or "").strip()
            op = str(condition.get("op") or "eq").strip()
            value = str(condition.get("value") if condition.get("value") is not None else "").strip()
            if field not in fields or op not in OPS or not value or len(value) > 120:
                raise _bad(f"数据集查询 {code} 的筛选字段、操作或值不正确。")
            fmt = fields[field]["format"]
            if op == "contains" and fmt != "text":
                raise _bad(f"数据集查询 {code}：只有文本字段可使用“包含”。")
            if is_numeric_format(fmt):
                try:
                    Decimal(value)
                except InvalidOperation as exc:
                    raise _bad(f"数据集查询 {code}：筛选字段 {field} 应填数字。") from exc
            if fmt == "date":
                try:
                    date.fromisoformat(value)
                except ValueError as exc:
                    raise _bad(f"数据集查询 {code}：日期筛选值应为 YYYY-MM-DD。") from exc
            filters.append({"field": field, "op": op, "value": value})
        result.append({"code": code, "name": name, "description": str(item.get("description") or "").strip()[:300], "dataset": dataset_code, "datasetVersion": version, "metric": metric, "aggregation": agg, "dateField": date_field, "periodMode": period_mode, "filters": filters})
    return result


def _bounds(period: str) -> tuple[date | None, date | None]:
    try:
        year, month = int(period[:4]), int(period[5:7])
        start = date(year, month, 1)
        end = date(year, month, calendar.monthrange(year, month)[1])
        return start, end
    except Exception as exc:
        raise FormulaError("数据集查询的报告期间不正确。", "DATASET_QUERY_PERIOD_INVALID") from exc


def _matches(row: dict[str, Any], fields: dict[str, dict[str, str]], condition: dict[str, str]) -> bool:
    field = condition["field"]
    fmt = fields[field]["format"]
    raw = row.get(field)
    if raw is None:
        return False
    op, value = condition["op"], condition["value"]
    if is_numeric_format(fmt):
        actual, expected = Decimal(str(raw)), Decimal(value)
    elif fmt == "date":
        actual = raw if isinstance(raw, date) else date.fromisoformat(str(raw)[:10])
        expected = date.fromisoformat(value)
    else:
        actual, expected = str(raw), value
    if op == "eq": return actual == expected
    if op == "ne": return actual != expected
    if op == "gt": return actual > expected
    if op == "gte": return actual >= expected
    if op == "lt": return actual < expected
    if op == "lte": return actual <= expected
    if op == "contains": return expected.casefold() in actual.casefold()
    return False


def evaluate_query(definition: dict[str, Any], period: str, *, user: dict[str, Any] | None = None) -> Decimal | None:
    """只对固定数据集版本执行允许的聚合/期间/AND筛选；错误转为可读公式错误。"""
    from . import dataset_store

    try:
        detail = dataset_store.get_dataset(str(definition["dataset"]), user)
        fields = {f["code"]: f for f in detail["fields"]}
        rows, _ = dataset_store.materialize_rows(str(definition["dataset"]), int(definition["datasetVersion"]), user=user)
    except ServiceError as exc:
        raise FormulaError(f"数据集查询 {definition.get('code')} 的数据来源不可用：{exc.message}", "DATASET_QUERY_DATASET_UNAVAILABLE") from exc
    date_field = definition.get("dateField") or ""
    start, end = _bounds(period)
    mode = definition.get("periodMode") or "currentPeriod"
    if mode == "yearToDate": start = date(end.year, 1, 1)
    elif mode in {"all", "upToPeriod"}: start = None
    if mode == "all": end = None
    selected: list[Decimal] = []
    for row in rows:
        if mode != "all":
            dv = row.get(date_field) if date_field else None
            if not isinstance(dv, date): continue
            if start is not None and dv < start: continue
            if end is not None and dv > end: continue
        if not all(_matches(row, fields, c) for c in definition.get("filters") or []): continue
        raw = row.get(definition["metric"])
        if raw is not None and str(raw).strip() != "": selected.append(Decimal(str(raw)))
    agg = definition.get("aggregation") or "sum"
    if agg == "count": return Decimal(len(selected))
    if not selected:
        return Decimal(0) if agg == "sum" else None
    if agg == "sum": return sum(selected, Decimal(0))
    if agg == "avg": return sum(selected, Decimal(0)) / Decimal(len(selected))
    if agg == "min": return min(selected)
    if agg == "max": return max(selected)
    raise FormulaError("不支持的数据集聚合方式。", "DATASET_QUERY_AGGREGATION_INVALID")
