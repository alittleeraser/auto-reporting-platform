from __future__ import annotations

import json
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from .. import db
from ..config import settings
from ..engine.errors import PipelineFailure
from ..engine.pipeline import execute_pipeline
from . import manual
from .errors import NotFoundError, ServiceError
from .imports import list_batches
from .report_builder import build_report_result, period_label
from .runtime import DemoRuntime


logger = logging.getLogger("hengbao.reports")
PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _loads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def get_report_bundle(code: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT TOP (1) * FROM dbo.report_definition WHERE code = ? AND status = 'published' "
            "ORDER BY version DESC",
            code,
        )
        report_raw = cur.fetchone()
        if report_raw is None:
            raise NotFoundError("报表不存在或尚未发布。", "REPORT_NOT_FOUND")
        report = _rowdict(cur, report_raw)
        cur.execute(
            "SELECT TOP (1) * FROM dbo.dataset_definition WHERE code = ? AND version = ? AND status = 'published'",
            report["dataset_code"],
            report["dataset_version"],
        )
        dataset_raw = cur.fetchone()
        if dataset_raw is None:
            raise NotFoundError("报表引用的逻辑数据集版本不存在。", "DATASET_NOT_FOUND")
        dataset = _rowdict(cur, dataset_raw)
    return report, json.loads(report["spec_json"]), dataset, json.loads(dataset["spec_json"])


def _last_run_summary(cur: Any, code: str) -> dict[str, Any] | None:
    cur.execute(
        "SELECT TOP (1) id, status, started_at, finished_at, duration_ms, row_count, created_by "
        "FROM dbo.report_run WHERE report_code = ? ORDER BY started_at DESC",
        code,
    )
    row = cur.fetchone()
    if row is None:
        return None
    item = _rowdict(cur, row)
    return {
        "id": item["id"],
        "status": item["status"],
        "startedAt": _iso(item["started_at"]),
        "finishedAt": _iso(item["finished_at"]),
        "durationMs": item["duration_ms"],
        "rowCount": item["row_count"],
        "createdBy": item["created_by"],
    }


def list_reports() -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT r.* FROM dbo.report_definition r JOIN ("
            "SELECT code, MAX(version) AS max_version FROM dbo.report_definition "
            "WHERE status = 'published' GROUP BY code) latest "
            "ON r.code = latest.code AND r.version = latest.max_version ORDER BY r.id"
        )
        rows = cur.fetchall()
        results = []
        for raw in rows:
            report = _rowdict(cur, raw)
            spec = _loads(report["spec_json"], {})
            results.append(
                {
                    "code": report["code"],
                    "version": report["version"],
                    "name": report["name"],
                    "category": spec.get("category", "经营分析"),
                    "eyebrow": spec.get("eyebrow", ""),
                    "description": report["description"] or "",
                    "owner": report["owner_name"],
                    "updatedAt": _iso(report["created_at"]),
                    "lastRun": _last_run_summary(cur, report["code"]),
                }
            )
    return results


def get_report_detail(code: str) -> dict[str, Any]:
    report, report_spec, dataset, dataset_spec = get_report_bundle(code)
    periods = manual.list_periods()
    parameters = []
    for parameter in dataset_spec.get("parameters", []):
        item = dict(parameter)
        if item.get("type") == "period":
            item["options"] = periods
            if periods:
                item["default"] = periods[0]
        parameters.append(item)
    steps = []
    for index, step in enumerate(dataset_spec.get("steps", []), start=1):
        steps.append(
            {
                "seq": index,
                "id": step.get("id"),
                "title": step.get("title", step.get("id")),
                "operator": step.get("op"),
            }
        )
    return {
        "report": {
            "code": report["code"],
            "version": report["version"],
            "name": report["name"],
            "category": report_spec.get("category", "经营分析"),
            "eyebrow": report_spec.get("eyebrow", ""),
            "description": report["description"] or "",
            "owner": report["owner_name"],
            "createdAt": _iso(report["created_at"]),
        },
        "dataset": {
            "code": dataset["code"],
            "version": dataset["version"],
            "name": dataset["name"],
            "description": dataset["description"] or "",
            "steps": steps,
            "parameterCount": len(parameters),
            "checksum": dataset["checksum"],
        },
        "parameters": parameters,
        "periods": periods,
        "columns": [
            {
                "key": column["key"],
                "label": column["label"],
                "type": column["type"],
                "width": column.get("width"),
                "group": column.get("group"),
            }
            for column in report_spec.get("columns", [])
        ],
        "checksum": report["checksum"],
    }


