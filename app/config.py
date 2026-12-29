from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """加载项目根目录 .env；已存在的进程环境变量优先，不覆盖部署环境配置。"""

    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT_DIR / ".env")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    root_dir: Path
    data_dir: Path
    upload_dir: Path
    meta_db: str
    demo_db: str
    sql_server: str
    sql_driver: str
    cookie_name: str = "hengbao_session"
    cookie_secure: bool = False
    demo_mode: bool = False
    session_hours: int = 8
    max_upload_bytes: int = 5 * 1024 * 1024
    max_query_rows: int = 50_000
    sql_timeout_seconds: int = 8
    run_snapshot_limit: int = 30

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("RPT_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
        return cls(
            root_dir=ROOT_DIR,
            data_dir=data_dir,
            upload_dir=data_dir / "uploads",
            meta_db=os.getenv("RPT_META_DB", "ReportPlatform"),
            demo_db=os.getenv("RPT_DEMO_DB", "ReportPlatformDemo"),
            sql_server=os.getenv("RPT_SQL_SERVER", r".\SQLEXPRESS"),
            sql_driver=os.getenv("RPT_SQL_DRIVER", "ODBC Driver 17 for SQL Server"),
            cookie_secure=os.getenv("RPT_COOKIE_SECURE", "false").lower() == "true",
            demo_mode=os.getenv("RPT_DEMO_MODE", "false").lower() in {"1", "true", "yes", "on"},
            max_upload_bytes=_int_env("RPT_MAX_UPLOAD_BYTES", 5 * 1024 * 1024),
            max_query_rows=_int_env("RPT_MAX_QUERY_ROWS", 50_000),
            sql_timeout_seconds=_int_env("RPT_SQL_TIMEOUT", 8),
        )


settings = Settings.from_env()
