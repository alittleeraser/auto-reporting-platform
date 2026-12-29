from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .api import _display, current_user, require_admin, require_editor
from .services import funding, ledger_reports, manual_inputs, workspaces


router = APIRouter(prefix="/api")


class WorkspaceRequest(BaseModel):
    code: str = Field(max_length=50)
    name: str = Field(max_length=120)
    description: str = ""


class LedgerRequest(BaseModel):
    code: str = ""
    name: str = ""
    description: str = ""
    columns: list[dict[str, Any]] = Field(default_factory=list)
    rules: dict[str, Any] = Field(default_factory=dict)


class FundingValueRow(BaseModel):
    metric: str = ""
    current: str = ""
    cumulative: str = ""


class FundingValuesRequest(BaseModel):
    period: str
    rows: list[FundingValueRow] = Field(default_factory=list)


class ManualInputTemplateRequest(BaseModel):
    code: str = ""
    name: str = ""
    description: str = ""
    rows: list[Any] = Field(default_factory=list)
    columns: list[dict[str, Any]] = Field(default_factory=list)
    carryForward: bool = False


class ManualInputValuesRequest(BaseModel):
    period: str
    rows: list[dict[str, Any]] = Field(default_factory=list)


class MemberRequest(BaseModel):
    username: str = Field(max_length=80)
    role: str = Field(max_length=20)


class InputTableRequest(BaseModel):
    code: str = Field(max_length=60)
    name: str = Field(max_length=120)
    description: str = ""
    fields: list[dict[str, Any]]


class InputValuesRequest(BaseModel):
    period: str
    values: dict[str, Any]


@router.get("/workspaces")
def list_workspaces(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": workspaces.list_workspaces(user)}


@router.get("/users")
def search_workspace_users(q: str = Query(default="", max_length=80), _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """成员选择器的可检索用户源；仅管理员可调用（成员维护本身也仅管理员）。"""

    return {"items": workspaces.search_users(q)}


@router.post("/workspaces")
def create_workspace(payload: WorkspaceRequest, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"workspace": workspaces.create_workspace(payload.model_dump(), user)}


@router.get("/workspaces/{workspace_id}")
def get_workspace(workspace_id: int, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    detail = workspaces.get_workspace(workspace_id, user)
    return detail


@router.put("/workspaces/{workspace_id}")
def update_workspace(workspace_id: int, payload: WorkspaceRequest, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """管理员可修改工作区名称/说明；code 忽略请求值，保持不变。"""
    return {"workspace": workspaces.update_workspace(workspace_id, payload.model_dump())}


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(workspace_id: int, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """管理员删除工作区；默认工作区与跨工作区引用受保护，其余资产在事务内级联清理。"""
    return workspaces.delete_workspace(workspace_id)


@router.put("/workspaces/{workspace_id}/members")
def set_workspace_member(workspace_id: int, payload: MemberRequest, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"workspace": workspaces.set_workspace_member(workspace_id, payload.model_dump())}


@router.delete("/workspaces/{workspace_id}/members/{username}")
def remove_workspace_member(workspace_id: int, username: str, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"workspace": workspaces.remove_workspace_member(workspace_id, username)}


@router.post("/workspaces/{workspace_id}/input-tables")
def create_input_table(workspace_id: int, payload: InputTableRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"table": workspaces.create_input_table(workspace_id, payload.model_dump(), user)}


@router.get("/project-input-tables/{table_id}")
def get_input_table(table_id: int, period: str | None = Query(default=None, max_length=7), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return workspaces.get_input_table(table_id, period, user)


@router.put("/project-input-tables/{table_id}/values")
def save_input_values(table_id: int, payload: InputValuesRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"table": workspaces.save_input_values(table_id, payload.period, payload.values, user)}


@router.get("/project-input-tables/{table_id}/template.xlsx")
def download_input_template(table_id: int, user: dict[str, Any] = Depends(current_user)) -> Response:
    return Response(
        content=workspaces.input_template_workbook(table_id, user),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="project-input-{table_id}.xlsx"'},
    )


@router.post("/project-input-tables/{table_id}/imports")
async def import_input_values(table_id: int, file: UploadFile = File(...), user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    content = await file.read(workspaces.MAX_IMPORT_BYTES + 1)
    return workspaces.import_input_file(table_id, file.filename or "upload.xlsx", content, user)


@router.post("/funding/imports")
async def import_funding(file: UploadFile = File(...), user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    content = await file.read(funding.MAX_IMPORT_BYTES + 1)
    result = funding.import_funding_workbook(file.filename or "资金情况表.xlsx", content, user)
    result["snapshots"] = funding.list_snapshots()
    return result


@router.get("/funding/snapshots")
def funding_snapshots(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": funding.list_snapshots()}


@router.get("/funding/input-template")
def funding_input_template(period: str = Query(pattern=r"^\d{4}-\d{2}$"), _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return funding.funding_input_template(period)


@router.put("/funding/values")
def save_funding_values(payload: FundingValuesRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return funding.save_funding_values(payload.period, [row.model_dump() for row in payload.rows], user)


@router.get("/manual-input-templates")
def manual_input_template_list(_: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": manual_inputs.list_templates()}


@router.get("/manual-input-catalog")
def manual_input_catalog(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    """全局手工录入入口的完整目录：全局模板 + 有权限项目工作区的局部手工输入表。"""
    globals_ = [{**item, "scope": "global", "scopeLabel": "全局"} for item in manual_inputs.list_templates()]
    return {"items": globals_ + workspaces.list_local_entry_tables(user)}


@router.post("/manual-input-templates")
def manual_input_template_create(payload: ManualInputTemplateRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return manual_inputs.create_template(payload.model_dump(), user)


@router.put("/manual-input-templates/{code}")
def manual_input_template_update(code: str, payload: ManualInputTemplateRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return manual_inputs.update_template(code, payload.model_dump(), user)


@router.get("/manual-input-templates/{code}")
def manual_input_template_get(code: str, period: str = Query(pattern=r"^\d{4}-\d{2}$"), _: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return manual_inputs.get_template(code, period)


@router.put("/manual-input-templates/{code}/values")
def manual_input_template_save(code: str, payload: ManualInputValuesRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return manual_inputs.save_values(code, payload.period, payload.rows, user)


@router.get("/ledgers/{ledger_id}/report.xlsx")
def ledger_report_xlsx(ledger_id: int, period: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"), user: dict[str, Any] = Depends(current_user)) -> Response:
    from urllib.parse import quote
    path, ledger = ledger_reports.generate(ledger_id, user, period)
    filename = path.name
    return Response(content=path.read_bytes(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@router.get("/ledgers/options")
def ledger_options(_: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    from .services import ledger_engine
    return ledger_engine.source_options()


@router.post("/workspaces/{workspace_id}/ledgers")
def create_ledger(workspace_id: int, payload: LedgerRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    result = ledger_reports.create_ledger(workspace_id, payload.model_dump(), user)
    return {"ledger": {"id": result["id"]}}


@router.put("/ledgers/{ledger_id}")
def update_ledger(ledger_id: int, payload: LedgerRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return ledger_reports.update_ledger(ledger_id, payload.model_dump(), user)


@router.delete("/ledgers/{ledger_id}")
def delete_ledger(ledger_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    ledger_reports.delete_ledger(ledger_id, user)
    return {"ok": True}


@router.get("/ledgers/{ledger_id}/preview")
def preview_ledger(ledger_id: int, period: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return ledger_reports.preview_ledger(ledger_id, user, period)