def normalize_params(parameters: list[dict[str, Any]], raw: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for definition in parameters:
        name = definition["name"]
        kind = definition.get("type", "text")
        required = bool(definition.get("required"))
        value = raw.get(name, definition.get("default", ""))
        if value is None:
            value = ""
        if kind == "period":
            text = str(value).strip()
            if not PERIOD_RE.match(text):
                raise ServiceError(
                    f"参数「{definition.get('label', name)}」格式应为 YYYY-MM。",
                    code="PARAM_INVALID",
                    status=422,
                )
            normalized[name] = text
        else:
            if not isinstance(value, (str, int, float)):
                raise ServiceError(
                    f"参数「{definition.get('label', name)}」格式不正确。",
                    code="PARAM_INVALID",
                    status=422,
                )
            text = str(value).strip()
            max_length = int(definition.get("max_length", 200))
            if len(text) > max_length:
                raise ServiceError(
                    f"参数「{definition.get('label', name)}」不能超过 {max_length} 个字符。",
                    code="PARAM_INVALID",
                    status=422,
                )
            if required and not text:
                raise ServiceError(
                    f"请填写参数「{definition.get('label', name)}」。",
                    code="PARAM_REQUIRED",
                    status=422,
                )
            normalized[name] = text
    return normalized


def _insert_step_logs(cur: Any, run_id: str, logs: list[dict[str, Any]]) -> None:
    for item in logs:
        cur.execute(
            "INSERT INTO dbo.run_step (run_id, seq, step_id, title, operator, input_rows, output_rows, duration_ms, message, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            run_id,
            item["seq"],
            item["step_id"],
            item["title"],
            item["operator"],
            item.get("input_rows"),
            item.get("output_rows"),
            item.get("duration_ms", 0),
            (item.get("message") or "")[:500] or None,
            item.get("status", "success"),
        )


def _fail_run(
    run_id: str, *, finished: datetime, error_code: str, error_message: str, step_logs: list[dict[str, Any]]
) -> None:
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE dbo.report_run SET status = 'failed', finished_at = ?, duration_ms = DATEDIFF(millisecond, started_at, ?), "
            "error_code = ?, error_message = ?, row_count = 0 WHERE id = ?",
            finished.replace(tzinfo=None),
            finished.replace(tzinfo=None),
            error_code[:80],
            error_message[:800],
            run_id,
        )
        _insert_step_logs(cur, run_id, step_logs)


