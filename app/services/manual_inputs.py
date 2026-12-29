"""全局手工录入表：一个入口下可有多张录入模板，资金情况表为内置第一张。"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from .. import db
from .errors import NotFoundError, ServiceError
from . import funding
from .numeric import canonical_decimal, parse_decimal


BUILTIN = "funding_situation"
FORMATS = {"number2", "integer", "percent", "text"}


def _ensure_builtin(cur) -> None:
    rows = [{"code": metric, "label": metric} for metric in funding.DEFAULT_METRICS]
    cols = [{"code": "current", "label": "本期数据", "format": "number2"}, {"code": "cumulative", "label": "项目开累数据", "format": "number2"}]
    cur.execute("SELECT id,rows_json,columns_json FROM dbo.manual_input_template WHERE code=?", BUILTIN)
    existing = cur.fetchone()
    if not existing:
        cur.execute("INSERT INTO dbo.manual_input_template (code,name,description,rows_json,columns_json,builtin,created_by) VALUES (?,?,?,?,?,1,?)", BUILTIN, "资金情况表", "全局资金情况手工录入表：指标、本期数据、项目开累数据", json.dumps(rows, ensure_ascii=False), json.dumps(cols, ensure_ascii=False), "系统初始化")
    elif existing[1] in (None, "", "[]") or existing[2] in (None, "", "[]"):
        cur.execute("UPDATE dbo.manual_input_template SET rows_json=?, columns_json=? WHERE id=?", json.dumps(rows, ensure_ascii=False), json.dumps(cols, ensure_ascii=False), existing[0])


def list_templates() -> list[dict[str, Any]]:
    with db.meta_connection() as conn:
        cur = conn.cursor(); _ensure_builtin(cur)
        cur.execute("SELECT code,name,description,builtin,carry_forward FROM dbo.manual_input_template ORDER BY builtin DESC, id")
        return [{"code": r[0], "name": r[1], "description": r[2] or "", "builtin": bool(r[3]), "carryForward": bool(r[4])} for r in cur.fetchall()]


def _definition(code: str) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); _ensure_builtin(cur)
        cur.execute("SELECT * FROM dbo.manual_input_template WHERE code=?", code)
        cols = [c[0] for c in cur.description]; raw = cur.fetchone()
        if not raw: raise NotFoundError("手工录入表不存在。", "MANUAL_INPUT_TEMPLATE_NOT_FOUND")
        row = dict(zip(cols, raw)); row["rows"] = json.loads(row["rows_json"] or "[]"); row["columns"] = json.loads(row["columns_json"] or "[]")
        return row


def _resolve_value_period(cur, template_id: int, period: str, carry_forward: bool) -> tuple[str, str | None, bool]:
    """返回 (取值来源期间, 自动沿用自哪一期/None, 本期是否已有明确快照)。

    只有本期没有任何非空保存值时才可能沿用，且取最近一个更早期间；
    已保存的本期数据即使部分为空也绝不回填，空值是有意结果。
    """
    cur.execute("SELECT TOP (1) period FROM dbo.manual_input_value WHERE template_id=? AND period=? AND value IS NOT NULL AND LTRIM(RTRIM(value))<>''", template_id, period)
    if cur.fetchone() is not None:
        return period, None, True
    if carry_forward:
        cur.execute("SELECT MAX(period) FROM dbo.manual_input_value WHERE template_id=? AND period<? AND value IS NOT NULL AND LTRIM(RTRIM(value))<>''", template_id, period)
        previous = cur.fetchone()[0]
        if previous:
            return str(previous).strip(), str(previous).strip(), False
    return period, None, False


def get_template(code: str, period: str) -> dict[str, Any]:
    if code == BUILTIN:
        data = funding.funding_input_template(period)
        d = _definition(BUILTIN)
        facts = {r["metric"]: r for r in data["rows"]}
        cols = d["columns"] or [{"code": "current", "label": "本期数据", "format": "number2"}, {"code": "cumulative", "label": "项目开累数据", "format": "number2"}]
        rows = [{"code": r["code"], "label": r.get("label") or r["code"], "values": {"current": facts.get(r["code"], {}).get("current", ""), "cumulative": facts.get(r["code"], {}).get("cumulative", "")}} for r in d["rows"]]
        return {"template": {"code": BUILTIN, "name": d["name"], "description": d["description"] or "", "builtin": True, "carryForward": False}, "period": period, "periods": data["periods"], "periodStored": True, "inheritedFromPeriod": None, "rowLabel": "指标", "columns": cols, "rows": rows}
    d = _definition(code)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        source_period, inherited_from, period_stored = _resolve_value_period(cur, d["id"], period, bool(d["carry_forward"]))
        cur.execute("SELECT row_code,col_code,value FROM dbo.manual_input_value WHERE template_id=? AND period=?", d["id"], source_period)
        vals = {(r[0], r[1]): r[2] or "" for r in cur.fetchall()}
        cur.execute("SELECT DISTINCT period FROM dbo.manual_input_value WHERE template_id=? ORDER BY period DESC", d["id"])
        periods = [r[0] for r in cur.fetchall()]
    rows = [{"code": r["code"], "label": r.get("label") or r["code"], "values": {c["code"]: vals.get((r["code"], c["code"]), "") for c in d["columns"]}} for r in d["rows"]]
    return {"template": {"code": d["code"], "name": d["name"], "description": d["description"] or "", "builtin": False, "carryForward": bool(d["carry_forward"])}, "period": period, "periods": periods, "periodStored": period_stored, "inheritedFromPeriod": inherited_from, "rowLabel": "行项目", "columns": d["columns"], "rows": rows}


def save_values(code: str, period: str, rows: list[dict[str, Any]], user: dict[str, Any]) -> dict[str, Any]:
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="MANUAL_INPUT_PERIOD_INVALID", status=422)
    if code == BUILTIN:
        return funding.save_funding_values(period, [{"metric": r.get("code") or r.get("label"), "current": (r.get("values") or {}).get("current", ""), "cumulative": (r.get("values") or {}).get("cumulative", "")} for r in rows], user)
    d = _definition(code); by_row = {r["code"]: r for r in d["rows"]}; cols_by_code = {c["code"]: c for c in d["columns"]}
    display = str(user.get("display_name") or user.get("username") or "")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        for r in rows:
            row_code = str(r.get("code") or "")
            if row_code not in by_row:
                raise ServiceError(f"手工录入表的行不存在：{row_code}", code="MANUAL_INPUT_ROW_NOT_FOUND", status=422)
            for col_code, value in (r.get("values") or {}).items():
                if col_code not in cols_by_code:
                    raise ServiceError(f"手工录入表的列不存在：{col_code}", code="MANUAL_INPUT_COLUMN_NOT_FOUND", status=422)
                text = str(value if value is not None else "").strip()
                if text and cols_by_code[col_code].get("format") != "text":
                    try:
                        number = parse_decimal(text[:-1].strip()) / Decimal("100") if cols_by_code[col_code].get("format") == "percent" and text.endswith("%") else parse_decimal(text)
                        text = canonical_decimal(number)
                    except ValueError as exc:
                        raise ServiceError(f"手工录入表行 {row_code} / 列 {col_code} 的数值不正确：{exc}。", code="MANUAL_INPUT_VALUE_INVALID", status=422) from exc
                if len(text) > 400:
                    raise ServiceError(f"手工录入表行 {row_code} / 列 {col_code} 的文字不能超过 400 字符。", code="MANUAL_INPUT_VALUE_INVALID", status=422)
                cur.execute("SELECT 1 FROM dbo.manual_input_value WHERE template_id=? AND period=? AND row_code=? AND col_code=?", d["id"], period, row_code, col_code)
                exists = bool(cur.fetchone())
                if text == "":
                    if exists: cur.execute("DELETE FROM dbo.manual_input_value WHERE template_id=? AND period=? AND row_code=? AND col_code=?", d["id"], period, row_code, col_code)
                elif exists:
                    cur.execute("UPDATE dbo.manual_input_value SET value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE template_id=? AND period=? AND row_code=? AND col_code=?", text, display, d["id"], period, row_code, col_code)
                else:
                    cur.execute("INSERT INTO dbo.manual_input_value (template_id,period,row_code,col_code,value,updated_by) VALUES (?,?,?,?,?,?)", d["id"], period, row_code, col_code, text, display)
    return {"period": period, "savedRows": len(rows)}


def create_template(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") not in {"admin", "editor"}: raise ServiceError("查看用户不能新建手工录入表。", code="MANUAL_INPUT_FORBIDDEN", status=403)
    code = str(payload.get("code") or "").strip(); name = str(payload.get("name") or "").strip()
    if not re.match(r"^[a-z][a-z0-9_]{2,49}$", code) or not name: raise ServiceError("编码需小写字母开头（3–50位），名称不能为空。", code="MANUAL_INPUT_META_INVALID", status=422)
    columns = []
    for c in payload.get("columns") or []:
        cc = str(c.get("code") or "").strip(); label = str(c.get("label") or "").strip()
        if not re.match(r"^[a-z][a-z0-9_]{0,39}$", cc) or not label: raise ServiceError("录入列编码/标签不合法。", code="MANUAL_INPUT_COLUMNS_INVALID", status=422)
        columns.append({"code": cc, "label": label[:80], "format": c.get("format") if c.get("format") in FORMATS else "number2"})
    rows = []
    for i, r in enumerate(payload.get("rows") or [], start=1):
        label = str(r.get("label") or "").strip() if isinstance(r, dict) else str(r).strip()
        rc = str(r.get("code") or f"row_{i}") if isinstance(r, dict) else f"row_{i}"
        if label: rows.append({"code": rc, "label": label[:120]})
    if not (1 <= len(columns) <= 12) or not (1 <= len(rows) <= 200): raise ServiceError("手工录入表需要1–12个数值列、1–200个数据行。", code="MANUAL_INPUT_COLUMNS_INVALID", status=422)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute("INSERT INTO dbo.manual_input_template (code,name,description,rows_json,columns_json,builtin,carry_forward,created_by) VALUES (?,?,?,?,?,0,?,?)", code, name[:160], str(payload.get("description") or "")[:500], json.dumps(rows,ensure_ascii=False), json.dumps(columns,ensure_ascii=False), 1 if payload.get("carryForward") else 0, str(user.get("username") or "admin"))
        except Exception as exc:
            if "UNIQUE" in str(exc).upper() or "PRIMARY" in str(exc).upper(): raise ServiceError("录入表编码已存在。", code="MANUAL_INPUT_CODE_DUPLICATE", status=409) from exc
            raise
    return {"template": {"code": code}}


def update_template(code: str, payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") not in {"admin", "editor"}:
        raise ServiceError("查看用户不能编辑手工录入表。", code="MANUAL_INPUT_FORBIDDEN", status=403)
    d = _definition(code)
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ServiceError("名称不能为空。", code="MANUAL_INPUT_META_INVALID", status=422)
    columns = []
    for c in payload.get("columns") or []:
        cc = str(c.get("code") or "").strip(); label = str(c.get("label") or "").strip()
        if not re.match(r"^[a-z][a-z0-9_]{0,39}$", cc) or not label:
            raise ServiceError("录入列编码/标签不合法。", code="MANUAL_INPUT_COLUMNS_INVALID", status=422)
        columns.append({"code": cc, "label": label[:80], "format": c.get("format") if c.get("format") in FORMATS else "number2"})
    rows = []
    seen = set()
    for i, r in enumerate(payload.get("rows") or [], start=1):
        label = str(r.get("label") or "").strip() if isinstance(r, dict) else str(r).strip()
        rc = str(r.get("code") or "").strip() if isinstance(r, dict) else ""
        if d["builtin"]:
            rc = rc or label
        else:
            rc = rc or f"row_{i}"
        if not label or rc in seen:
            continue
        seen.add(rc); rows.append({"code": rc, "label": label[:120]})
    if not (1 <= len(columns) <= 12) or not (1 <= len(rows) <= 200):
        raise ServiceError("手工录入表需要1–12个数值列、1–200个数据行。", code="MANUAL_INPUT_COLUMNS_INVALID", status=422)
    if d["builtin"]:
        if [c["code"] for c in columns] != ["current", "cumulative"]:
            raise ServiceError("资金情况表内置录入表固定为“本期数据/项目开累数据”两列；可以增删指标行、修改显示名，不能改列编码。", code="MANUAL_INPUT_BUILTIN_COLUMNS", status=422)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        carry_forward = bool(d["carry_forward"]) if d["builtin"] else bool(payload.get("carryForward"))
        cur.execute("UPDATE dbo.manual_input_template SET name=?, description=?, rows_json=?, columns_json=?, carry_forward=? WHERE id=?", name[:160], str(payload.get("description") or "")[:500], json.dumps(rows, ensure_ascii=False), json.dumps(columns, ensure_ascii=False), 1 if carry_forward else 0, d["id"])
        if not d["builtin"]:
            row_codes = {r["code"] for r in rows}; col_codes = {c["code"] for c in columns}
            cur.execute("SELECT row_code,col_code FROM dbo.manual_input_value WHERE template_id=?", d["id"])
            for row_code, col_code in cur.fetchall():
                if row_code not in row_codes or col_code not in col_codes:
                    cur.execute("DELETE FROM dbo.manual_input_value WHERE template_id=? AND row_code=? AND col_code=?", d["id"], row_code, col_code)
    return {"template": {"code": code}}
