"""全局损益月度语义模型：PL("主营业务收入","本年累计")，仅 示范账套并从 Entries 凭证实时计算。"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .errors import ServiceError
from .ledger import LedgerRuntime, normalize_currency


METRICS: dict[str, tuple[str, ...]] = {
    "主营业务收入": ("6001",),
    "其他业务收入": ("6051",),
    "营业外收入": ("6301",),
    "营业收入": ("6001", "6051"),
    "主营业务成本": ("6401",),
    "研发费用": ("6606",),
    "财务费用": ("6603",),
    "管理费用": ("6602",),
    "税金及附加": ("6403",),
    "信用减值损失": ("6702",),
    "资产减值损失": ("6701",),
    "所得税费用": ("6801",),
    "资产处置损益": ("6115",),
}
SCOPES = {"本期", "本年累计", "上年同期", "项目开累"}
EXPENSE_CODES = ("6401", "6606", "6603", "6602", "6403", "6702", "6701", "6115")


class ProfitRuntime:
    def __init__(self, period: str):
        self.period = period
        self.ym = int(period.replace("-", ""))
        self._ledger: LedgerRuntime | None = None
        self._monthly_by_book: dict[str, list[tuple[int, str, str, Decimal, Decimal]]] = {}
        self._cache: dict[tuple[str, str, str, str], Decimal] = {}

    def _rows(self, book: str) -> list[tuple[int, str, str, Decimal, Decimal]]:
        if self._ledger is None:
            self._ledger = LedgerRuntime(self.period)
        book_code = str(book or "M").strip().upper()
        if book_code not in self._monthly_by_book:
            self._monthly_by_book[book_code] = self._ledger._monthly(book_code, {})
        return self._monthly_by_book[book_code]

    def _scope_bounds(self, scope: str) -> tuple[int, int]:
        if scope == "本期":
            return self.ym, self.ym
        if scope == "本年累计":
            return (self.ym // 100) * 100 + 1, self.ym
        if scope == "上年同期":
            return (self.ym // 100 - 1) * 100 + 1, (self.ym // 100 - 1) * 100 + (self.ym % 100)
        if scope == "项目开累":
            return 0, self.ym
        raise ServiceError('PL 的期间口径只能是 "本期"、"本年累计"、"上年同期" 或 "项目开累"。', code="PL_SCOPE_INVALID", status=422)

    def _sum_credit(self, book: str, codes: tuple[str, ...], scope: str, currency: str = "") -> Decimal:
        start, end = self._scope_bounds(scope)
        currency_filter = normalize_currency(currency)
        total = Decimal("0")
        for ym, acct, cur, _d, credit in self._rows(book):
            if start <= ym <= end and any(acct.startswith(code) for code in codes):
                if currency_filter and cur != currency_filter:
                    continue
                total += credit
        return total

    def resolve(self, book: str | None = None, metric: str | None = None, scope: str | None = None, currency: str | None = None) -> Decimal:
        # Backward compatibility: older formulas called resolve("M", metric, scope, ...).
        # New canonical calls and formulas always operate on M only.
        if scope is None and metric is not None:
            book, metric, scope = "M", book, metric
        book_code = str(book or "M").strip().upper()
        if book_code not in {"", "M"}:
            raise ServiceError(f"PL 仅支持 示范账套（NEW2021–NEW2026），不再支持账套：{book}。", code="PL_BOOK_INVALID", status=422)
        book_code = "M"
        if not metric or scope is None:
            raise ServiceError("PL 需要损益指标和期间口径。", code="PL_ARGUMENT_INVALID", status=422)
        if scope not in SCOPES:
            raise ServiceError('PL 的期间口径只能是 "本期"、"本年累计"、"上年同期" 或 "项目开累"。', code="PL_SCOPE_INVALID", status=422)
        currency_filter = normalize_currency(currency)
        key = (book_code, metric, scope, currency_filter)
        if key in self._cache:
            return self._cache[key]
        if metric in METRICS:
            value = self._sum_credit(book_code, METRICS[metric], scope, currency_filter)
        elif metric == "利润总额":
            revenue = self._sum_credit(book_code, ("6001", "6051", "6301"), scope, currency_filter)
            expenses = sum((self._sum_credit(book_code, (code,), scope, currency_filter) for code in EXPENSE_CODES), Decimal("0"))
            value = revenue - expenses
        else:
            raise ServiceError(f"PL 没有指标：{metric}。", code="PL_METRIC_NOT_FOUND", status=422)
        value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self._cache[key] = value
        return value
