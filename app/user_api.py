from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from .api import require_admin
from .services import auth_service

router = APIRouter(prefix="/api", tags=["admin-users"])


class UserCreateRequest(BaseModel):
    username: str = Field(max_length=50)
    displayName: str = Field(max_length=80)
    role: str = "viewer"
    department: str = Field(default="", max_length=80)
    jobTitle: str = Field(default="", max_length=80)
    password: str = Field(min_length=8, max_length=200)
    isActive: bool = True


class UserUpdateRequest(BaseModel):
    displayName: str | None = None
    role: str | None = None
    department: str | None = None
    jobTitle: str | None = None
    isActive: bool | None = None
    password: str | None = None


@router.get("/admin/users")
def admin_users(search: str = Query(default="", max_length=80), _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"items": auth_service.admin_list_users(search), "roles": [{"value": k, "label": v} for k, v in auth_service.ROLE_LABELS.items()]}


@router.post("/admin/users")
def admin_create_user(payload: UserCreateRequest, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"user": auth_service.admin_create_user(payload.model_dump())}


@router.put("/admin/users/{user_id}")
def admin_update_user(user_id: int, payload: UserUpdateRequest, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"user": auth_service.admin_update_user(user_id, payload.model_dump(exclude_unset=True))}
