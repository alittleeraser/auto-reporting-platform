from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .api import _display, current_user, require_admin, require_editor
from .services import public_variables, template_excel_export, worksheet, workspaces
from .services.errors import ForbiddenError


router = APIRouter(prefix="/api")


class PublicVariableRequest(BaseModel):
    code: str | None = Field(default=None, max_length=64)
    name: str = Field(max_length=80)
    description: str = ""
    expression: str = Field(max_length=1200)
    format: str = "number2"
    workspaceId: int | None = None


class DraftRequest(BaseModel):
    spec: dict[str, Any]
    baseRevision: int


class PreviewRequest(BaseModel):
    spec: dict[str, Any] | None = None
    period: str


class PublishRequest(BaseModel):
    baseRevision: int


class TemplateInfoRequest(BaseModel):
    name: str = Field(max_length=160)
    description: str = Field(default="", max_length=500)


class TemplateRunRequest(BaseModel):
    period: str


class ValidateLocalRequest(BaseModel):
    variables: list[dict[str, Any]]


class TemplateInputsRequest(BaseModel):
    period: str
    values: dict[str, Any]


class TemplateExportRequest(BaseModel):
    period: str
    runId: str | None = None
    spec: dict[str, Any] | None = None


class AuthoringPreviewRequest(BaseModel):
    expression: str = Field(max_length=1600)
    period: str = Field(max_length=7)
    workspaceId: int | None = None
    query: dict[str, Any] | None = None
    format: str = "number2"


