"""Seed a self-contained synthetic demonstration database.

All names, projects, invoices and amounts created here are fictional and generated for
product demonstration. No production ledger, invoice, funding workbook or customer
document is read by this module.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from . import db
from .config import settings
from .definitions import DATASET_SPEC, REPORT_SPEC
from .demo_data import PROJECTS, TARGETS_WAN, baseline_bytes, invalid_bytes, revised_bytes, template_bytes, to_yuan
from .security import hash_password
from .services import imports, manual, public_variables, worksheet as worksheet_service, workspaces as workspace_service

DEMO_PASSWORD = "Demo@2026" if settings.demo_mode else ""
ADMIN_NAME = "演示管理员"
EDITOR_USERNAME = "editor02"
EDITOR_NAME = "演示编辑"
VIEWER_USERNAME = "viewer"
VIEWER_NAME = "演示查看"


def _read_sql(filename: str) -> str:
    return (Path(__file__).parent / "sql" / filename).read_text(encoding="utf-8")


def _checksum(spec: dict) -> str:
    raw = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def init_databases(*, reset: bool = False) -> None:
    if reset:
        db.drop_database(settings.meta_db)
        db.drop_database(settings.demo_db)
    db.ensure_database(settings.meta_db)
    db.ensure_database(settings.demo_db)
    meta = db.connect(settings.meta_db)
    try:
        db.execute_batches(meta, _read_sql("schema_meta.sql"))
        from .migrations import apply_migrations, backfill_legacy_template_inputs
        apply_migrations(meta)
        backfill_legacy_template_inputs(meta)
    finally:
        meta.close()
    demo = db.connect(settings.demo_db)
    try:
        db.execute_batches(demo, _read_sql("schema_demo.sql"))
    finally:
        demo.close()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)


def _seed_users() -> bool:
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dbo.app_user")
        if cur.fetchone()[0]:
            return False
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if not settings.demo_mode:
            username = os.getenv("RPT_BOOTSTRAP_ADMIN_USERNAME", "admin").strip().lower()
            password = os.getenv("RPT_BOOTSTRAP_ADMIN_PASSWORD", "")
            if not re.match(r"^[a-z][a-z0-9_]{2,29}$", username):
                raise RuntimeError("RPT_BOOTSTRAP_ADMIN_USERNAME 不合法。")
            if len(password) < 12:
                raise RuntimeError("非演示模式不创建固定口令账号；请设置至少 12 位的 RPT_BOOTSTRAP_ADMIN_PASSWORD 后重新初始化。")
            cur.execute("INSERT INTO dbo.app_user (username, password_hash, display_name, role, created_at) VALUES (?, ?, ?, 'admin', ?)", username, hash_password(password), os.getenv("RPT_BOOTSTRAP_ADMIN_DISPLAY_NAME", "系统管理员")[:80], now)
            return True
        for username, display, role in (("admin", ADMIN_NAME, "admin"), (EDITOR_USERNAME, EDITOR_NAME, "editor"), (VIEWER_USERNAME, VIEWER_NAME, "viewer")):
            cur.execute("INSERT INTO dbo.app_user (username, password_hash, display_name, role, created_at) VALUES (?, ?, ?, ?, ?)", username, hash_password(DEMO_PASSWORD), display, role, now)
    return True


def _seed_projects() -> bool:
    conn = db.connect(settings.demo_db)
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dbo.project_master")
        if cur.fetchone()[0]:
            return False
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for item in PROJECTS:
            cur.execute("INSERT INTO dbo.project_master (project_code, project_name, sector_code, sector_name, manager_name, contract_amount_yuan, is_active, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)", item["project_code"], item["project_name"], item["sector_code"], item["sector_name"], item["manager_name"], to_yuan(item["contract_wan"]), now)
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _seed_source() -> bool:
    from .services import sources
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dbo.data_source WHERE code = 'demo_sql'")
        if cur.fetchone()[0]:
            return False
    created = sources.create_source({"code": "demo_sql", "name": "合成演示业务库", "server": settings.sql_server, "databaseName": settings.demo_db, "authMode": "trusted", "description": "全合成项目主数据与合同台账；不映射真实系统。"}, created_by="系统初始化")
    sources.test_source(created["id"])
    return True


def _seed_definitions() -> bool:
    with db.meta_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dbo.report_definition")
        if cur.fetchone()[0]:
            return False
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        cur.execute("INSERT INTO dbo.dataset_definition (code, version, name, description, spec_json, checksum, status, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, 'published', ?, ?)", DATASET_SPEC["code"], DATASET_SPEC["version"], DATASET_SPEC["name"], DATASET_SPEC["description"], json.dumps(DATASET_SPEC, ensure_ascii=False), _checksum(DATASET_SPEC), "系统初始化", now)
        cur.execute("INSERT INTO dbo.report_definition (code, version, name, description, owner_name, dataset_code, dataset_version, spec_json, checksum, status, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'published', ?, ?)", REPORT_SPEC["code"], REPORT_SPEC["version"], REPORT_SPEC["name"], REPORT_SPEC["description"], REPORT_SPEC["owner"], REPORT_SPEC["dataset_code"], REPORT_SPEC["dataset_version"], json.dumps(REPORT_SPEC, ensure_ascii=False), _checksum(REPORT_SPEC), "系统初始化", now)
    return True


def _target_rows(period: str, overrides: dict[str, str] | None = None) -> list[dict[str, str]]:
    values = dict(TARGETS_WAN[period]); values.update(overrides or {})
    return [{"projectCode": code, "targetAmountWan": amount} for code, amount in values.items()]


def _seed_manual() -> bool:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT COUNT(*) FROM dbo.manual_revision")
        if cur.fetchone()[0]:
            return False
    current = manual.save_targets("2026-10", rows=_target_rows("2026-10"), note="合成演示：初版月度计划", base_revision_id=None, created_by=ADMIN_NAME)
    initial = manual.save_targets("2026-11", rows=_target_rows("2026-11", {"PRJ-2026-001": "3100.00", "PRJ-2026-012": "1500.00"}), note="合成演示：初版月度计划", base_revision_id=None, created_by=ADMIN_NAME)
    manual.save_targets("2026-11", rows=_target_rows("2026-11"), note="合成演示：经营例会目标调整", base_revision_id=initial["revision"]["id"], created_by=ADMIN_NAME)
    return bool(current)


def _seed_batches() -> bool:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT COUNT(*) FROM dbo.import_batch")
        if cur.fetchone()[0]:
            return False
    imports.upload_actuals(baseline_bytes("2026-10"), "合成演示_月度实际完成_2026-10.xlsx", ADMIN_NAME)
    imports.upload_actuals(baseline_bytes("2026-11"), "合成演示_月度实际完成_2026-11.xlsx", ADMIN_NAME)
    return True


def _seed_public_variables() -> bool:
    # Only the two generic project monthly output variables are seeded in the public demo.
    # Ledger-backed examples are left for a user to create against their own registered source.
    from .worksheet_samples import PUBLIC_VARIABLE_SEEDS
    existing = {item["code"] for item in public_variables.list_public_variables()}
    created = False
    allowed = {"pub_monthly_output_rate", "pub_monthly_output_gap"}
    for item in PUBLIC_VARIABLE_SEEDS:
        if item["code"] not in allowed or item["code"] in existing:
            continue
        public_variables.create_public_variable(dict(item), "系统初始化")
        created = True
    return created


def _seed_workspaces() -> bool:
    created = False; now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.meta_connection() as conn:
        cur = conn.cursor(); cur.execute("SELECT username, display_name FROM dbo.app_user ORDER BY id"); users = [(row[0], row[1]) for row in cur.fetchall()]
        admin_username = next((u for u, _ in users if u == "admin"), users[0][0] if users else "admin")
        for code, name, description, is_default in (
            ("default", "默认", "合成演示的公共表样与全局配置。", 1),
            ("monthly_ops", "月度经营分析", "合成演示工作区：项目月度经营分析与导入批次。", 0),
        ):
            cur.execute("SELECT id FROM dbo.project_workspace WHERE code = ?", code); row = cur.fetchone()
            if row is None:
                cur.execute("INSERT INTO dbo.project_workspace (code, name, description, owner_name, is_default, funding_enabled, created_by, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)", code, name, description, ADMIN_NAME, is_default, ADMIN_NAME, now)
                cur.execute("SELECT id FROM dbo.project_workspace WHERE code = ?", code); workspace_id = int(cur.fetchone()[0]); created = True
            else:
                workspace_id = int(row[0])
            cur.execute("SELECT 1 FROM dbo.project_workspace_member WHERE workspace_id=? AND username=?", workspace_id, admin_username)
            if not cur.fetchone():
                cur.execute("INSERT INTO dbo.project_workspace_member (workspace_id, username, role, created_at) VALUES (?, ?, 'owner', ?)", workspace_id, admin_username, now)
            for username, _display in users:
                if username == admin_username:
                    continue
                member_role = "editor" if username == EDITOR_USERNAME else "viewer"
                cur.execute("SELECT 1 FROM dbo.project_workspace_member WHERE workspace_id=? AND username=?", workspace_id, username)
                if not cur.fetchone():
                    cur.execute("INSERT INTO dbo.project_workspace_member (workspace_id, username, role, created_at) VALUES (?, ?, ?, ?)", workspace_id, username, member_role, now)
    return created


def _seed_worksheet() -> bool:
    from .worksheet_samples import build_sample_spec
    try:
        worksheet_service.get_template_detail("project_monthly_summary")
        return False
    except Exception as exc:
        if getattr(exc, "code", None) != "TEMPLATE_NOT_FOUND":
            raise
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT id FROM dbo.project_workspace WHERE code = 'default'"); default_ws = int(cur.fetchone()[0])
    created = worksheet_service.create_template(code="project_monthly_summary", name="项目月度产值汇总表", description="固定网格表样演示：绑定数据层指标、表内变量与公共变量，并使用合成演示数据。", owner_name="经营管理部", spec=build_sample_spec(), created_by="系统初始化", workspace_id=default_ws)
    worksheet_service.publish_template("project_monthly_summary", created["draftRevision"], "系统初始化")
    return True


def _seed_owner_invoices() -> bool:
    """Insert the bundled synthetic invoice facts (fictitious seller, dates and amounts)."""
    from .services.owner_collections import COLUMNS
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT COUNT(*) FROM dbo.owner_collection_invoice")
        if int(cur.fetchone()[0]):
            return False
    payload = json.loads((Path(__file__).parent / "demo_assets" / "owner_collection_invoice_seed.json").read_text(encoding="utf-8"))
    rows = []
    for raw in payload["rows"]:
        item = []
        for column in COLUMNS:
            value = raw.get(column)
            if column in {"confirm_date", "receipt_date", "contract_addendum_date"} and value:
                value = date.fromisoformat(str(value)[:10])
            if column in {"signing_rate", "historical_rate"} and value is not None:
                value = Decimal(str(value))
            item.append(value)
        rows.append(tuple(item))
    placeholders = ",".join("?" for _ in COLUMNS)
    with db.meta_connection() as conn:
        conn.cursor().executemany(f"INSERT INTO dbo.owner_collection_invoice ({','.join(COLUMNS)}) VALUES ({placeholders})", rows)
    return True


def _seed_invoice_dataset() -> bool:
    """Build one versioned Dataset from the injected synthetic invoice facts."""
    from .services import dataset_store
    from .invoice_context_templates import INVOICE_DATASET_CODE, INVOICE_DATASET_DESCRIPTION, INVOICE_DATASET_NAME, invoice_dataset_fields
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT id FROM dbo.project_workspace WHERE code = 'default'"); workspace_id = int(cur.fetchone()[0])
    fields = invoice_dataset_fields(); known = {field["code"] for field in fields}
    existing = {item["code"] for item in dataset_store.list_datasets({"username": "seed", "role": "admin"})}
    if INVOICE_DATASET_CODE in existing:
        return False
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor(); cur.execute("SELECT * FROM dbo.vw_owner_collection_invoice_calc ORDER BY seq"); view_columns = [column[0] for column in cur.description]; source_rows = [dict(zip(view_columns, values)) for values in cur.fetchall()]
    rows = []
    for source in source_rows:
        when = source.get("confirm_date")
        if isinstance(when, datetime):
            when = when.date()
        if when is not None:
            source["confirm_year"] = when.year; source["confirm_month"] = when.month; source["month_start"] = date(when.year, when.month, 1)
            source["prev_month_start"] = date(when.year - 1, 12, 1) if when.month == 1 else date(when.year, when.month - 1, 1); source["apply_date"] = when - timedelta(days=7)
        rows.append({key: value for key, value in source.items() if key in known})
    return dataset_store.seed_dataset_from_rows(code=INVOICE_DATASET_CODE, name=INVOICE_DATASET_NAME, description=INVOICE_DATASET_DESCRIPTION + "（合成演示数据）", workspace_id=workspace_id, primary_key="invoice_no", fields=fields, rows=rows)


def write_demo_files() -> list[Path]:
    directory = settings.root_dir / "demo_files"; directory.mkdir(parents=True, exist_ok=True)
    files = {"模板_月度实际完成.xlsx": template_bytes(), "月度实际完成_2026-10.xlsx": baseline_bytes("2026-10"), "月度实际完成_2026-11.xlsx": baseline_bytes("2026-11"), "月度实际完成_2026-11_修订.xlsx": revised_bytes(), "月度实际完成_2026-11_错误示例.xlsx": invalid_bytes()}
    written = []
    for name, data in files.items():
        path = directory / ("合成演示_" + name if not name.startswith("模板") else name); path.write_bytes(data); written.append(path)
    return written


def seed(*, reset: bool = False) -> dict[str, bool]:
    init_databases(reset=reset)
    if not settings.demo_mode:
        return {"users": _seed_users(), "demo_data_skipped": True}
    result = {"users": _seed_users(), "projects": _seed_projects(), "source": _seed_source(), "definitions": _seed_definitions(), "workspaces": _seed_workspaces(), "manual": _seed_manual(), "batches": _seed_batches(), "public_variables": _seed_public_variables(), "worksheet": _seed_worksheet(), "owner_invoices": _seed_owner_invoices(), "invoice_dataset": _seed_invoice_dataset()}
    write_demo_files()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化自动填报平台的合成演示数据库（全部为虚构数据）")
    parser.add_argument("--reset", action="store_true", help="删除并重建演示数据库（请先停止应用服务）")
    args = parser.parse_args(); result = seed(reset=args.reset)
    print("自动填报平台 · 合成演示环境初始化完成")
    print("  元数据库：", settings.meta_db); print("  演示业务库：", settings.demo_db)
    print("  本步写入：", "、".join(name for name, created in result.items() if created) or "无（已存在）")
    if settings.demo_mode:
        print("  演示账号（仅本地虚构演示）：admin / Demo@2026；editor02 / Demo@2026；viewer / Demo@2026")
    else:
        print("  非演示模式：仅创建环境变量指定的首个管理员，不写入演示数据。")
    print("  合成演示文件：", settings.root_dir / "demo_files")


if __name__ == "__main__":
    main()
