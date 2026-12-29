from __future__ import annotations

from typing import Any


class ServiceError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "BAD_REQUEST",
        status: int = 400,
        details: Any = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.details = details


class ConflictError(ServiceError):
    def __init__(self, message: str, code: str = "CONFLICT"):
        super().__init__(message, code=code, status=409)


class NotFoundError(ServiceError):
    def __init__(self, message: str, code: str = "NOT_FOUND"):
        super().__init__(message, code=code, status=404)


class ForbiddenError(ServiceError):
    def __init__(self, message: str = "当前账号没有执行此操作的权限。"):
        super().__init__(message, code="FORBIDDEN", status=403)


class UnauthorizedError(ServiceError):
    def __init__(self, message: str = "登录已失效，请重新登录。"):
        super().__init__(message, code="UNAUTHORIZED", status=401)