@router.post("/authoring/preview-value")
def authoring_preview_value(payload: AuthoringPreviewRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    """取数向导写前实时预览，只读计算，不修改模板或数据。"""
    if payload.workspaceId is not None:
        workspaces.ensure_access(user, int(payload.workspaceId))
    return {"result": worksheet.preview_expression(payload.expression, payload.period, payload.workspaceId, payload.query, payload.format, user=user)}


def _accessible_template(code: str, user: dict[str, Any]) -> dict[str, Any]:
    """表样详情、输入、运行、导出统一的成员校验入口。"""

    detail = worksheet.get_template_detail(code)
    workspaces.ensure_access(user, detail["workspaceId"])
    return detail


def _accessible_run(run_id: str, user: dict[str, Any]) -> dict[str, Any]:
    payload = worksheet.get_template_run_result(run_id)
    workspace_id = payload.get("workspaceId")
    if workspace_id is None:
        if user.get("role") != "admin":
            raise ForbiddenError("该历史运行没有工作区归属，仅平台管理员可查看。")
    else:
        workspaces.ensure_access(user, int(workspace_id))
    return payload


@router.get("/public-variables")
def get_public_variables(
    workspaceId: int | None = Query(default=None),
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    if workspaceId is not None:
        workspaces.ensure_access(user, workspaceId)
    return {"items": public_variables.list_public_variables(workspaceId)}


def _ensure_variable_access(user: dict[str, Any], variable: dict[str, Any]) -> None:
    if variable.get("scope") == "project" and user.get("role") != "admin":
        workspaces.ensure_access(user, int(variable["workspaceId"]))


@router.get("/public-variable-catalog")
def public_variable_catalog(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    """数据层公共变量管理目录：全局 + 当前用户可见工作区的局部变量，附归属名称与版本信息。"""
    spaces = workspaces.list_workspaces(user)
    names = {int(w["id"]): str(w["name"]) for w in spaces}
    items = []
    for item in public_variables.list_public_variables():
        items.append({**item, "workspaceName": "全局", "canEdit": user.get("role") == "admin"})
    for wid, name in names.items():
        for item in public_variables.list_project_variables(wid):
            can_edit = user.get("role") in {"admin", "editor"}
            items.append({**item, "workspaceName": name, "canEdit": can_edit})
    return {"items": items, "canCreateGlobal": user.get("role") == "admin", "canCreateLocal": user.get("role") in {"admin", "editor"}, "workspaces": [{"id": int(w["id"]), "name": w["name"]} for w in spaces]}


@router.get("/public-variables/{code}/versions")
def public_variable_versions(code: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    data = public_variables.list_variable_versions(code)
    _ensure_variable_access(user, data["variable"])
    return data


@router.post("/public-variables")
def add_public_variable(
    payload: PublicVariableRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    if payload.workspaceId is None:
        if user.get("role") != "admin":
            raise ForbiddenError("全局公共变量影响所有工作区，仅平台管理员可新建。")
    else:
        workspaces.ensure_access(user, int(payload.workspaceId), write=True)
    variable = public_variables.create_public_variable(payload.model_dump(), _display(user))
    return {"variable": variable}


@router.put("/public-variables/{code}")
def revise_public_variable(
    code: str,
    payload: PublicVariableRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    existing = public_variables.get_public_variable(code)
    if existing.get("scope") == "project":
        workspaces.ensure_access(user, int(existing["workspaceId"]), write=True)
    elif user.get("role") != "admin":
        raise ForbiddenError("全局公共变量仅平台管理员可修改。")
    payload.workspaceId = existing.get("workspaceId")
    variable = public_variables.update_public_variable(code, payload.model_dump(), _display(user))
    return {"variable": variable}


@router.get("/templates")
def get_templates(
    workspaceId: int | None = Query(default=None),
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    if workspaceId is not None:
        workspaces.ensure_access(user, workspaceId)
        return {"items": worksheet.list_templates(workspaceId)}
    if user.get("role") == "admin":
        return {"items": worksheet.list_templates()}
    allowed = {item["id"] for item in workspaces.list_workspaces(user)}
    return {"items": [item for item in worksheet.list_templates() if item.get("workspaceId") in allowed]}


@router.get("/templates/{code}")
def get_template(code: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return _accessible_template(code, user)


@router.put("/templates/{code}/info")
def update_template_info(
    code: str,
    payload: TemplateInfoRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    """修改固定表样名称和说明；表样编码、草稿定义与已发布版本保持不变。"""
    detail = _accessible_template(code, user)
    if detail.get("workspaceId") is not None:
        workspaces.ensure_access(user, int(detail["workspaceId"]), write=True)
    return worksheet.update_template_metadata(code, payload.name, payload.description, _display(user))


@router.delete("/templates/{code}")
def delete_template(code: str, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """永久删除固定表样；需管理员权限，前端有编码确认。"""

    return worksheet.delete_template(code, _display(user))


@router.put("/templates/{code}/draft")
def save_template_draft(
    code: str,
    payload: DraftRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return worksheet.save_draft(code, payload.spec, payload.baseRevision, _display(user), user=user)


@router.get("/templates/{code}/inputs")
def get_template_inputs(
    code: str,
    period: str = Query(min_length=7, max_length=7),
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return worksheet.get_template_inputs(code, period)


@router.put("/templates/{code}/inputs")
def save_template_inputs(
    code: str,
    payload: TemplateInputsRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return worksheet.set_template_inputs(code, payload.period, payload.values, _display(user))


@router.post("/templates/{code}/variables/validate")
def validate_template_variables(
    code: str,
    payload: ValidateLocalRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return worksheet.validate_local_variable(code, {"variables": payload.variables})


@router.post("/templates/{code}/preview")
def preview_template(
    code: str,
    payload: PreviewRequest,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    detail = _accessible_template(code, user)
    spec = payload.spec
    if spec is None:
        spec = detail["draft"]
    return worksheet.preview_template(code, spec, payload.period, user)


@router.post("/templates/{code}/publish")
def publish_template(
    code: str,
    payload: PublishRequest,
    user: dict[str, Any] = Depends(require_editor),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return worksheet.publish_template(code, payload.baseRevision, _display(user), user=user)


@router.post("/templates/{code}/runs")
def run_template(
    code: str,
    payload: TemplateRunRequest,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return worksheet.run_template(code, payload.period, user)


@router.get("/templates/{code}/runs")
def get_template_runs(
    code: str,
    limit: int = 12,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    _accessible_template(code, user)
    return {"items": worksheet.list_template_runs(code, limit)}


@router.get("/template-runs/{run_id}/result")
def get_template_run_result(run_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return _accessible_run(run_id, user)


@router.post("/templates/{code}/export.xlsx")
def export_template_xlsx(code: str, payload: TemplateExportRequest, user: dict[str, Any] = Depends(current_user)) -> Response:
    from urllib.parse import quote
    content, filename = template_excel_export.export_template(code, payload.period, user, payload.runId, payload.spec)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})
