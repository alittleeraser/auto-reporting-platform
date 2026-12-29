"""上下文表样的草稿、发布、运行快照与导出。"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import secrets
from datetime import datetime, timezone
from typing import Any

from .. import db
from . import context_engine, dataset_store
from .errors import ConflictError, NotFoundError, ServiceError
from .manual import list_periods
from .workspaces import ensure_access

logger = logging.getLogger("hengbao.context")
CODE_RE = context_engine.TEMPLATE_CODE_RE


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: Any) -> str | None:
    return None if value is None else value.isoformat() + "Z"


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _checksum(spec: dict[str, Any]) -> str:
    raw = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _assert_valid(spec: dict[str, Any], fields: list[dict[str, str]]) -> None:
    report = context_engine.validate_context_spec(spec, fields)
    if not report["ok"]:
        first = report["issues"][0]
        raise ServiceError(
            f"字段规则校验未通过：{first['message']}",
            code="CONTEXT_DEFINITION_INVALID",
            status=422,
            details={"issues": report["issues"]},
        )


def _template_row(cur: Any, code: str) -> dict[str, Any]:
    cur.execute("SELECT * FROM dbo.context_template WHERE code = ?", code)
    row = cur.fetchone()
    if row is None:
        raise NotFoundError("上下文表样不存在。", "CONTEXT_TEMPLATE_NOT_FOUND")
    return _rowdict(cur, row)


def _detail(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "template": {
            "code": row["code"], "name": row["name"], "description": row.get("description") or "",
            "workspaceId": row["workspace_id"], "datasetCode": row["dataset_code"], "engine": "context",
            "createdBy": row["created_by"], "createdAt": _iso(row.get("created_at")),
        },
        "workspaceId": row["workspace_id"], "datasetCode": row["dataset_code"],
        "draft": json.loads(row["draft_json"]), "draftRevision": int(row["draft_revision"]),
        "draftUpdatedBy": row["draft_updated_by"], "draftUpdatedAt": _iso(row.get("draft_updated_at")),
        "publishedVersion": row.get("published_version"), "periods": list_periods(),
    }


def _accessible(code: str, user: dict[str, Any] | None) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        row = _template_row(conn.cursor(), code)
    if user is not None:
        ensure_access(user, int(row["workspace_id"]))
    return row


def get_detail(code: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    row = _accessible(code, user)
    detail = _detail(row)
    if detail["publishedVersion"]:
        with db.meta_connection(autocommit=True) as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT version,published_by,published_at,checksum FROM dbo.context_template_version WHERE template_id=? AND version=?",
                row["id"], detail["publishedVersion"],
            )
            version = cur.fetchone()
            if version:
                detail["published"] = {"version": version[0], "publishedBy": version[1], "publishedAt": _iso(version[2]), "checksum": version[3]}
    return detail


def list_templates(user: dict[str, Any]) -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.context_template ORDER BY id")
        rows = [_rowdict(cur, row) for row in cur.fetchall()]
    result = []
    for row in rows:
        try:
            ensure_access(user, int(row["workspace_id"]))
        except ServiceError:
            continue
        result.append({
            "code": row["code"], "name": row["name"], "description": row.get("description") or "", "workspaceId": row["workspace_id"],
            "datasetCode": row["dataset_code"], "engine": "context", "draftRevision": row["draft_revision"], "publishedVersion": row["published_version"],
            "periods": list_periods(),
        })
    return result


def delete_template(code: str, user: dict[str, Any]) -> dict[str, Any]:
    """永久删除上下文表样及其版本、正式运行和快照；Dataset 与事实数据保持不变。"""

    if user.get("role") != "admin":
        raise ServiceError("只有平台管理员可以删除上下文表样。", code="CONTEXT_DEFINE_FORBIDDEN", status=403)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id,name,workspace_id FROM dbo.context_template WITH (UPDLOCK, HOLDLOCK) WHERE code=?", code)
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("上下文表样不存在或已被删除。", "CONTEXT_TEMPLATE_NOT_FOUND")
        template_id, name, workspace_id = row[0], row[1], row[2]
        cur.execute("SELECT COUNT(*) FROM dbo.context_template_version WHERE template_id=?", template_id)
        versions = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM dbo.context_run WHERE template_code=?", code)
        runs = int(cur.fetchone()[0])
        cur.execute("DELETE FROM dbo.context_result WHERE run_id IN (SELECT id FROM dbo.context_run WHERE template_code=?)", code)
        cur.execute("DELETE FROM dbo.context_run WHERE template_code=?", code)
        cur.execute("DELETE FROM dbo.context_template_version WHERE template_id=?", template_id)
        cur.execute("DELETE FROM dbo.context_template WHERE id=?", template_id)
    return {"deleted": True, "code": code, "name": name, "workspaceId": workspace_id, "deletedVersions": versions, "deletedRuns": runs}


def create_template(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") not in {"admin", "editor"}:
        raise ServiceError("查看用户不能新建上下文表样。", code="CONTEXT_DEFINE_FORBIDDEN", status=403)
    code = str(payload.get("code") or "").strip()
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    spec = payload.get("spec") if isinstance(payload.get("spec"), dict) else {}
    spec = copy.deepcopy(spec)
    spec.update({"code": code, "name": name})
    if user.get("role") not in {"admin", "editor"}:
        raise ServiceError("查看用户不能新建上下文表样。", code="CONTEXT_DEFINE_FORBIDDEN", status=403)
    if not CODE_RE.match(code) or not name or len(name) > 160:
        raise ServiceError("上下文表样编码或名称不正确。", code="CONTEXT_TEMPLATE_INVALID", status=422)
    context_engine.validate_spec_shape(spec)
    dataset = dataset_store.get_dataset(spec["dataset"], user)
    _assert_valid(spec, dataset["fields"])
    if not dataset.get("workspaceId"):
        raise ServiceError("上下文表样当前要求 Dataset 归属项目工作区。", code="CONTEXT_DATASET_SCOPE_INVALID", status=422)
    workspace_id = int(payload.get("workspaceId") or dataset["workspaceId"])
    # 输出表样按报告/业务归入工作区，Dataset 是可被多个输出工作区复用的数据资产；
    # 访问控制以表样所属工作区为准，数据写入仍由 Dataset 自己的权限保护。
    ensure_access(user, workspace_id, write=True)
    now = _now()
    display = str(user.get("display_name") or user.get("username") or "管理员")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.context_template WHERE code=?", code)
        if cur.fetchone():
            raise ConflictError("上下文表样编码已存在。", "CONTEXT_TEMPLATE_CODE_EXISTS")
        cur.execute(
            "INSERT INTO dbo.context_template (workspace_id,code,name,description,dataset_code,draft_json,draft_revision,draft_updated_by,draft_updated_at,created_by,created_at) "
            "VALUES (?,?,?,?,?,?,1,?,?,?,?)",
            workspace_id, code, name[:160], description[:500] or None, spec["dataset"], json.dumps(spec, ensure_ascii=False), display, now, display, now,
        )
    return get_detail(code, user)


def save_draft(code: str, spec: Any, base_revision: int, user: dict[str, Any]) -> dict[str, Any]:
    row = _accessible(code, user)
    ensure_access(user, int(row["workspace_id"]), write=True)
    if user.get("role") not in {"admin", "editor"}:
        raise ServiceError("查看用户不能修改上下文表样。", code="CONTEXT_DEFINE_FORBIDDEN", status=403)
    if not isinstance(spec, dict):
        raise ServiceError("上下文表样定义必须为对象。", code="CONTEXT_TEMPLATE_INVALID", status=422)
    normalized = copy.deepcopy(spec)
    normalized["code"] = code
    normalized["name"] = row["name"]
    normalized.pop("datasetVersion", None)
    context_engine.validate_spec_shape(normalized)
    dataset = dataset_store.get_dataset(normalized["dataset"], user)
    _assert_valid(normalized, dataset["fields"])
    display = str(user.get("display_name") or user.get("username") or "管理员")
    now = _now()
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id,draft_revision FROM dbo.context_template WITH (UPDLOCK,HOLDLOCK) WHERE code=?", code)
        current = cur.fetchone()
        if current is None:
            raise NotFoundError("上下文表样不存在。", "CONTEXT_TEMPLATE_NOT_FOUND")
        if int(current[1]) != int(base_revision):
            raise ConflictError("草稿已被更新，请刷新后重试。", "CONTEXT_DRAFT_CONFLICT")
        cur.execute(
            "UPDATE dbo.context_template SET draft_json=?,draft_revision=draft_revision+1,draft_updated_by=?,draft_updated_at=?,dataset_code=? WHERE id=?",
            json.dumps(normalized, ensure_ascii=False), display, now, normalized["dataset"], current[0],
        )
    return get_detail(code, user)


def publish_template(code: str, base_revision: int, user: dict[str, Any]) -> dict[str, Any]:
    row = _accessible(code, user)
    ensure_access(user, int(row["workspace_id"]), write=True)
    if user.get("role") not in {"admin", "editor"}:
        raise ServiceError("查看用户不能发布上下文表样。", code="CONTEXT_DEFINE_FORBIDDEN", status=403)
    detail = _detail(row)
    period = detail["periods"][0] if detail["periods"] else datetime.now(timezone.utc).strftime("%Y-%m")
    _assert_valid(detail["draft"], dataset_store.get_dataset(detail["datasetCode"], user)["fields"])
    sample_parameters = {p["code"]: str(p.get("default") or "示例值") for p in detail["draft"].get("parameters") or []}
    context_engine.evaluate(detail["draft"], period, parameters=sample_parameters, user=user)
    checksum = _checksum(detail["draft"])
    display = str(user.get("display_name") or user.get("username") or "管理员")
    now = _now()
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id,draft_revision FROM dbo.context_template WITH (UPDLOCK,HOLDLOCK) WHERE code=?", code)
        current = cur.fetchone()
        if current is None:
            raise NotFoundError("上下文表样不存在。", "CONTEXT_TEMPLATE_NOT_FOUND")
        if int(current[1]) != int(base_revision):
            raise ConflictError("草稿已更新，请刷新后再发布。", "CONTEXT_DRAFT_CONFLICT")
        cur.execute("SELECT COALESCE(MAX(version),0) FROM dbo.context_template_version WHERE template_id=?", current[0])
        version = int(cur.fetchone()[0]) + 1
        cur.execute(
            "INSERT INTO dbo.context_template_version (template_id,version,spec_json,checksum,published_by,published_at) VALUES (?,?,?,?,?,?)",
            current[0], version, json.dumps(detail["draft"], ensure_ascii=False), checksum, display, now,
        )
        cur.execute("UPDATE dbo.context_template SET published_version=? WHERE id=?", version, current[0])
    return get_detail(code, user)


def _published_spec(row: dict[str, Any]) -> tuple[dict[str, Any], int]:
    version = row.get("published_version")
    if not version:
        raise ServiceError("上下文表样尚未发布，请先发布一个版本。", code="CONTEXT_NOT_PUBLISHED", status=409)
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT spec_json FROM dbo.context_template_version WHERE template_id=? AND version=?", row["id"], version)
        found = cur.fetchone()
    if not found:
        raise NotFoundError("上下文表样版本不存在。", "CONTEXT_VERSION_NOT_FOUND")
    return json.loads(found[0]), int(version)


def preview(code: str, user: dict[str, Any], period: str, parameters: dict[str, Any] | None = None, *, spec: Any | None = None, method: str = "POST") -> dict[str, Any]:
    row = _accessible(code, user)
    if spec is not None:
        if user.get("role") not in {"admin", "editor"}:
            raise ServiceError("查看用户不能预览未保存草稿。", code="CONTEXT_DEFINE_FORBIDDEN", status=403)
        source = copy.deepcopy(spec)
        source["code"] = code
        source["name"] = row["name"]
        context_engine.validate_spec_shape(source)
        _assert_valid(source, dataset_store.get_dataset(source["dataset"], user)["fields"])
    elif method == "GET" or not row.get("published_version"):
        source = json.loads(row["draft_json"])
    else:
        source = json.loads(row["draft_json"])
    result = context_engine.evaluate(source, period, parameters=parameters, user=user)
    result.update({"mode": "preview", "templateCode": code, "templateName": row["name"], "spec": source})
    return result


def run_template(code: str, period: str, parameters: dict[str, Any] | None, user: dict[str, Any]) -> dict[str, Any]:
    row = _accessible(code, user)
    spec, version = _published_spec(row)
    dataset = dataset_store.get_dataset(spec["dataset"], user)
    pinned_dataset_version = int(dataset["currentVersion"])
    started = _now()
    run_id = f"CRUN-{started.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3).upper()}"
    creator = str(user.get("display_name") or user.get("username") or "未知用户")
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO dbo.context_run (id,template_code,template_version,period,dataset_code,dataset_version,status,started_at,created_by) VALUES (?,?,?,?,?,?,'running',?,?)",
            run_id, code, version, period, spec["dataset"], pinned_dataset_version, started, creator,
        )
    try:
        result = context_engine.evaluate(spec, period, parameters=parameters, dataset_version=pinned_dataset_version, user=user)
        result.update({"mode": "official", "templateCode": code, "templateName": row["name"], "templateVersion": version, "runId": run_id, "generatedAt": _iso(_now()), "createdBy": creator})
        context_engine.validate_spec_shape(spec)
    except Exception as exc:
        finished = _now()
        error_code = getattr(exc, "code", "CONTEXT_RUN_INTERNAL_ERROR")
        message = getattr(exc, "message", str(exc)) if isinstance(exc, ServiceError) else "上下文表样生成发生内部错误。"
        if not isinstance(exc, ServiceError):
            logger.exception("Unexpected context run failure %s", run_id)
        with db.meta_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE dbo.context_run SET status='failed',finished_at=?,duration_ms=?,error_code=?,error_message=? WHERE id=?", finished, max(0, int((finished - started).total_seconds() * 1000)), str(error_code)[:80], str(message)[:800], run_id)
        if isinstance(exc, ServiceError):
            raise
        raise ServiceError("上下文表样生成失败。", code="CONTEXT_RUN_INTERNAL_ERROR", status=500) from exc
    finished = _now()
    duration = max(0, int((finished - started).total_seconds() * 1000))
    result.update({"durationMs": duration, "finishedAt": _iso(finished)})
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE dbo.context_run SET status='success',finished_at=?,duration_ms=? WHERE id=?", finished, duration, run_id)
        cur.execute("INSERT INTO dbo.context_result (run_id,result_json,created_at) VALUES (?,?,?)", run_id, json.dumps(result, ensure_ascii=False), finished)
    return {"runId": run_id, "status": "success", "result": result}


def list_runs(code: str, user: dict[str, Any], limit: int = 20) -> list[dict[str, Any]]:
    _accessible(code, user)
    limit = max(1, min(int(limit), 100))
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            f"SELECT TOP ({limit}) r.id,r.template_version,r.period,r.dataset_version,r.status,r.created_by,r.started_at,r.finished_at,r.duration_ms,r.error_code,r.error_message,"
            "CASE WHEN EXISTS(SELECT 1 FROM dbo.context_result s WHERE s.run_id=r.id) THEN 1 ELSE 0 END AS has_snapshot "
            "FROM dbo.context_run r WHERE r.template_code=? ORDER BY r.started_at DESC,r.id DESC", code,
        )
        return [
            {"id": r["id"], "templateVersion": r["template_version"], "period": str(r["period"]).strip(), "datasetVersion": r["dataset_version"], "status": r["status"], "createdBy": r["created_by"], "startedAt": _iso(r["started_at"]), "finishedAt": _iso(r["finished_at"]), "durationMs": r["duration_ms"], "errorCode": r["error_code"], "errorMessage": r["error_message"], "hasSnapshot": bool(r["has_snapshot"])}
            for r in (_rowdict(cur, row) for row in cur.fetchall())
        ]


def get_run(run_id: str, user: dict[str, Any]) -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.context_run WHERE id=?", run_id)
        raw = cur.fetchone()
        if raw is None:
            raise NotFoundError("上下文运行不存在。", "CONTEXT_RUN_NOT_FOUND")
        run = _rowdict(cur, raw)
        ensure_access(user, int(_template_row(cur, run["template_code"])["workspace_id"]))
        if run["status"] != "success":
            raise NotFoundError("该上下文运行没有成功结果。", "CONTEXT_RUN_NOT_SUCCESS")
        cur.execute("SELECT result_json FROM dbo.context_result WHERE run_id=?", run_id)
        snapshot = cur.fetchone()
        if snapshot is None:
            raise NotFoundError("上下文结果快照不存在。", "CONTEXT_SNAPSHOT_NOT_FOUND")
        result = json.loads(snapshot[0])
        cur.execute("SELECT v.spec_json FROM dbo.context_template_version v INNER JOIN dbo.context_template t ON t.id=v.template_id WHERE t.code=? AND v.version=?", run["template_code"], run["template_version"])
        version = cur.fetchone()
    return {"runId": run_id, "templateCode": run["template_code"], "workspaceId": None, "result": result, "spec": json.loads(version[0]) if version else None}


def export_workbook(code: str, user: dict[str, Any], period: str, parameters: dict[str, Any] | None = None, run_id: str | None = None) -> tuple[bytes, str]:
    row = _accessible(code, user)
    if run_id:
        payload = get_run(run_id, user)
        if payload["result"].get("templateCode") != code:
            raise ServiceError("该快照不属于当前上下文表样。", code="CONTEXT_EXPORT_MISMATCH", status=422)
        result, spec = payload["result"], payload["spec"]
    else:
        spec = json.loads(row["draft_json"])
        result = context_engine.evaluate(spec, period, parameters=parameters, user=user)
        result.update({"mode": "preview", "templateCode": code, "templateName": row["name"], "templateVersion": row.get("published_version") or "draft"})
    return context_engine.to_workbook(result, spec)