def execute_report(code: str, raw_params: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    report, report_spec, dataset, dataset_spec = get_report_bundle(code)
    params = normalize_params(dataset_spec.get("parameters", []), raw_params or {})
    created_by = user.get("display_name") or user.get("username") or "未知用户"
    started = datetime.now(timezone.utc)
    run_id = f"RUN-{started.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2).upper()}"
    started_db = started.replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO dbo.report_run (id, report_code, report_version, dataset_code, dataset_version, params_json, status, started_at, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?)",
            run_id,
            report["code"],
            report["version"],
            dataset["code"],
            dataset["version"],
            json.dumps(params, ensure_ascii=False),
            started_db,
            created_by,
        )

    try:
        outcome = execute_pipeline(dataset_spec, params, DemoRuntime())
    except PipelineFailure as failure:
        finished = datetime.now(timezone.utc)
        _fail_run(
            run_id,
            finished=finished,
            error_code=failure.code,
            error_message=failure.public_message,
            step_logs=failure.step_logs,
        )
        raise ServiceError(
            failure.public_message,
            code=failure.code,
            status=422,
            details={"runId": run_id, "stepLogs": failure.step_logs},
        ) from failure
    except Exception as exc:
        logger.exception("Unexpected report run failure %s", run_id)
        finished = datetime.now(timezone.utc)
        _fail_run(
            run_id,
            finished=finished,
            error_code="RUN_INTERNAL_ERROR",
            error_message="运行内部错误，请联系管理员查看服务端日志。",
            step_logs=[],
        )
        raise ServiceError(
            "报表生成发生内部错误，请联系管理员查看服务端日志。",
            code="RUN_INTERNAL_ERROR",
            status=500,
            details={"runId": run_id},
        ) from exc

    finished = datetime.now(timezone.utc)
    duration_ms = max(0, int((finished - started).total_seconds() * 1000))
    result = build_report_result(
        report=report,
        report_spec=report_spec,
        frame=outcome.frame,
        params=params,
        run_id=run_id,
        started_at=started,
        finished_at=finished,
        duration_ms=duration_ms,
        created_by=created_by,
    )
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE dbo.report_run SET status = 'success', finished_at = ?, duration_ms = ?, row_count = ?, input_versions_json = ? WHERE id = ?",
            finished.replace(tzinfo=None),
            duration_ms,
            len(outcome.frame.rows),
            json.dumps(outcome.lineage, ensure_ascii=False),
            run_id,
        )
        _insert_step_logs(cur, run_id, outcome.steps)
        cur.execute(
            "INSERT INTO dbo.run_result (run_id, result_json, created_at) VALUES (?, ?, ?)",
            run_id,
            json.dumps(result, ensure_ascii=False),
            finished.replace(tzinfo=None),
        )
        cur.execute(
            "SELECT r.id FROM dbo.report_run r INNER JOIN dbo.run_result s ON s.run_id = r.id "
            "WHERE r.report_code = ? ORDER BY r.started_at DESC",
            code,
        )
        snapshot_ids = [row[0] for row in cur.fetchall()]
        for old_id in snapshot_ids[settings.run_snapshot_limit:]:
            cur.execute("DELETE FROM dbo.run_result WHERE run_id = ?", old_id)
    return {"runId": run_id, "status": "success", "result": result}


def _run_summary_from_row(cur: Any, raw: Any) -> dict[str, Any]:
    item = _rowdict(cur, raw)
    params = _loads(item["params_json"], {})
    return {
        "id": item["id"],
        "reportCode": item["report_code"],
        "reportVersion": item["report_version"],
        "datasetVersion": item["dataset_version"],
        "reportName": item.get("report_name") or item["report_code"],
        "status": item["status"],
        "period": params.get("period"),
        "keyword": params.get("keyword") or "",
        "startedAt": _iso(item["started_at"]),
        "finishedAt": _iso(item.get("finished_at")),
        "durationMs": item.get("duration_ms"),
        "rowCount": item.get("row_count"),
        "createdBy": item["created_by"],
        "errorCode": item.get("error_code"),
        "errorMessage": item.get("error_message"),
        "hasSnapshot": bool(item.get("has_snapshot")),
    }


