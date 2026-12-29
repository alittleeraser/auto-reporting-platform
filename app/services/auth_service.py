from __future__ import annotations

import re
from typing import Any

from .. import db
from ..config import settings
from ..security import hash_password, verify_password
from .errors import ConflictError, NotFoundError, ServiceError, UnauthorizedError


def get_user_by_username(username: str) -> dict[str, Any] | None:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT * "
            "FROM dbo.app_user WHERE username = ?",
            username,
        )
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([column[0] for column in cur.description], row))


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM dbo.app_user WHERE id = ?",
            user_id,
        )
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([column[0] for column in cur.description], row))


def authenticate(username: str, password: str) -> dict[str, Any]:
    user = get_user_by_username(username.strip())
    if user is None or not user.get("is_active", True) or not verify_password(password, user["password_hash"]):
        raise UnauthorizedError("账号或密码不正确，请重新输入。")
    return user


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["id"],
        "username": user["username"],
        "displayName": user["display_name"],
        "role": user["role"],
        "department": user.get("department") or "",
        "jobTitle": user.get("job_title") or "",
    }


def list_demo_accounts() -> list[dict[str, str]]:
    return [
        {"username": "admin", "label": "管理员", "name": "演示管理员", "role": "admin"},
        {"username": "editor02", "label": "编辑用户", "name": "编辑用户02", "role": "editor"},
        {"username": "viewer", "label": "查看用户", "name": "查看用户01", "role": "viewer"},
    ]


ROLE_LABELS = {"admin": "平台管理员", "editor": "业务编辑", "viewer": "只读查看"}


def _iso(value: Any) -> str | None:
    return value.isoformat() + "Z" if value is not None else None


