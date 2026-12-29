"""Dataset 与上下文表样 API。"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .api import _display, current_user, require_admin, require_editor
from .services import context_engine, context_templates, dataset_store, worksheet, workspaces
from .services.errors import NotFoundError

router = APIRouter(prefix="/api")


class DatasetRequest(BaseModel):
    code: str = Field(default="", max_length=60)
    name: str = Field(max_length=160)
    description: str = ""
    workspaceId: int | None = None
    primaryKey: str = Field(max_length=80)
    fields: list[dict[str, Any]]


class DatasetRowRequest(BaseModel):
    values: dict[str, Any]
    mode: str = "append"
    note: str = ""


class ContextTemplateRequest(BaseModel):
    code: str = Field(max_length=60)
    name: str = Field(max_length=160)
    description: str = ""
    workspaceId: int | None = None
    spec: dict[str, Any] = Field(default_factory=dict)


class ContextDraftRequest(BaseModel):
    spec: dict[str, Any]
    baseRevision: int


class ContextPublishRequest(BaseModel):
    baseRevision: int


class ContextPreviewRequest(BaseModel):
    period: str
    parameters: dict[str, Any] | None = None
    spec: dict[str, Any] | None = None


class ContextValidateRequest(BaseModel):
    spec: dict[str, Any]


class ContextRunRequest(BaseModel):
    period: str
    parameters: dict[str, Any] | None = None


class ContextExportRequest(BaseModel):
    period: str
    parameters: dict[str, Any] | None = None
    runId: str | None = None


@router.get("/datasets")
def datasets(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": dataset_store.list_datasets(user)}


@router.post("/datasets")
def create_dataset(payload: DatasetRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"dataset": dataset_store.create_dataset(payload.model_dump(), user)}


@router.get("/datasets/{code}")
def dataset_detail(code: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"dataset": dataset_store.get_dataset(code, user)}


@router.put("/datasets/{code}")
def dataset_update(code: str, payload: DatasetRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"dataset": dataset_store.update_dataset(code, payload.model_dump(), user)}


@router.delete("/datasets/{code}")
def dataset_delete(code: str, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    """永久删除未被表样引用的数据集；管理员和编辑用户可操作，引用检查在服务层事务内完成。"""
    return dataset_store.delete_dataset(code, user)


@router.get("/datasets/{code}/template.xlsx")
def dataset_import_template(code: str, user: dict[str, Any] = Depends(current_user)) -> Response:
    content, filename = dataset_store.export_workbook(code, blank=True, user=user)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@router.get("/datasets/{code}/export.xlsx")
def dataset_export(code: str, version: int | None = Query(default=None, ge=0), user: dict[str, Any] = Depends(current_user)) -> Response:
    content, filename = dataset_store.export_workbook(code, version=version, blank=False, user=user)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@router.get("/datasets/{code}/rows")
def dataset_rows(code: str, version: int | None = Query(default=None, ge=0), limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return dataset_store.stored_rows(code, version, user, limit=limit, offset=offset)


@router.get("/datasets/{code}/rows/{key}")
def dataset_row(code: str, key: str, version: int | None = Query(default=None, ge=0), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    data = dataset_store.stored_rows(code, version, user)
    for row in data["rows"]:
        if str(row.get(data["primaryKey"])) == key:
            return {"row": row, "version": data["version"], "fields": data["fields"]}
    raise NotFoundError(f"数据集 {code} 不存在主键：{key}", "DATASET_ROW_NOT_FOUND")


@router.post("/datasets/{code}/imports")
async def import_dataset(
    code: str,
    user: dict[str, Any] = Depends(require_editor),
    file: UploadFile = File(...),
    mode: str = Form(default="append"),
    note: str = Form(default=""),
) -> dict[str, Any]:
    content = await file.read(dataset_store.MAX_IMPORT_BYTES + 1)
    await file.close()
    result = dataset_store.import_workbook(code, file.filename or "dataset.xlsx", content, mode=mode, note=note, user=user)
    return {"import": result}


@router.post("/datasets/{code}/rows")
def save_dataset_row(code: str, payload: DatasetRowRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    result = dataset_store.import_rows(code, [payload.values], mode=payload.mode, source_type="manual", note=payload.note, user_display=_display(user), user=user)
    return {"import": result}


@router.delete("/datasets/{code}/rows/{key}")
def delete_dataset_row(code: str, key: str, note: str = Query(default="", max_length=500), user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"import": dataset_store.delete_rows(code, [key], note=note, user_display=_display(user), user=user)}


@router.get("/context-templates")
def context_template_list(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": context_templates.list_templates(user)}


@router.get("/template-assets")
def unified_template_assets(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    """统一表样工作台的资产目录：同一份元数据列出两种编辑模式。"""

    items: list[dict[str, Any]] = []
    for item in context_templates.list_templates(user):
        items.append({
            "engine": "context", "engineLabel": "上下文表样", "editorMode": "repeat-region",
            "code": item["code"], "name": item["name"], "description": item.get("description") or "",
            "workspaceId": item["workspaceId"], "publishedVersion": item.get("publishedVersion"), "draftRevision": item.get("draftRevision"),
            "datasetCode": item.get("datasetCode"), "route": f"/context-templates/{item['code']}/edit",
            "useRoute": f"/context-templates?code={item['code']}",
        })
    allowed = {item["id"] for item in workspaces.list_workspaces(user)}
    for item in worksheet.list_templates():
        if user.get("role") != "admin" and item.get("workspaceId") not in allowed:
            continue
        items.append({
            "engine": "grid", "engineLabel": "固定网格表样", "editorMode": "cell-grid",
            "code": item["code"], "name": item["name"], "description": item.get("description") or "",
            "workspaceId": item.get("workspaceId"), "publishedVersion": item.get("publishedVersion"), "draftRevision": None,
            "updatedAt": item.get("draftUpdatedAt"), "route": f"/templates/{item['code']}",
            "useRoute": f"/templates/{item['code']}",
        })
    return {"items": items}


@router.post("/context-templates/validate")
def context_definition_validate(payload: ContextValidateRequest, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    spec = payload.spec
    context_engine.validate_spec_shape(spec)
    dataset = dataset_store.get_dataset(spec["dataset"], user)
    return {"validation": context_engine.validate_context_spec(spec, dataset["fields"]), "fields": dataset["fields"]}


@router.post("/context-templates")
def context_template_create(payload: ContextTemplateRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"template": context_templates.create_template(payload.model_dump(), user)}


@router.get("/context-templates/{code}")
def context_template_detail(code: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return context_templates.get_detail(code, user)


@router.delete("/context-templates/{code}")
def context_template_delete(code: str, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """永久删除上下文表样定义、版本、运行快照；不删除 Dataset。"""

    return context_templates.delete_template(code, user)


@router.put("/context-templates/{code}/draft")
def context_template_save(code: str, payload: ContextDraftRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"template": context_templates.save_draft(code, payload.spec, payload.baseRevision, user)}


@router.post("/context-templates/{code}/publish")
def context_template_publish(code: str, payload: ContextPublishRequest, user: dict[str, Any] = Depends(require_editor)) -> dict[str, Any]:
    return {"template": context_templates.publish_template(code, payload.baseRevision, user)}


@router.post("/context-templates/{code}/preview")
def context_template_preview(code: str, payload: ContextPreviewRequest, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return context_templates.preview(code, user, payload.period, payload.parameters, spec=payload.spec)


@router.post("/context-templates/{code}/runs")
def context_template_run(code: str, payload: ContextRunRequest, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return context_templates.run_template(code, payload.period, payload.parameters, user)


@router.get("/context-templates/{code}/runs")
def context_template_runs(code: str, limit: int = Query(default=20, ge=1, le=100), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"items": context_templates.list_runs(code, user, limit)}


@router.get("/context-runs/{run_id}/result")
def context_run_result(run_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    payload = context_templates.get_run(run_id, user)
    payload.pop("spec", None)
    return payload


@router.post("/context-templates/{code}/export.xlsx")
def context_template_export(code: str, payload: ContextExportRequest, user: dict[str, Any] = Depends(current_user)) -> Response:
    content, filename = context_templates.export_workbook(code, user, payload.period, payload.parameters, payload.runId)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})
