from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.formula import FormulaError, evaluate_expression, validate_expression


def test_controlled_compare_if_round_and_text_constants():
    assert evaluate_expression('IF(3 > 2, "增加", "减少")', {}, set()) == "增加"
    assert evaluate_expression('IF(3 <= 2, "增加", "减少")', {}, set()) == "减少"
    assert evaluate_expression('IF(3 == 3, 10, 20) / 2', {}, set()) == Decimal("5")
    assert evaluate_expression('IF(3 != 3, 10, 20)', {}, set()) == Decimal("20")
    assert evaluate_expression('ABS(-12.345)', {}, set()) == Decimal("12.345")
    assert evaluate_expression('ROUND(1234.565, 2)', {}, set()) == Decimal("1234.57")
    assert evaluate_expression('ROUND(-1234.565, 2)', {}, set()) == Decimal("-1234.57")
    assert evaluate_expression('ROUND(1234.5, 0)', {}, set()) == Decimal("1235")
    assert evaluate_expression('MAX(3, 8, 5) + MIN(3, 8, 5)', {}, set()) == Decimal("11")
    with pytest.raises(FormulaError):
        evaluate_expression('IF(1 > 2, "增加", "减少") + 1', {}, set())
    for bad in ('EVALUATE("1+1")', 'ROUND(1)', 'IF(1,2)', '1 & 2'):
        with pytest.raises(FormulaError):
            validate_expression(bad, set())
    with pytest.raises(FormulaError):
        evaluate_expression("ROUND(1, 20)", {}, set())
