"""将固定格式表样已计算的结果导出为 .xlsx。"""

from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation
from typing import Any

from . import worksheet
from .errors import ServiceError
from .workspaces import ensure_access


_VERTICAL_ALIGNMENT = {"top": "top", "middle": "center", "bottom": "bottom"}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _excel_text(value: Any) -> str:
    """普通文本始终按文本写入，避免 =、+、-、@ 开头被 Excel 当成公式。"""

    text = str(value or "")
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def collect_export_result(code: str, period: str, user: dict[str, Any], run_id: str | None = None, spec: Any | None = None) -> dict[str, Any]:
    detail = worksheet.get_template_detail(code)
    ensure_access(user, detail["workspaceId"])
    if run_id:
        payload = worksheet.get_template_run_result(run_id)
        if payload.get("workspaceId") is not None:
            ensure_access(user, int(payload["workspaceId"]))
        result = payload["result"]
        if result.get("templateCode") != code:
            raise ServiceError("该快照不属于当前表样。", code="TEMPLATE_EXPORT_MISMATCH", status=422)
        return result
    if spec is not None:
        return worksheet.preview_template(code, spec, period, user)
    return worksheet.preview_template(code, detail["draft"], period, user)


def _number(value: str | None) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def build_workbook(result: dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    spec = result.get("spec") or {}
    cells_spec = spec.get("cells") or {}
    values = result.get("values") or {}
    rows = int(spec.get("rows") or 0)
    cols = int(spec.get("cols") or 0)
    wb = Workbook()
    ws = wb.active
    ws.title = str(result.get("templateName") or "表样结果")[:31]
    widths = spec.get("colWidths") or []
    for i in range(cols):
        width = int(widths[i]) if i < len(widths) and widths[i] else 120
        ws.column_dimensions[get_column_letter(i + 1)].width = max(8, min(55, width / 7))
    thin = Side(style="thin", color="D8E2ED")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for r in range(rows):
        for c in range(cols):
            key = f"{r}:{c}"
            cell_spec = cells_spec.get(key) or {}
            val = values.get(key)
            xcell = ws.cell(r + 1, c + 1)
            if cell_spec.get("kind") == "static":
                xcell.value = _excel_text(cell_spec.get("value")) or None
            elif val is not None:
                kind = val.get("kind")
                fmt = cell_spec.get("format") or (val.get("variable") or {}).get("format") or "number2"
                if fmt == "text":
                    xcell.value = _excel_text(val.get("text"))
                elif kind in {"formula", "bound", "input"} and val.get("raw") not in (None, ""):
                    number = _number(val.get("raw"))
                    if number is not None:
                        xcell.value = float(number)
                        xcell.number_format = "#,##0.00" if fmt in {"number2", "wan"} else "0.00%" if fmt == "percent" else "#,##0" if fmt == "integer" else "General"
                    else:
                        xcell.value = _excel_text(val.get("text"))
                else:
                    xcell.value = _excel_text(val.get("text"))
            style = cell_spec.get("style") or {}
            if style:
                if style.get("bold"):
                    xcell.font = Font(bold=True, color=(style.get("color") or "#243b53").lstrip("#"), size=style.get("fontSize") or 10)
                else:
                    xcell.font = Font(color=(style.get("color") or "#243b53").lstrip("#"), size=style.get("fontSize") or 10)
                if style.get("bg"):
                    xcell.fill = PatternFill("solid", fgColor=str(style["bg"]).lstrip("#"))
                # 编辑器使用 middle；openpyxl/Excel 的合法值是 center。
                vertical = _VERTICAL_ALIGNMENT.get(str(style.get("valign") or ""), "center")
                xcell.alignment = Alignment(horizontal=style.get("align") or "left", vertical=vertical, wrap_text=True)
            if xcell.value not in (None, "") or style.get("bg"):
                xcell.border = border
            if not xcell.alignment.horizontal and isinstance(xcell.value, str):
                xcell.alignment = Alignment(vertical="center", wrap_text=True)
    for merge in spec.get("merges") or []:
        try:
            ws.merge_cells(start_row=int(merge["r1"]) + 1, start_column=int(merge["c1"]) + 1, end_row=int(merge["r2"]) + 1, end_column=int(merge["c2"]) + 1)
        except Exception:
            pass
    if rows >= 1:
        ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A4"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_template(code: str, period: str, user: dict[str, Any], run_id: str | None = None, spec: Any | None = None) -> tuple[bytes, str]:
    result = collect_export_result(code, period, user, run_id, spec)
    name = result.get("templateName") or code
    version = result.get("templateVersion")
    suffix = f"_v{version}" if version else "_草稿"
    filename = f"{name}_{period}{suffix}.xlsx"
    return build_workbook(result), filename
