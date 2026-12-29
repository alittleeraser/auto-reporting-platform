"""Regenerate the fictional invoice facts used by the public demo.

No external data is read. All invoice numbers, dates, amounts and rates are derived
from a fixed pseudo-random seed so the public demonstration is reproducible.
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "demo_assets" / "owner_collection_invoice_seed.json"
CENT = D("0.01")


def build_rows() -> list[dict]:
    rng = random.Random(20261229)
    start, endmonth = date(2021, 10, 1), date(2026, 11, 1)
    months = (endmonth.year - start.year) * 12 + (endmonth.month - start.month)
    rows: list[dict] = []
    for i in range(1, 111):
        off = (i - 1) * months // 109
        year = start.year + (start.month - 1 + off) // 12
        month = (start.month - 1 + off) % 12 + 1
        when = date(year, month, rng.randint(1, 27))
        paid = rng.random() < 0.78
        received = when + timedelta(days=rng.randint(7, 35)) if paid else None
        gross = (D(rng.randint(1800000, 42000000)) + D(rng.choice([".11", ".35", ".68", ".92"]))).quantize(CENT)
        vat_rate, rate = D(rng.choice(["0.13", "0.20"])), D(rng.choice(["0.08", "0.10", "0.12"]))
        retention_rate, prepay_rate = D(rng.choice(["0.03", "0.05"])), D(rng.choice(["0.15", "0.20"]))
        vat = (gross * vat_rate / (D(1) + vat_rate)).quantize(CENT)
        net = gross - vat
        retention = (net * retention_rate).quantize(CENT)
        prepay = (net * prepay_rate).quantize(CENT)
        principal = net if paid else D("0.00")
        received_net = max(D("0.00"), principal - min(prepay, principal))
        received_vat = (received_net * D("0.05")).quantize(CENT)
        rows.append({
            "invoice_no": f"DEMO-INV-{i:04d}", "seq": str(i), "source_row_no": str(i + 2),
            "source_document": "synthetic_invoice_seed.json（虚构）", "confirm_date": when.isoformat(),
            "receipt_date": received.isoformat() if received else None, "confirm_rate_frozen": str(rate),
            "receipt_rate_frozen": str(rate), "historical_rate": "0.1000000000", "vat_rate": str(vat_rate),
            "retention_rate": str(retention_rate), "prepay_ratio": str(prepay_rate),
            "confirmed_gross_rub": str(gross), "owner_fine_rub": "0.000000", "makeup_prepay_offset_rub": "0.000000",
            "contract_addendum_date": None, "contract_name": "合成演示合同", "signing_rate": None, "new_contract_rub": None,
            "reported_vat_rub": str(vat), "reported_net_confirmed_rub": str(net), "reported_retention_rub": str(retention),
            "reported_received_principal_rub": str(principal), "reported_prepay_offset1_rub": str(prepay if paid else D("0.00")),
            "reported_prepay_offset2_rub": "0.00", "reported_prepay_offset3_rub": "0.00",
            "reported_received_net_rub": str(received_net), "reported_received_vat_rub": str(received_vat),
            "reported_received_gross_rub": str((received_net + received_vat).quantize(CENT)),
        })
    return rows


def main() -> None:
    payload = {
        "version": 1, "cutoff": "2026-11-30", "synthetic": True,
        "notice": "全合成虚构发票数据，仅用于自动填报平台公开展示；与任何真实合同、客户、发票或金额无关。",
        "rows": build_rows(),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {len(payload['rows'])} 条合成发票演示数据：{OUT}")


if __name__ == "__main__":
    main()
