"""全局收业主款语义模型：COLLECT("指标", "本期|本年累计|项目开累")。"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from .. import db
from .errors import ServiceError


SCOPES = {"本期", "本年累计", "项目开累"}
CONFIRM_METRICS = {"确认进度含税", "确认进度不含税", "增值税额", "履约保证金", "预付款抵扣", "确认含税人民币", "确认不含税人民币", "发票张数", "履约保证金人民币"}
RECEIPT_METRICS = {"实收进度款不含税", "实收增值税", "实收金额含税", "实收含税人民币", "实收不含税人民币", "预付款收款人民币", "进度款收款人民币", "预付款抵扣人民币", "汇兑损益含税"}
METRICS = CONFIRM_METRICS | RECEIPT_METRICS


class OwnerCollectionRuntime:
    def __init__(self, period: str):
        self.year, self.month = (int(part) for part in period.split("-")[:2])
        self.period = period
        self._rows: list[dict] | None = None

    def _load(self) -> list[dict]:
        if self._rows is None:
            with db.meta_connection(autocommit=True) as conn:
                cur = conn.cursor()
                cur.execute("SELECT invoice_no, confirm_date, receipt_date, confirm_rate_frozen, receipt_rate_frozen, vat_rate, historical_rate, owner_fine_rub, confirmed_gross_rub, eff_net, eff_vat, eff_retention, eff_prepay1, eff_prepay2, eff_prepay3, makeup_prepay_offset_rub, eff_received_net, eff_received_vat, eff_received_gross FROM dbo.vw_owner_collection_invoice_calc")
                cols = [col[0] for col in cur.description]
                self._rows = [dict(zip(cols, row)) for row in cur.fetchall()]
        return self._rows

    def _bounds(self, scope: str) -> tuple[date, date]:
        if scope not in SCOPES:
            raise ServiceError('COLLECT 的期间口径只能是 "本期"、"本年累计" 或 "项目开累"。', code="COLLECT_SCOPE_INVALID", status=422)
        end = date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])
        if scope == "本期":
            return date(self.year, self.month, 1), end
        if scope == "本年累计":
            return date(self.year, 1, 1), end
        return date(1900, 1, 1), end

    def resolve(self, metric: str, scope: str) -> Decimal:
        if metric not in METRICS:
            raise ServiceError(f"COLLECT 没有指标：{metric}。", code="COLLECT_METRIC_NOT_FOUND", status=422)
        start, end = self._bounds(scope)
        total = Decimal("0")
        for row in self._load():
            when = row["receipt_date"] if metric in RECEIPT_METRICS else row["confirm_date"]
            if not when or not (start <= when <= end):
                continue
            if metric == "确认进度含税":
                total += row["confirmed_gross_rub"]
            elif metric == "确认进度不含税":
                total += row["eff_net"]
            elif metric == "增值税额":
                total += row["eff_vat"]
            elif metric == "履约保证金":
                total += row["eff_retention"]
            elif metric == "预付款抵扣":
                total += row["eff_prepay1"] + row["eff_prepay2"] + row["eff_prepay3"] + row["makeup_prepay_offset_rub"]
            elif metric == "确认含税人民币":
                total += row["confirmed_gross_rub"] * row["confirm_rate_frozen"]
            elif metric == "确认不含税人民币":
                total += row["eff_net"] * row["confirm_rate_frozen"]
            elif metric == "发票张数":
                total += 1
            elif metric == "实收进度款不含税":
                total += row["eff_received_net"]
            elif metric == "实收增值税":
                total += row["eff_received_vat"]
            elif metric == "实收金额含税":
                total += row["eff_received_gross"]
            elif metric == "实收含税人民币":
                total += row["eff_received_gross"] * row["receipt_rate_frozen"]
            elif metric in {"预付款收款人民币", "进度款收款人民币"}:
                # 与旧台账 received_prepay 同一定义：未确认进度的预收款发票归入预付款，其余归入进度款。
                is_prepayment = not row["confirmed_gross_rub"]
                if (metric == "预付款收款人民币") == is_prepayment:
                    gross = row["eff_received_gross"]
                    rate = row["receipt_rate_frozen"]
                    if gross is not None and rate is not None:
                        from decimal import ROUND_HALF_UP
                        total += (Decimal(str(gross)) * Decimal(str(rate))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            elif metric == "实收不含税人民币":
                total += row["eff_received_net"] * row["receipt_rate_frozen"]
            elif metric == "履约保证金人民币":
                total += row["eff_retention"] * row["confirm_rate_frozen"]
            elif metric in {"预付款抵扣人民币", "汇兑损益含税"}:
                from decimal import ROUND_HALF_UP
                def r2(value: Any) -> Decimal:
                    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                gross = row["confirmed_gross_rub"] or Decimal("0")
                net = row["eff_net"] or Decimal("0")
                vat_amount = row["eff_vat"] or Decimal("0")
                retention = row["eff_retention"] or Decimal("0")
                received_gross = row["eff_received_gross"] or Decimal("0")
                vat = row["vat_rate"] or Decimal("0")
                cr = row["confirm_rate_frozen"] or Decimal("0")
                rr = row["receipt_rate_frozen"] or Decimal("0")
                hist = row["historical_rate"] or Decimal("0")
                prepay = sum((row[k] or Decimal("0")) for k in ("eff_prepay1", "eff_prepay2", "eff_prepay3", "makeup_prepay_offset_rub"))
                retention_tax = r2(retention * vat)
                z_vat = vat_amount - row["eff_received_vat"] - retention_tax
                ad = r2((prepay + z_vat) * hist)
                if metric == "预付款抵扣人民币":
                    total += ad
                else:
                    ar_net = r2(net * cr)
                    vat_out = r2(gross * cr) - ar_net
                    bank = r2(received_gross * rr)
                    input_tax = r2(z_vat * cr)
                    fine_cny = r2(row["owner_fine_rub"] * rr)
                    other_recv = r2(cr * retention * (1 + vat))
                    deferred = r2(z_vat * hist)
                    fx_net = deferred + r2(rr * net) + vat_out - bank - ad - input_tax - fine_cny - other_recv
                    total += r2(fx_net * (1 + vat))
        return total.quantize(Decimal("0.01"))
