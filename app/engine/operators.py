from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import cmp_to_key
from typing import Any

from .errors import EngineError
from .frames import Frame


def join_frames(
    left: Frame,
    right: Frame,
    *,
    how: str = "left",
    on: list[list[str]] | None = None,
) -> tuple[Frame, str]:
    if how not in ("left", "inner"):
        raise EngineError(f"不支持的关联方式：{how}", "UNSUPPORTED_JOIN")
    if not on:
        raise EngineError("关联步骤缺少关联键", "JOIN_KEY_MISSING")
    for pair in on:
        if len(pair) != 2:
            raise EngineError("关联键定义格式不正确", "JOIN_KEY_INVALID")
        if pair[0] not in left.columns or pair[1] not in right.columns:
            raise EngineError(f"关联键不存在：{pair[0]} / {pair[1]}", "JOIN_KEY_INVALID")

    right_keys = {pair[1] for pair in on}
    carry = [column for column in right.columns if column not in right_keys]
    collisions = [column for column in carry if column in left.columns]
    if collisions:
        raise EngineError(
            "关联后出现重复字段：" + "、".join(collisions), "JOIN_COLUMN_COLLISION"
        )

    def make_key(row: dict[str, Any], fields: list[str]) -> tuple[Any, ...] | None:
        values = tuple(row.get(field) for field in fields)
        if any(value is None for value in values):
            return None
        return values

    left_fields = [pair[0] for pair in on]
    right_fields = [pair[1] for pair in on]
    index: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in right.rows:
        key = make_key(row, right_fields)
        if key is not None:
            index.setdefault(key, []).append(row)

    output: list[dict[str, Any]] = []
    matched_left = 0
    for row in left.rows:
        key = make_key(row, left_fields)
        matches = index.get(key, []) if key is not None else []
        if matches:
            matched_left += 1
            for match in matches:
                merged = dict(row)
                for column in carry:
                    merged[column] = match.get(column)
                output.append(merged)
        elif how == "left":
            merged = dict(row)
            for column in carry:
                merged[column] = None
            output.append(merged)

    lineage = _merge_lineage(left.lineage, right.lineage)
    notes = _dedupe(left.notes + right.notes)
    message = (
        f"左表 {len(left.rows)} 行，右表 {len(right.rows)} 行；"
        f"匹配 {matched_left} 行，输出 {len(output)} 行"
    )
    return Frame(left.columns + carry, output, lineage, notes), message


def derive_frame(frame: Frame, calculations: list[dict[str, Any]]) -> tuple[Frame, str]:
    rows = [dict(row) for row in frame.rows]
    columns = list(frame.columns)
    available = set(columns)
    for calculation in calculations:
        name = str(calculation.get("name", "")).strip()
        op = calculation.get("op")
        if not name:
            raise EngineError("派生字段缺少名称", "DERIVE_NAME_MISSING")
        is_new = name not in available
        if is_new:
            columns.append(name)
            available.add(name)
        if op == "ratio":
            numerator, denominator = calculation.get("numerator"), calculation.get("denominator")
            _ensure_available(available, [numerator, denominator])
            for row in rows:
                top, bottom = row.get(numerator), row.get(denominator)
                if top is None or bottom is None or Decimal(bottom) == 0:
                    row[name] = None
                else:
                    value = (Decimal(top) / Decimal(bottom)).quantize(
                        Decimal("0.000001"), rounding=ROUND_HALF_UP
                    )
                    row[name] = value
        elif op == "subtract":
            left_key, right_key = calculation.get("left"), calculation.get("right")
            _ensure_available(available, [left_key, right_key])
            for row in rows:
                a, b = row.get(left_key), row.get(right_key)
                row[name] = None if a is None or b is None else Decimal(a) - Decimal(b)
        elif op == "classify":
            source_key = calculation.get("input")
            _ensure_available(available, [source_key])
            rules = calculation.get("rules", [])
            for row in rows:
                value = row.get(source_key)
                if value is None:
                    row[name] = calculation.get("missing", "—")
                    continue
                label = calculation.get("default", "—")
                for rule in rules:
                    if "gte" in rule and Decimal(value) >= _decimal(rule["gte"]):
                        label = rule["label"]
                        break
                    if "lt" in rule and Decimal(value) < _decimal(rule["lt"]):
                        label = rule["label"]
                        break
                row[name] = label
        else:
            raise EngineError(f"不支持的派生运算：{op}", "DERIVE_UNSUPPORTED")
    return Frame(columns, rows, list(frame.lineage), list(frame.notes)), f"新增/更新 {len(calculations)} 个派生字段"


