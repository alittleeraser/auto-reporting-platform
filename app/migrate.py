"""命令行数据库迁移：`python -m app.migrate`。"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    from . import db
    from .config import settings
    from .migrations import apply_migrations, backfill_legacy_template_inputs

    try:
        with db.meta_connection(autocommit=False) as conn:
            baseline = (Path(__file__).resolve().parent / "sql" / "schema_meta.sql").read_text(encoding="utf-8")
            db.execute_batches(conn, baseline)
            newly_applied = apply_migrations(conn)
        with db.meta_connection(autocommit=False) as conn:
            backfilled = backfill_legacy_template_inputs(conn)
    except Exception as exc:  # pragma: no cover - 依赖真实数据库的运维入口
        print(f"数据库迁移失败：{exc}", file=sys.stderr)
        return 1
    print(
        f"元数据库 {settings.meta_db} 已是最新结构；本次应用迁移："
        f"{'、'.join(f'{v:03d}' for v in newly_applied) if newly_applied else '无'}；"
        f"归档历史手填值 {backfilled} 条。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
