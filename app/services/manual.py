from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .. import db
from .errors import ConflictError, ServiceError
from .runtime import DemoRuntime


PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PROJECT_QUERY = (
    "SELECT project_code, project_name, sector_code, sector_name, manager_name "
    "FROM dbo.project_master WHERE is_active = 1 ORDER BY sector_code, project_code"
)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def _wan_text(value: Any) -> str:
    if value is None:
        return ""
    amount = (Decimal(value) / Decimal("10000")).quantize(Decimal("0.01"))
    return format(amount, "f")


def active_projects() -> list[dict[str, Any]]:
    frame = DemoRuntime().sql_query("demo_sql", PROJECT_QUERY)
    return frame.rows


def list_periods() -> list[str]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT period FROM dbo.manual_revision ORDER BY period DESC")
        stored = [row[0].strip() for row in cur.fetchall()]
    # 可选归属期间不能只等于“已经维护过的期间”，否则无法开启下一期。
    # 从最早已有期间连续生成到当前自然月，跨越月末/年末时上月期间不会消失；
    # 没有任何历史填报时至少保留上个月和当前月。最后统一按年月倒序排列。
    now = datetime.now(timezone.utc)
    current_index = now.year * 12 + (now.month - 1)
    stored_indices = []
    for period in stored:
        match = re.match(r"^(\d{4})-(0[1-9]|1[0-2])$", period)
        if match:
            stored_indices.append(int(match.group(1)) * 12 + int(match.group(2)) - 1)
    start_index = min(stored_indices + [current_index - 1])
    for index in range(start_index, current_index + 1):
        year, month0 = divmod(index, 12)
        stored.append(f"{year:04d}-{month0 + 1:02d}")
    return sorted(set(stored), reverse=True)


def _revision_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "period": row["period"].strip(),
        "revisionNo": row["revision_no"],
        "note": row.get("note") or "",
        "createdBy": row["created_by"],
        "createdAt": _iso(row["created_at"]),
    }


def get_targets(period: str) -> dict[str, Any]:
    if not PERIOD_RE.match(period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID")
    projects = active_projects()
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM dbo.manual_revision WHERE period = ? ORDER BY revision_no DESC",
            period,
        )
        revisions = [
            _revision_dict(dict(zip([column[0] for column in cur.description], row)))
            for row in cur.fetchall()
        ]
        current = revisions[0] if revisions else None
        target_by_code: dict[str, Any] = {}
        if current:
            cur.execute(
                "SELECT project_code, target_amount_yuan FROM dbo.manual_target_value WHERE revision_id = ?",
                current["id"],
            )
            target_by_code = {row[0]: row[1] for row in cur.fetchall()}
    rows = [
        {
            "projectCode": item["project_code"],
            "projectName": item["project_name"],
            "sectorName": item["sector_name"],
            "managerName": item["manager_name"],
            "targetAmountWan": _wan_text(target_by_code.get(item["project_code"])),
        }
        for item in projects
    ]
    return {
        "period": period,
        "revision": current,
        "revisions": revisions[:12],
        "rows": rows,
    }


def save_targets(
    period: str,
    *,
    rows: list[dict[str, Any]],
    note: str,
    base_revision_id: int | None,
    created_by: str,
) -> dict[str, Any]:
    if not PERIOD_RE.match(period):
        raise ServiceError("期间格式应为 YYYY-MM。", code="PERIOD_INVALID")
    note = (note or "").strip()
    if len(note) > 300:
        raise ServiceError("版本说明不能超过 300 个字符。", code="MANUAL_NOTE_TOO_LONG", status=422)

    projects = active_projects()
    expected_codes = [item["project_code"] for item in projects]
    errors: list[dict[str, Any]] = []
    normalized: dict[str, Decimal] = {}
    for row in rows:
        code = str(row.get("projectCode") or "").strip()
        raw = row.get("targetAmountWan")
        raw_text = "" if raw is None else str(raw).strip().replace(",", "")
        if code not in expected_codes:
            errors.append({"projectCode": code, "message": "项目不在当前有效项目清单中"})
            continue
        if code in normalized:
            errors.append({"projectCode": code, "message": "项目重复"})
            continue
        if raw_text == "":
            errors.append({"projectCode": code, "message": "请填写月度目标（万元）"})
            continue
        try:
            amount = Decimal(raw_text)
        except InvalidOperation:
            errors.append({"projectCode": code, "message": "目标额不是有效数字"})
            continue
        if not amount.is_finite():
            errors.append({"projectCode": code, "message": "目标额不是有效数字"})
            continue
        if amount < 0:
            errors.append({"projectCode": code, "message": "目标额不能为负数"})
            continue
        if amount > Decimal("999999999.99") or amount != amount.quantize(Decimal("0.01")):
            errors.append({"projectCode": code, "message": "目标额最多保留两位小数，且不能超过 999,999,999.99 万元"})
            continue
        normalized[code] = amount.quantize(Decimal("0.01"))
    missing = [code for code in expected_codes if code not in normalized and code not in {e.get("projectCode") for e in errors}]
    for code in missing:
        errors.append({"projectCode": code, "message": "缺少该项目的月度目标"})
    if errors:
        raise ServiceError(
            f"有 {len(errors)} 项数据需要修正，尚未保存新版本。",
            code="MANUAL_VALIDATION_FAILED",
            status=422,
            details={"errors": errors[:100]},
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        with db.meta_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT TOP (1) id, revision_no FROM dbo.manual_revision WITH (UPDLOCK, HOLDLOCK) "
                "WHERE period = ? ORDER BY revision_no DESC",
                period,
            )
            latest = cur.fetchone()
            latest_id, latest_no = (latest[0], latest[1]) if latest else (None, 0)
            if base_revision_id != latest_id:
                raise ConflictError(
                    "本期目标已被其他操作更新，请刷新页面后在最新版本上重新编辑。",
                    "MANUAL_REVISION_CONFLICT",
                )
            cur.execute(
                "INSERT INTO dbo.manual_revision (period, revision_no, note, created_by, created_at) "
                "OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?)",
                period,
                latest_no + 1,
                note or f"第 {latest_no + 1} 版保存",
                created_by,
                now,
            )
            revision_id = cur.fetchone()[0]
            for code in expected_codes:
                yuan = (normalized[code] * Decimal("10000")).quantize(Decimal("0.01"))
                cur.execute(
                    "INSERT INTO dbo.manual_target_value (revision_id, project_code, target_amount_yuan) VALUES (?, ?, ?)",
                    revision_id,
                    code,
                    yuan,
                )
    except ConflictError:
        raise
    return get_targets(period)