def sort_frame(
    frame: Frame, order_by: list[dict[str, Any]] | None
) -> tuple[Frame, str]:
    specs: list[tuple[str, bool]] = []
    for item in order_by or []:
        field = item.get("field")
        if field not in frame.columns:
            raise EngineError(f"排序字段不存在：{field}", "SORT_FIELD_MISSING")
        specs.append((field, str(item.get("direction", "asc")).lower() == "desc"))
    if not specs:
        return Frame(list(frame.columns), [dict(row) for row in frame.rows], list(frame.lineage), list(frame.notes)), "无需排序"

    def compare(left: dict[str, Any], right: dict[str, Any]) -> int:
        for field, descending in specs:
            a, b = left.get(field), right.get(field)
            if a is None and b is None:
                continue
            if a is None:
                return 1
            if b is None:
                return -1
            if a == b:
                continue
            result = -1 if a < b else 1
            return -result if descending else result
        return 0

    ordered = sorted((dict(row) for row in frame.rows), key=cmp_to_key(compare))
    return Frame(list(frame.columns), ordered, list(frame.lineage), list(frame.notes)), f"按 {len(specs)} 个字段排序"


def filter_frame(
    frame: Frame, conditions: list[dict[str, Any]] | None, params: dict[str, Any]
) -> tuple[Frame, str]:
    active: list[tuple[list[str], str, str]] = []
    for condition in conditions or []:
        param_name = condition.get("param")
        raw_value = params.get(param_name)
        if raw_value is None or str(raw_value).strip() == "":
            continue
        fields = condition.get("fields") or []
        if not fields:
            raise EngineError("筛选条件缺少字段", "FILTER_FIELDS_MISSING")
        for field in fields:
            if field not in frame.columns:
                raise EngineError(f"筛选字段不存在：{field}", "FILTER_FIELD_MISSING")
        active.append((fields, str(condition.get("op", "contains")), str(raw_value).strip().casefold()))

    if not active:
        return Frame(list(frame.columns), [dict(row) for row in frame.rows], list(frame.lineage), list(frame.notes)), "未设置筛选条件"

    def matches(row: dict[str, Any]) -> bool:
        for fields, op, wanted in active:
            values = [row.get(field) for field in fields]
            if op == "contains":
                if not any(value is not None and wanted in str(value).casefold() for value in values):
                    return False
            elif op == "equals":
                if not any(value is not None and str(value).casefold() == wanted for value in values):
                    return False
            else:
                raise EngineError(f"不支持的筛选方式：{op}", "FILTER_UNSUPPORTED")
        return True

    rows = [dict(row) for row in frame.rows if matches(row)]
    return Frame(list(frame.columns), rows, list(frame.lineage), list(frame.notes)), f"匹配 {len(rows)} 行"


def _ensure_fields(frame: Frame, fields: list[Any]) -> None:
    for field in fields:
        if field not in frame.columns:
            raise EngineError(f"字段不存在：{field}", "FIELD_MISSING")


def _ensure_available(available: set[str], fields: list[Any]) -> None:
    for field in fields:
        if field not in available:
            raise EngineError(f"字段不存在：{field}", "FIELD_MISSING")


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise EngineError(f"无法解析数值阈值：{value}", "BAD_DECIMAL") from exc


def _merge_lineage(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for group in groups:
        for item in group:
            key = (item.get("kind"), item.get("name"), item.get("version"), item.get("detail"))
            if key not in seen:
                seen.add(key)
                result.append(dict(item))
    return result


def _dedupe(notes: list[str]) -> list[str]:
    result: list[str] = []
    for note in notes:
        if note not in result:
            result.append(note)
    return result
