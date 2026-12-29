from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api import router
from .config import settings
from .context_api import router as context_router
from .ledger_api import router as ledger_router
from .workspace_api import router as workspace_router
from .services.errors import ServiceError
from .worksheet_api import router as worksheet_router
from .user_api import router as user_router
from .mcp_api import protocol_router as mcp_protocol_router, router as mcp_router


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("hengbao")


def create_app() -> FastAPI:
    application = FastAPI(
        title="自动填报平台",
        version=__version__,
        description="多源数据按需加工为可追溯表格的轻量报表生产平台。",
    )
    application.include_router(router)
    application.include_router(worksheet_router)
    application.include_router(ledger_router)
    application.include_router(workspace_router)
    application.include_router(context_router)
    application.include_router(user_router)
    application.include_router(mcp_protocol_router)
    application.include_router(mcp_router)

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        # Swagger/ReDoc 依赖外部静态资源，仅本地文档页豁免 CSP；业务页面全部走同源脚本。
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
        return response

    @application.exception_handler(ServiceError)
    async def service_error_handler(_: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "REQUEST_INVALID",
                    "message": "请求参数格式不正确，请检查后重试。",
                    "details": {"errors": exc.errors()},
                }
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": str(exc.detail) if exc.detail else "请求未能完成。",
                }
            },
        )

    @application.exception_handler(Exception)
    async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "服务发生内部错误，请稍后重试或联系管理员查看服务端日志。",
                }
            },
        )

    dist = settings.root_dir / "web" / "dist"
    if dist.exists():
        assets = dist / "assets"
        if assets.exists():
            application.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> Response:
            if full_path.startswith("api/") or full_path == "api":
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "API_NOT_FOUND", "message": "接口不存在。"}},
                )
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")
    else:
        @application.get("/", include_in_schema=False)
        async def root_info() -> dict:
            return {
                "name": "自动填报平台 API",
                "docs": "/docs",
                "frontend": "请先在 web 目录执行 npm run build，再重启服务。",
            }

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