def list_runs(*, limit: int = 50, report_code: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    where: list[str] = []
    params: list[Any] = []
    if report_code:
        where.append("r.report_code = ?")
        params.append(report_code)
    if status in ("success", "failed", "running"):
        where.append("r.status = ?")
        params.append(status)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = (
        f"SELECT TOP ({limit}) r.*, d.name AS report_name, "
        "CASE WHEN EXISTS (SELECT 1 FROM dbo.run_result s WHERE s.run_id = r.id) THEN 1 ELSE 0 END AS has_snapshot "
        "FROM dbo.report_run r LEFT JOIN dbo.report_definition d "
        "ON d.code = r.report_code AND d.version = r.report_version "
        f"{clause} ORDER BY r.started_at DESC"
    )
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        return [_run_summary_from_row(cur, row) for row in cur.fetchall()]


def get_run(run_id: str) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT r.*, d.name AS report_name, "
            "CASE WHEN EXISTS (SELECT 1 FROM dbo.run_result s WHERE s.run_id = r.id) THEN 1 ELSE 0 END AS has_snapshot "
            "FROM dbo.report_run r LEFT JOIN dbo.report_definition d "
            "ON d.code = r.report_code AND d.version = r.report_version WHERE r.id = ?",
            run_id,
        )
        raw = cur.fetchone()
        if raw is None:
            raise NotFoundError("运行记录不存在。", "RUN_NOT_FOUND")
        result = _run_summary_from_row(cur, raw)
        item = _rowdict(cur, raw)
        result["inputVersions"] = _loads(item.get("input_versions_json"), [])
        cur.execute("SELECT * FROM dbo.run_step WHERE run_id = ? ORDER BY seq", run_id)
        result["steps"] = [
            {
                "seq": step["seq"],
                "stepId": step["step_id"],
                "title": step["title"],
                "operator": step["operator"],
                "inputRows": step["input_rows"],
                "outputRows": step["output_rows"],
                "durationMs": step["duration_ms"],
                "message": step["message"] or "",
                "status": step["status"],
            }
            for step in (_rowdict(cur, row) for row in cur.fetchall())
        ]
    return result


def get_run_result(run_id: str) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT status FROM dbo.report_run WHERE id = ?", run_id)
        run = cur.fetchone()
        if run is None:
            raise NotFoundError("运行记录不存在。", "RUN_NOT_FOUND")
        if run[0] != "success":
            raise NotFoundError("本次运行没有成功结果。", "RUN_NOT_SUCCESS")
        cur.execute("SELECT result_json FROM dbo.run_result WHERE run_id = ?", run_id)
        snapshot = cur.fetchone()
        if snapshot is None:
            raise NotFoundError("该运行的结果快照已超过保留数量，无法重新打开。", "SNAPSHOT_NOT_FOUND")
        return {"runId": run_id, "result": json.loads(snapshot[0])}


def overview() -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(DISTINCT code) FROM dbo.report_definition WHERE status = 'published'")
        report_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM dbo.data_source")
        source_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*), COALESCE(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), 0) FROM dbo.report_run")
        run_count, success_count = cur.fetchone()
        cur.execute(
            "SELECT TOP (1) code, name, last_test_status, last_test_at, last_test_message, server, database_name "
            "FROM dbo.data_source ORDER BY CASE WHEN code = 'demo_sql' THEN 0 ELSE 1 END, id"
        )
        sql_row = cur.fetchone()
        sql_source = None
        if sql_row:
            sql_source = {
                "code": sql_row[0],
                "name": sql_row[1],
                "status": sql_row[2],
                "testedAt": _iso(sql_row[3]),
                "message": sql_row[4],
                "server": sql_row[5],
                "databaseName": sql_row[6],
            }
        cur.execute(
            "SELECT TOP (1) period, revision_no, note, created_by, created_at FROM dbo.manual_revision "
            "ORDER BY created_at DESC, id DESC"
        )
        manual_row = cur.fetchone()
        latest_manual = None
        if manual_row:
            latest_manual = {
                "period": manual_row[0].strip(),
                "revisionNo": manual_row[1],
                "note": manual_row[2] or "",
                "createdBy": manual_row[3],
                "createdAt": _iso(manual_row[4]),
            }
    batches = list_batches(1)
    return {
        "stats": {
            "reports": report_count,
            "sources": source_count,
            "runs": run_count,
            "successRuns": success_count,
            "successRate": round(success_count / run_count, 4) if run_count else None,
        },
        "recentRuns": list_runs(limit=6),
        "readiness": {
            "sqlSource": sql_source,
            "latestManual": latest_manual,
            "latestBatch": batches[0] if batches else None,
        },
        "latestPeriod": manual.list_periods()[0] if manual.list_periods() else None,
    }
