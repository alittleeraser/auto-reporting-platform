"""按原统计表版式生成收业主款完整上报工作簿。

历史 2021-10 至 2026-11 的已上报行来自随项目保存的模板工作簿；
模板截止月之后的新发票由 owner_collection_invoice 计算并追加。
"""

from __future__ import annotations

import calendar
from copy import copy
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from ..config import settings
from .profit import ProfitRuntime


TEMPLATE = settings.data_dir.parent / "data" / "report_templates" / "owner_collection_statistics_template.xlsx"
if not TEMPLATE.exists():
    TEMPLATE = settings.data_dir / "report_templates" / "owner_collection_statistics_template.xlsx"
CUTOFF = date(2026, 11, 30)


def _r2(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _month_start(year: int, month: int) -> date:
    return date(year, month, 1)


def _previous_month(year: int, month: int) -> date:
    return date(year - 1, 12, 1) if month == 1 else date(year, month - 1, 1)


def _num(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        f = float(value)
        return int(f) if f.is_integer() else f
    return value


def generate_full_report(period: str | None = None) -> Path:
    from openpyxl import load_workbook
    from .. import db

    if not TEMPLATE.exists():
        raise FileNotFoundError(f"统计表模板不存在：{TEMPLATE}")
    wf = load_workbook(TEMPLATE, data_only=False)
    wv = load_workbook(TEMPLATE, data_only=True)
    ws = wf.worksheets[1]
    cached = wv.worksheets[1]
    styles = [copy(ws.cell(124, c)._style) for c in range(1, 45)]
    row_height = ws.row_dimensions[124].height
    # 将历史公式行固化为值，保留模板的表头/格式，确保生成文件打开即可上报。
    for r in range(7, 125):
        for c in range(1, 45):
            ws.cell(r, c).value = cached.cell(r, c).value
    prev_o = Decimal(str(cached["O124"].value or 0))
    prev_ai = Decimal(str(cached["AI124"].value or 0))
    cum_ag = sum((Decimal(str(cached.cell(r, 33).value or 0)) for r in range(7, 125)), Decimal("0"))
    cum_g = sum((Decimal(str(cached.cell(r, 7).value or 0)) for r in range(7, 125)), Decimal("0"))
    cum_ak = sum((Decimal(str(cached.cell(r, 37).value or 0)) for r in range(7, 125)), Decimal("0"))
    p_ratio = Decimal(str(cached["P124"].value or "0.9"))

    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.vw_owner_collection_invoice_calc WHERE confirm_date > ? ORDER BY seq", CUTOFF)
        cols = [col[0] for col in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    if period:
        y, m = (int(x) for x in period.split("-")[:2])
        end = date(y, m, calendar.monthrange(y, m)[1])
        rows = [row for row in rows if row["confirm_date"] <= end]
    # 每月最后一张发票承载当月主营业务收入。
    last_by_month: dict[tuple[int, int], int] = {}
    for i, row in enumerate(rows):
        d = row["confirm_date"]
        last_by_month[(d.year, d.month)] = i

    out_row = 125
    for i, x in enumerate(rows):
        d: date = x["confirm_date"]
        y, m = d.year, d.month
        cr = Decimal(str(x["confirm_rate_frozen"] or 0))
        rr = Decimal(str(x["receipt_rate_frozen"] or 0))
        vat = Decimal(str(x["vat_rate"] or 0))
        hist = Decimal(str(x["historical_rate"] or 0))
        net = Decimal(str(x["eff_net"] or 0))
        vat_amt = Decimal(str(x["eff_vat"] or 0))
        retain = Decimal(str(x["eff_retention"] or 0))
        prepay = sum((Decimal(str(x[k] or 0)) for k in ("eff_prepay1", "eff_prepay2", "eff_prepay3", "makeup_prepay_offset_rub")), Decimal("0"))
        rgross = Decimal(str(x["eff_received_gross"] or 0))
        rnet = Decimal(str(x["eff_received_net"] or 0))
        rvat = Decimal(str(x["eff_received_vat"] or 0))
        gross = Decimal(str(x["confirmed_gross_rub"] or 0))
        fine = Decimal(str(x["owner_fine_rub"] or 0))
        d_cny = _r2(gross * cr)
        k_cny = _r2(net * cr)
        n = _r2(rgross * rr) if gross == 0 else Decimal("0")
        retention_tax = _r2(retain * vat)
        z_vat = vat_amt - rvat - retention_tax
        ad = _r2((prepay + z_vat) * hist)
        o = prev_o + n - ad
        p = p_ratio
        q = _r2(d_cny * p)
        z = rgross if x["receipt_date"] else Decimal("0")
        ab = _r2(z * rr)
        ac_r = _r2(net * cr)
        vat_out = _r2(gross * cr) - ac_r
        bank = _r2(rgross * rr)
        input_tax = _r2(z_vat * cr)
        fine_cny = _r2(fine * rr)
        other_recv = _r2(cr * retain * (1 + vat))
        deferred = _r2(z_vat * hist)
        fx_net = deferred + _r2(rr * net) + vat_out - bank - ad - input_tax - fine_cny - other_recv
        fx = _r2(fx_net * (1 + vat))
        ag = _r2(ab + ad + fx)
        ai = prev_ai + q - ag
        cum_ag += ag
        cum_g += d_cny
        ak = Decimal("0")
        if last_by_month[(y, m)] == i:
            ak = ProfitRuntime(f"{y:04d}-{m:02d}").resolve("M", "主营业务收入", "本期")
            cum_ak += ak
        al = cum_ag / cum_g if cum_g else Decimal("0")
        am = cum_ag / cum_ak if cum_ak else Decimal("0")
        values = {
            2: y, 3: m, 4: _num(d_cny), 5: _previous_month(y, m), 6: d - timedelta(days=7),
            7: _num(d_cny), 8: _previous_month(y, m), 9: d, 10: _num(d_cny), 11: _num(k_cny),
            12: _month_start(y, m), 13: _num(Decimal(str(x["prepay_ratio"] or 0))), 14: _num(n), 15: _num(o),
            16: _num(p), 17: _num(q), 18: None, 19: "电子发票", 20: "俄罗斯卢布", 21: _num(gross), 22: _num(d_cny),
            23: str(x["invoice_no"]), 24: d, 25: str(x["invoice_no"]), 26: _num(z), 27: _num(rr or None),
            28: _num(ab), 29: None, 30: _num(ad), 31: None, 32: _num(fx), 33: _num(ag),
            34: x["receipt_date"], 35: _num(ai), 36: None, 37: _num(ak), 38: _num(al), 39: _num(am),
            40: None, 41: str(cached["AO124"].value or ""), 42: str(cached["AP124"].value or ""), 43: str(cached["AQ124"].value or ""), 44: _num(fx),
        }
        for c in range(1, 45):
            cell = ws.cell(out_row, c)
            cell.value = values.get(c)
            cell._style = copy(styles[c - 1])
        if row_height:
            ws.row_dimensions[out_row].height = row_height
        prev_o, prev_ai = o, ai
        out_row += 1

    exports = settings.data_dir / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    label = period or (f"{rows[-1]['confirm_date']:%Y-%m}" if rows else "latest")
    target = exports / f"经济运行分析在建项目产值-开票-收款信息统计表-{label}.xlsx"
    wf.save(target)
    return target
