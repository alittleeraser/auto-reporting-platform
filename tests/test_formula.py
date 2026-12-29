from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.formula import (
    FormulaError,
    evaluate_expression,
    expression_references,
    validate_expression,
)
from app.services.template_metrics import format_value


def test_formula_arithmetic_references_and_functions():
    expression = "({{target}} - {{actual}}) / {{target}} + {{bonus}} * 2"
    refs = expression_references(expression)
    assert refs == {"target", "actual", "bonus"}
    value = evaluate_expression(
        expression,
        {"target": Decimal("100"), "actual": Decimal("80"), "bonus": Decimal("0.05")},
        refs,
    )
    assert value == Decimal("0.30")
    assert evaluate_expression("abs({{a}}) + min({{a}}, {{b}})", {"a": Decimal("-2"), "b": Decimal("3")}, {"a", "b"}) == Decimal("0")
    assert evaluate_expression("safe_divide({{a}}, {{b}})", {"a": Decimal("1"), "b": Decimal("0")}, {"a", "b"}) is None


def test_formula_is_controlled_whitelist():
    with pytest.raises(FormulaError) as unknown:
        validate_expression("{{data_actual_total}} + {{not_exists}}", {"data_actual_total"})
    assert "不可用" in unknown.value.message
    for unsafe in (
        "data_actual_total + 1",
        "__import__('os').system('echo x')",
        "{{a}} ** 2",
        "[x for x in {{a}}]",
        "sum({{a}})",
        "abs({{a}}, {{b}})",
    ):
        with pytest.raises(FormulaError):
            validate_expression(unsafe, {"a", "b"})


def test_formula_handles_missing_zero_division_and_text():
    assert evaluate_expression("{{a}} + 1", {"a": None}, {"a"}) is None
    with pytest.raises(FormulaError) as zero:
        evaluate_expression("{{a}} / {{b}}", {"a": Decimal("1"), "b": Decimal("0")}, {"a", "b"})
    assert zero.value.code == "FORMULA_DIVIDE_BY_ZERO"
    with pytest.raises(FormulaError):
        evaluate_expression("{{a}} + 1", {"a": "2026年11月"}, {"a"})


def test_display_formats_round_only_at_output():
    assert format_value(Decimal("0.927854690"), "percent") == "92.79%"
    assert format_value(Decimal("-3162.85"), "wan") == "-3,162.85"
    assert format_value(Decimal("12"), "integer") == "12"
    assert format_value(None, "wan") == "—"
    assert format_value("2026年11月", "text") == "2026年11月"