def admin_list_users(search: str = "") -> list[dict[str, Any]]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.app_user ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END, id")
        rows = [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
        result = []
        needle = search.strip().lower()
        for row in rows:
            cur.execute("SELECT m.workspace_id,w.name,m.role,w.code FROM dbo.project_workspace_member m INNER JOIN dbo.project_workspace w ON w.id=m.workspace_id WHERE m.username=? ORDER BY w.id", row["username"])
            memberships = [{"workspaceId": int(r[0]), "workspaceName": r[1], "role": r[2], "workspaceCode": r[3]} for r in cur.fetchall()]
            item = {"id": int(row["id"]), "username": row["username"], "displayName": row["display_name"], "role": row["role"], "roleLabel": ROLE_LABELS.get(row["role"], row["role"]), "department": row.get("department") or "", "jobTitle": row.get("job_title") or "", "isActive": bool(row.get("is_active", True)), "createdAt": _iso(row["created_at"]), "updatedAt": _iso(row.get("updated_at")), "workspaceMemberships": memberships, "isBuiltinAdmin": row["username"] == "admin"}
            hay = f"{item['username']} {item['displayName']} {item['department']} {item['jobTitle']} {item['roleLabel']}".lower()
            if needle and needle not in hay:
                continue
            result.append(item)
        return result


def _validate_profile(payload: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    username = str((current or {}).get("username") or payload.get("username") or "").strip()
    display = str(payload.get("displayName") if payload.get("displayName") is not None else (current or {}).get("display_name") or "").strip()
    role = str(payload.get("role") if payload.get("role") is not None else (current or {}).get("role") or "viewer").strip()
    department = str(payload.get("department") if payload.get("department") is not None else (current or {}).get("department") or "").strip()
    job_title = str(payload.get("jobTitle") if payload.get("jobTitle") is not None else (current or {}).get("job_title") or "").strip()
    active = bool(payload.get("isActive") if payload.get("isActive") is not None else (current or {}).get("is_active", True))
    if not re.match(r"^[a-z][a-z0-9_]{2,29}$", username):
        raise ServiceError("账号需为3–30位小写字母、数字或下划线，且以字母开头。", code="USER_USERNAME_INVALID", status=422)
    if not display or len(display) > 80:
        raise ServiceError("显示姓名不能为空且不超过80字符。", code="USER_NAME_INVALID", status=422)
    if role not in ROLE_LABELS:
        raise ServiceError("系统角色只能是平台管理员、业务编辑或只读查看。", code="USER_ROLE_INVALID", status=422)
    if len(department) > 80 or len(job_title) > 80:
        raise ServiceError("部门或岗位不超过80字符。", code="USER_PROFILE_TOO_LONG", status=422)
    if username == "admin" and (role != "admin" or not active):
        raise ServiceError("内置平台管理员 admin 不能降级或停用。", code="USER_ADMIN_PROTECTED", status=409)
    return {"username": username, "display_name": display, "role": role, "department": department, "job_title": job_title, "is_active": active}


def admin_create_user(payload: dict[str, Any]) -> dict[str, Any]:
    data = _validate_profile(payload)
    password = str(payload.get("password") or "")
    if len(password) < 8:
        raise ServiceError("初始密码至少8位。", code="USER_PASSWORD_TOO_SHORT", status=422)
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM dbo.app_user WHERE username=?", data["username"])
        if cur.fetchone():
            raise ConflictError("该账号已存在。", "USER_EXISTS")
        cur.execute("INSERT INTO dbo.app_user (username,password_hash,display_name,role,department,job_title,is_active,updated_at,created_at) VALUES (?,?,?,?,?,?,?,SYSUTCDATETIME(),SYSUTCDATETIME())", data["username"], hash_password(password), data["display_name"], data["role"], data["department"], data["job_title"], data["is_active"])
    return next(u for u in admin_list_users() if u["username"] == data["username"])


def admin_update_user(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM dbo.app_user WHERE id=?", int(user_id))
        row = cur.fetchone()
        if row is None:
            raise NotFoundError("用户不存在。", "USER_NOT_FOUND")
        current = dict(zip([c[0] for c in cur.description], row))
        data = _validate_profile(payload, current)
        if current["role"] == "admin" and current.get("is_active", True) and (data["role"] != "admin" or not data["is_active"]):
            cur.execute("SELECT COUNT(*) FROM dbo.app_user WHERE role='admin' AND is_active=1 AND id<>?", int(user_id))
            if int(cur.fetchone()[0]) == 0:
                raise ServiceError("至少保留一个启用的平台管理员，不能停用或降级最后一个管理员。", code="USER_LAST_ADMIN", status=409)
        password = payload.get("password")
        invalidate_sessions = False
        if password is not None and str(password) != "":
            if len(str(password)) < 8:
                raise ServiceError("新密码至少8位。", code="USER_PASSWORD_TOO_SHORT", status=422)
            cur.execute("UPDATE dbo.app_user SET password_hash=? WHERE id=?", hash_password(str(password)), int(user_id))
            invalidate_sessions = True
        if data["role"] != current["role"] or bool(data["is_active"]) != bool(current.get("is_active", True)):
            invalidate_sessions = True
        bump = ",session_version=session_version+1" if invalidate_sessions else ""
        cur.execute(f"UPDATE dbo.app_user SET display_name=?,role=?,department=?,job_title=?,is_active=?,updated_at=SYSUTCDATETIME(){bump} WHERE id=?", data["display_name"], data["role"], data["department"], data["job_title"], data["is_active"], int(user_id))
    return next(u for u in admin_list_users() if u["id"] == int(user_id))


def ensure_demo_staff() -> list[str]:
    """幂等添加少量虚构演示人员，覆盖三种系统角色；资料明示为演示。"""
    if not settings.demo_mode:
        raise ServiceError("非演示模式禁止创建演示账号。", code="DEMO_MODE_DISABLED", status=403)
    demo = [
        ("ops_admin", "陈思远（演示）", "admin", "运营管理部", "平台运营管理员"),
        ("finance_editor", "林晓雯（演示）", "editor", "财务资金部", "财务 editor"),
        ("audit_viewer", "周明远（演示）", "viewer", "审计监察部", "审计观察员"),
    ]
    added = []
    with db.meta_connection() as conn:
        cur = conn.cursor()
        for username, display, role, dept, title in demo:
            cur.execute("SELECT 1 FROM dbo.app_user WHERE username=?", username)
            if cur.fetchone():
                continue
            cur.execute("INSERT INTO dbo.app_user (username,password_hash,display_name,role,department,job_title,is_active,updated_at,created_at) VALUES (?,?,?,?,?,?,1,SYSUTCDATETIME(),SYSUTCDATETIME())", username, hash_password("Demo@2026"), display, role, dept, title)
            added.append(username)
    return added
