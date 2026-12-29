"""收业主款薄主表导入：基础/结算原币事实入库，派生字段由视图按需计算。"""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from .. import db
from ..config import ROOT_DIR


DEFAULT_SOURCE = Path(os.getenv("RPT_OWNER_COLLECTION_SOURCE") or (ROOT_DIR / "data" / "sources" / "owner_collection.xlsx"))


def _dec(value: Any, places: int = 6) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def parse_owner_collection(path: Path) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb["收业主款"]
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row_no, row_values in enumerate(ws.iter_rows(min_row=3, max_row=110, min_col=1, max_col=53, values_only=True), start=3):
            vals = list(row_values)
            invoice = str(vals[0] or "").strip()
            if not invoice:
                continue
            if invoice in seen:
                raise ValueError(f"收业主款第 {row_no} 行发票号重复：{invoice}")
            seen.add(invoice)
            item = {
                "invoice_no": invoice, "seq": len(rows) + 1, "source_row_no": row_no,
                "source_document": path.name,
                "confirm_date": _date(vals[2]), "receipt_date": _date(vals[4]),
                "confirm_rate_frozen": _dec(vals[1], 10), "receipt_rate_frozen": _dec(vals[3], 10),
                "historical_rate": _dec(vals[5], 10), "vat_rate": _dec(vals[6], 10),
                "retention_rate": _dec(vals[7], 10), "prepay_ratio": _dec(vals[8], 10),
                "confirmed_gross_rub": _dec(vals[9]),
                "owner_fine_rub": _dec(vals[20]) or Decimal("0"),
                "makeup_prepay_offset_rub": _dec(vals[17]) or Decimal("0"),
                "contract_addendum_date": _date(vals[39]), "contract_name": (str(vals[40]).strip() if vals[40] is not None else None),
                "signing_rate": _dec(vals[41], 10), "new_contract_rub": _dec(vals[42]),
                "reported_vat_rub": _dec(vals[10]), "reported_net_confirmed_rub": _dec(vals[11]),
                "reported_retention_rub": _dec(vals[12]), "reported_received_principal_rub": _dec(vals[13]),
                "reported_prepay_offset1_rub": _dec(vals[14]), "reported_prepay_offset2_rub": _dec(vals[15]),
                "reported_prepay_offset3_rub": _dec(vals[16]), "reported_received_net_rub": _dec(vals[18]),
                "reported_received_vat_rub": _dec(vals[19]), "reported_received_gross_rub": _dec(vals[21]),
            }
            if not item["confirm_date"] or item["confirmed_gross_rub"] is None or item["vat_rate"] is None or item["retention_rate"] is None:
                raise ValueError(f"收业主款第 {row_no} 行缺少确认日期、确认进度含税、增值税率或保证金比例")
            rows.append(item)
        return rows
    finally:
        wb.close()


COLUMNS = [
    "invoice_no", "seq", "source_row_no", "source_document", "confirm_date", "receipt_date", "confirm_rate_frozen", "receipt_rate_frozen",
    "historical_rate", "vat_rate", "retention_rate", "prepay_ratio", "confirmed_gross_rub", "owner_fine_rub",
    "makeup_prepay_offset_rub", "contract_addendum_date", "contract_name", "signing_rate", "new_contract_rub",
    "reported_vat_rub", "reported_net_confirmed_rub", "reported_retention_rub", "reported_received_principal_rub",
    "reported_prepay_offset1_rub", "reported_prepay_offset2_rub", "reported_prepay_offset3_rub",
    "reported_received_net_rub", "reported_received_vat_rub", "reported_received_gross_rub",
]


def ensure_schema() -> None:
    sql = (ROOT_DIR / "app" / "sql" / "schema_meta.sql").read_text(encoding="utf-8")
    with db.meta_connection() as conn:
        db.execute_batches(conn, sql)


def import_owner_collection(path: Path = DEFAULT_SOURCE, *, replace: bool = False) -> dict[str, Any]:
    rows = parse_owner_collection(path)
    ensure_schema()
    placeholders = ", ".join("?" for _ in COLUMNS)
    sql = f"INSERT INTO dbo.owner_collection_invoice ({', '.join(COLUMNS)}) VALUES ({placeholders})"
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dbo.owner_collection_invoice")
        existing = int(cur.fetchone()[0])
        if existing and not replace:
            raise RuntimeError(f"owner_collection_invoice 已有 {existing} 行；如需覆盖请使用 --replace")
        if replace:
            cur.execute("DELETE FROM dbo.owner_collection_invoice")
        cur.executemany(sql, [tuple(row.get(column) for column in COLUMNS) for row in rows])
        cur.execute("SELECT COUNT(*), MIN(seq), MAX(seq) FROM dbo.owner_collection_invoice")
        count, seq_min, seq_max = cur.fetchone()
    return {"count": int(count), "seqMin": int(seq_min), "seqMax": int(seq_max), "filename": path.name}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="导入收业主款发票原币事实")
    parser.add_argument("--file", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    result = import_owner_collection(args.file, replace=args.replace)
    print(result)
