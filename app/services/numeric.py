"""Unified decimal parsing, validation and formatting limits.

All user-supplied numeric paths use this module so precision, NaN/Infinity and
extremely large exponent values are handled consistently before Decimal is
converted to a plain fixed-point string.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


NUMBER_FORMATS = frozenset({f"number{i}" for i in range(9)})
NUMERIC_FORMATS = frozenset({"integer", "percent"} | NUMBER_FORMATS)
MAX_SIGNIFICANT_DIGITS = 38
MAX_ADJUSTED_EXPONENT = 24
MIN_ADJUSTED_EXPONENT = -18


def is_numeric_format(fmt: str | None) -> bool:
    return str(fmt or "") in NUMERIC_FORMATS


def parse_decimal(raw: Any) -> Decimal:
    """Parse a finite Decimal and reject values that would explode formatting."""

    if isinstance(raw, bool) or raw is None:
        raise ValueError("必须是数字")
    text = str(raw).strip().replace(",", "").replace("，", "")
    if not text or len(text) > 80:
        raise ValueError("数字为空或过长")
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("应为有效数字") from exc
    if not value.is_finite():
        raise ValueError("必须是有限数字")
    if value != 0:
        digits = len(value.as_tuple().digits)
        adjusted = value.adjusted()
        if digits > MAX_SIGNIFICANT_DIGITS:
            raise ValueError(f"有效数字最多 {MAX_SIGNIFICANT_DIGITS} 位")
        if adjusted > MAX_ADJUSTED_EXPONENT or adjusted < MIN_ADJUSTED_EXPONENT:
            raise ValueError("数值量级超出允许范围")
    return value


def canonical_decimal(value: Any) -> str:
    """Return a compact fixed-point string without relying on huge exponent expansion."""

    number = parse_decimal(value) if not isinstance(value, Decimal) else value
    if not number.is_finite():
        raise ValueError("必须是有限数字")
    if number == 0:
        return "0"
    normalized = number.normalize()
    digits = len(normalized.as_tuple().digits)
    adjusted = normalized.adjusted()
    if digits > MAX_SIGNIFICANT_DIGITS or adjusted > MAX_ADJUSTED_EXPONENT or adjusted < MIN_ADJUSTED_EXPONENT:
        raise ValueError("数值量级或有效位数超出允许范围")
    # At most 38 significant digits and an adjusted exponent in [-18, 24], so this is bounded.
    return format(normalized, "f")
