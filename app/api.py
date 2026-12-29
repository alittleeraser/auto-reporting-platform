from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Request, Response, UploadFile
from pydantic import BaseModel, Field

from . import __version__
from .config import settings
from .demo_data import invalid_bytes, revised_bytes, template_bytes
from .security import create_session_token, read_session_token
from .services import auth_service, imports, login_guard, manual, reports, sources
from .services.errors import ForbiddenError, ServiceError, UnauthorizedError


logger = logging.getLogger("hengbao.api")
router = APIRouter(prefix="/api")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


class SourceCreateRequest(BaseModel):
    code: str | None = Field(default=None, max_length=40)
    name: str = Field(max_length=120)
    server: str = Field(max_length=200)
    databaseName: str = Field(max_length=120)
    authMode: str = "trusted"
    username: str = ""
    password: str = ""
    description: str = ""


class ManualRow(BaseModel):
    projectCode: str
    targetAmountWan: str | int | float | None = None


class ManualSaveRequest(BaseModel):
    rows: list[ManualRow]
    note: str = ""
    baseRevisionId: int | None = None


def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(settings.cookie_name)
    payload = read_session_token(token)
    if payload is None:
        raise UnauthorizedError()
    user = auth_service.get_user_by_id(int(payload["uid"]))
    if user is None or not user.get("is_active", True):
        raise UnauthorizedError()
    if int(payload.get("sv") or 0) != int(user.get("session_version") or 1):
        raise UnauthorizedError("登录状态已失效，请重新登录。")
    return user


def require_admin(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise ForbiddenError("该操作仅平台管理员可用，当前账号没有管理权限。")
    return user


def require_editor(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    """业务编辑角色（管理员或编辑用户）可维护报表内容；平台管理操作仍仅管理员。"""
    if user.get("role") not in {"admin", "editor"}:
        raise ForbiddenError("查看用户为只读账号，不能编辑或保存业务数据。")
    return user


def _display(user: dict[str, Any]) -> str:
    return user.get("display_name") or user.get("username") or "未知用户"


def _xlsx_response(filename: str, data: bytes) -> Response:
    ascii_name = "monthly-output-report.xlsx"
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    }
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "automated-reporting-platform", "version": __version__}


@router.post("/auth/login")
def login(payload: LoginRequest, request: Request) -> Response:
    source = request.client.host if request.client else "unknown"
    login_guard.check_login_allowed(source, payload.username)
    try:
        user = auth_service.authenticate(payload.username, payload.password)
    except UnauthorizedError:
        login_guard.record_login_failure(source, payload.username)
        raise
    login_guard.clear_login_failures(source, payload.username)
    token = create_session_token(user)
    body = {"user": auth_service.public_user(user)}
    response = Response(
        content=__import__("json").dumps(body, ensure_ascii=False),
        media_type="application/json",
    )
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_hours * 3600,
        path="/",
    )
    return response


@router.post("/auth/logout")
def logout() -> Response:
    response = Response(
        content='{"ok":true}', media_type="application/json"
    )
    response.delete_cookie(settings.cookie_name, path="/")
    return response


@router.get("/auth/me")
def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"user": auth_service.public_user(user)}


@router.get("/overview")
def get_overview(_: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return reports.overview()


@router.get("/sources")
def get_sources(_: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    items = sources.list_sources()
    usage = {
        "demo_sql": {"status": "在使用", "kind": "内置报表取数模型", "title": "项目月度产值执行表、经济运行表", "detail": "运行报表时实时只读项目主数据与合同台账（project_master），进入报表加工流水线；不是直接拷贝进数据集。"},
        "entries_sql": {"status": "在使用", "kind": "BAL / PL 语义模型", "title": "固定表样取数与非金融企业申报表", "detail": "BAL 按账簿、科目、期间与币别读取凭证年度分表；PL 基于同一账簿计算损益，包括本轮新增的原币卢布口径。"},
    }
    for item in items:
        item["usage"] = usage.get(item.get("code"), {"status": "已登记·未绑定", "kind": "通用 SQL Server 连接", "title": "尚未接入表样或语义模型", "detail": "当前平台仅支持已登记的内置取数模型。新登记的连接可测试连通性，但不会自动出现在表样字段或数据集中；需在服务端定义受控只读查询/语义模型后才能被正式引用。"})
    return {"items": items}


@router.post("/sources")
def add_source(
    payload: SourceCreateRequest,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    source = sources.create_source(payload.model_dump(), _display(user))
    return {"source": source}


@router.post("/sources/{source_id}/test")
def test_source(source_id: int, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return sources.test_source(source_id)


@router.get("/manual/targets")
def get_targets(period: str, _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return manual.get_targets(period)


@router.put("/manual/targets/{period}")
def save_targets(
    period: str,
    payload: ManualSaveRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    return manual.save_targets(
        period,
        rows=[row.model_dump() for row in payload.rows],
        note=payload.note,
        base_revision_id=payload.baseRevisionId,
        created_by=_display(user),
    )


@router.get("/imports")
def get_imports(limit: int = 60, _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": imports.list_batches(limit)}


@router.get("/imports/template")
def get_import_template(_: dict[str, Any] = Depends(current_user)) -> Response:
    return _xlsx_response("模板_月度实际完成.xlsx", template_bytes())


@router.get("/imports/samples/{kind}")
def get_import_sample(kind: str, _: dict[str, Any] = Depends(current_user)) -> Response:
    if kind == "revised":
        return _xlsx_response("月度实际完成_2026-11_修订.xlsx", revised_bytes())
    if kind == "invalid":
        return _xlsx_response("月度实际完成_2026-11_错误示例.xlsx", invalid_bytes())
    raise ServiceError("未知的示例文件类型。", code="SAMPLE_NOT_FOUND", status=404)


@router.get("/imports/{batch_id}/file")
def download_import(batch_id: int, _: dict[str, Any] = Depends(current_user)) -> Response:
    filename, data = imports.get_batch_file(batch_id)
    return _xlsx_response(filename, data)


@router.post("/imports/monthly-actual")
async def upload_import(
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    data = await file.read(settings.max_upload_bytes + 1)
    await file.close()
    if len(data) > settings.max_upload_bytes:
        raise ServiceError("文件超过 5 MB 上限，请拆分后上传。", code="IMPORT_TOO_LARGE", status=413)
    batch = imports.upload_actuals(data, file.filename, _display(user))
    return {"batch": batch}


@router.get("/reports")
def get_reports(_: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": reports.list_reports()}


@router.get("/reports/{code}")
def get_report(code: str, _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return reports.get_report_detail(code)


@router.post("/reports/{code}/runs")
def run_report(
    code: str,
    params: dict[str, Any] = Body(default_factory=dict),
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    return reports.execute_report(code, params, user)


@router.get("/runs")
def get_runs(
    limit: int = 50,
    report_code: str | None = None,
    status: str | None = None,
    _: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    return {"items": reports.list_runs(limit=limit, report_code=report_code, status=status)}


@router.get("/runs/{run_id}/result")
def get_run_result(run_id: str, _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return reports.get_run_result(run_id)


@router.get("/runs/{run_id}")
def get_run(run_id: str, _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return reports.get_run(run_id)
