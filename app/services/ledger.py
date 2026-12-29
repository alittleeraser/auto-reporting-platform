"""凭证账簿语义模型：把 Entries 年度凭证表汇聚成可按科目引用的余额指标。

本次样板采用：
 * 仅保留 示范账套账套：显式登记 NEW2021…NEW2026 六个年度凭证表；
* 只读 SQL，按 账套 / 月份 / 科目 / 币别 聚合；带辅助核算筛选时下推过滤；
* 单次表样运行共享一个 LedgerRuntime 缓存，不持久化中间余额；
* BAL(...) 只读取数字结果，口径在服务端解析。
"""

from __future__ import annotations

import gzip
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from .. import db
from ..config import settings
from ..security import decrypt_secret
from .errors import NotFoundError, ServiceError
from .manual import PERIOD_RE


TABLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SINGLE_BOOK = "M"
ACCOUNT_CODE_RE = re.compile(r"^[0-9A-Za-z_.\-]{2,40}$")
AUX_BLANK = "（未填）"

AUX_DIMS: tuple[dict[str, str], ...] = (
    {"key": "rd", "label": "研发项目", "codeColumn": "研发项目代码", "nameColumn": "研发项目名称"},
    {"key": "bank", "label": "银行账户", "codeColumn": "银行账户代码", "nameColumn": "银行账户名称"},
    {"key": "supplier", "label": "客商", "codeColumn": "客商代码", "nameColumn": "客商名称"},
    {"key": "staff", "label": "职员", "codeColumn": "职员代码", "nameColumn": "职员名称"},
    {"key": "dept", "label": "部门", "codeColumn": "部门代码", "nameColumn": "部门名称"},
)
AUX_BY_KEY = {item["key"]: item for item in AUX_DIMS}
AUX_KEY_BY_ALIAS = {item["key"]: item["key"] for item in AUX_DIMS}
AUX_KEY_BY_ALIAS.update({item["label"]: item["key"] for item in AUX_DIMS})
AUX_KEY_BY_ALIAS["银行"] = "bank"
AUX_KEY_BY_ALIAS["研发"] = "rd"

METRICS: tuple[dict[str, str], ...] = (
    {"code": "END_NET", "label": "期末净额（借方为正、贷方为负）", "kind": "balance"},
    {"code": "END_DEBIT", "label": "期末借方余额", "kind": "balance_side"},
    {"code": "END_CREDIT", "label": "期末贷方余额", "kind": "balance_side"},
    {"code": "BEGIN_NET", "label": "期初净额（借方为正、贷方为负）", "kind": "balance"},
    {"code": "BEGIN_DEBIT", "label": "期初借方余额", "kind": "balance_side"},
    {"code": "BEGIN_CREDIT", "label": "期初贷方余额", "kind": "balance_side"},
    {"code": "YTD_DEBIT", "label": "本年累计借方发生", "kind": "movement"},
    {"code": "YTD_CREDIT", "label": "本年累计贷方发生", "kind": "movement"},
    {"code": "PRIOR_DEBIT", "label": "往年累计借方发生（截止年之前）", "kind": "movement"},
    {"code": "PRIOR_CREDIT", "label": "往年累计贷方发生（截止年之前）", "kind": "movement"},
    {"code": "PERIOD_DEBIT", "label": "本期区间借方发生", "kind": "movement"},
    {"code": "PERIOD_CREDIT", "label": "本期区间贷方发生", "kind": "movement"},
    {"code": "RANGE_DEBIT", "label": "区间累计借方发生", "kind": "movement"},
    {"code": "RANGE_CREDIT", "label": "区间累计贷方发生", "kind": "movement"},
)
METRIC_BY_CODE = {item["code"]: item for item in METRICS}
PERIOD_METRICS = {"PERIOD_DEBIT", "PERIOD_CREDIT", "RANGE_DEBIT", "RANGE_CREDIT"}
BALANCE_END_METRICS = {"END_NET", "END_DEBIT", "END_CREDIT"}
YTD_METRICS = {"YTD_DEBIT", "YTD_CREDIT"}
PRIOR_METRICS = {"PRIOR_DEBIT", "PRIOR_CREDIT"}
BEGIN_METRICS = {"BEGIN_NET", "BEGIN_DEBIT", "BEGIN_CREDIT"}
AUX_ORDER = ("dept", "supplier", "staff", "bank", "rd")
AUX_INDEX = {key: index for index, key in enumerate(AUX_ORDER)}
CURRENCY_ALIASES = {
    "卢布": "俄罗斯卢布", "俄罗斯卢布": "俄罗斯卢布", "RUB": "俄罗斯卢布",
    "人民币": "人民币元", "人民币元": "人民币元", "CNY": "人民币元",
    "美元": "美元", "USD": "美元", "欧元": "欧元", "EUR": "欧元",
}


def normalize_currency(value: str | None) -> str:
    text = (value or "").strip()
    if text in ("", "本位币", "全部"):
        return ""
    return CURRENCY_ALIASES.get(text.upper() if text.isascii() else text, CURRENCY_ALIASES.get(text, text))
_SNAPSHOT_CACHE: dict[tuple[str, float], dict[str, Any]] = {}


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def _rowdict(cur: Any, row: Any) -> dict[str, Any]:
    return dict(zip([column[0] for column in cur.description], row))


def _ledger_bad(message: str, code: str = "LEDGER_INVALID", status: int = 422) -> ServiceError:
    return ServiceError(message, code=code, status=status)


def period_to_ym(period: str) -> int:
    if not isinstance(period, str) or not PERIOD_RE.match(period):
        raise _ledger_bad("科目余额期间格式应为 YYYY-MM。", "LEDGER_PERIOD_INVALID")
    return int(period.replace("-", ""))


def _previous_month(ym: int) -> int:
    year, month = divmod(ym, 100)
    return (year - 1) * 100 + 12 if month == 1 else year * 100 + (month - 1)


def get_catalog() -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT b.code, b.name, b.source_code, b.description, t.table_name, t.source_year, t.ordinal "
            "FROM dbo.ledger_book b LEFT JOIN dbo.ledger_table t ON t.book_code = b.code AND t.is_active = 1 "
            "WHERE b.is_active = 1 AND b.code = ? ORDER BY b.code, t.ordinal",
            SINGLE_BOOK,
        )
        books: dict[str, dict[str, Any]] = {}
        for row in cur.fetchall():
            code, name, source_code, description, table_name, source_year, _ordinal = row
            item = books.setdefault(
                code,
                {
                    "code": code,
                    "name": name,
                    "sourceCode": source_code,
                    "description": description or "",
                    "tables": [],
                    "years": [],
                },
            )
            if table_name:
                item["tables"].append(table_name)
                item["years"].append(int(source_year))
    for item in books.values():
        snapshot = _load_snapshot(item["code"], item["tables"])
        item["snapshot"] = snapshot["meta"] if snapshot else None
        item["dataMode"] = "ledger_snapshot" if snapshot else "sql_live"
    return {
        "books": list(books.values()),
        "metrics": [dict(item) for item in METRICS],
        "auxDims": [dict(item) for item in AUX_DIMS],
        "syntax": 'BAL("账套", "科目代码", "指标", start="YYYY-MM", end="YYYY-MM", exact=True, currency="…", aux={"客商":"代码"})',
    }


def _snapshot_directory() -> Path:
    return Path(os.getenv("RPT_LEDGER_SNAPSHOT_DIR", str(settings.root_dir / "data" / "ledger_snapshot")))


def _load_snapshot(book_code: str, expected_tables: list[str]) -> dict[str, Any] | None:
    path = _snapshot_directory() / f"{book_code}.json.gz"
    if not path.exists():
        return None
    try:
        mtime = path.stat().st_mtime
        cache_key = (str(path), mtime)
        if cache_key in _SNAPSHOT_CACHE:
            snapshot = _SNAPSHOT_CACHE[cache_key]
        else:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                payload = json.load(handle)
            tables = [row[0] for row in payload.get("source_tables", [])]
            if tables != expected_tables:
                return None
            monthly = [
                (int(ym), str(acct), str(cur), Decimal(d), Decimal(c))
                for ym, acct, cur, d, c in payload.get("monthly", [])
            ]
            rows = [
                (int(ym), str(acct), str(cur), Decimal(d), Decimal(c), tuple(aux))
                for ym, acct, cur, d, c, *aux in payload.get("rows", [])
            ]
            snapshot = {
                "meta": {
                    "capturedAt": payload.get("captured_at"),
                    "sourceDigest": payload.get("source_digest"),
                    "sourceRows": payload.get("source_rows"),
                    "sourceTables": tables,
                    "builtAt": payload.get("built_at"),
                    "modeLabel": "本地凭证快照",
                },
                "monthly": monthly,
                "rows": rows,
            }
            _SNAPSHOT_CACHE[cache_key] = snapshot
        return snapshot
    except Exception:
        return None


def get_books() -> list[dict[str, Any]]:
    return get_catalog()["books"]


def _source_connection_info() -> dict[str, Any]:
    with db.meta_connection(autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT code, name, server, database_name, driver, auth_mode, username, password_cipher "
            "FROM dbo.data_source WHERE code = 'entries_sql'"
        )
        row = cur.fetchone()
        if row is None:
            raise _ledger_bad("尚未登记凭证账簿数据源 entries_sql。", "LEDGER_SOURCE_NOT_REGISTERED", 503)
        return _rowdict(cur, row)


class LedgerRuntime:
    """一次表样预览/生成共享的只读余额上下文；不向外持久化任何月度合计。"""

    def __init__(self, period: str):
        self.period = period
        self.period_ym = period_to_ym(period)
        self._books: dict[str, dict[str, Any]] | None = None
        self._source: dict[str, Any] | None = None
        self._account_dict: dict[str, str] | None = None
        self._monthly_cache: dict[tuple[str, tuple[tuple[str, str], ...]], list[tuple[int, str, str, Decimal, Decimal]]] = {}
        self._result_cache: dict[tuple[Any, ...], Decimal] = {}
        self._actual_tables: set[str] | None = None
        self._columns_cache: dict[str, set[str]] = {}

    # ---------- 元数据 ----------
    def _meta_books(self) -> dict[str, dict[str, Any]]:
        if self._books is None:
            values = get_books()
            self._books = {item["code"].upper(): item for item in values}
        return self._books

    def _connection(self) -> Any:
        if self._source is None:
            self._source = _source_connection_info()
        source = self._source
        password = decrypt_secret(source.get("password_cipher")) if source["auth_mode"] == "sql" else ""
        return db.connect(
            source["database_name"],
            server=source["server"],
            driver=source["driver"],
            auth_mode=source["auth_mode"],
            username=source.get("username") or "",
            password=password,
            timeout=15,
            autocommit=True,
        )

    def _actual_table_set(self, cur: Any) -> set[str]:
        if self._actual_tables is None:
            cur.execute("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE = 'BASE TABLE'")
            self._actual_tables = {str(row[0]) for row in cur.fetchall()}
        return self._actual_tables

    def _columns(self, cur: Any, table: str) -> set[str]:
        if table not in self._columns_cache:
            cur.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = ?",
                table,
            )
            self._columns_cache[table] = {str(row[0]) for row in cur.fetchall()}
        return self._columns_cache[table]

    def _load_accounts(self) -> dict[str, str]:
        if self._account_dict is not None:
            return self._account_dict
        connection = self._connection()
        cur = connection.cursor()
        try:
            cur.execute("SELECT subject_code, last_name, subject_name FROM [新科目名称] WITH (NOLOCK)")
            records: dict[str, str] = {}
            for code, last_name, subject_name in cur.fetchall():
                clean = str(code or "").strip()
                if not clean:
                    continue
                records[clean] = str(subject_name or "").strip() or str(last_name or "").strip() or clean
        except Exception as exc:
            raise _ledger_bad(f"读取科目字典失败：{str(exc).splitlines()[0][:200]}", "LEDGER_SOURCE_FAILED", 502) from exc
        finally:
            cur.close()
            connection.close()
        if not records:
            raise _ledger_bad("凭证库中的科目字典为空。", "LEDGER_ACCOUNT_DICT_EMPTY", 502)
        self._account_dict = records
        return records

    # ---------- 月度聚合 ----------
    def _book_tables(self, book_code: str) -> tuple[dict[str, Any], list[str]]:
        if str(book_code or "").strip().upper() != SINGLE_BOOK:
            raise _ledger_bad(f"只支持 示范账套账套，未登记的账套：{book_code}。", "LEDGER_BOOK_NOT_FOUND")
        book = self._meta_books().get(SINGLE_BOOK)
        if book is None:
            raise _ledger_bad(f"未登记的账套：{book_code}。可选：{'、'.join(self._meta_books())}。", "LEDGER_BOOK_NOT_FOUND")
        if not book["tables"]:
            raise _ledger_bad(f"账套 {book_code} 尚未登记任何年度凭证表。", "LEDGER_NO_TABLES", 503)
        return book, book["tables"]

    def _monthly(self, book_code: str, aux_filters: dict[str, str]) -> list[tuple[int, str, str, Decimal, Decimal]]:
        book, tables = self._book_tables(book_code)
        key = (book["code"], tuple(sorted(aux_filters.items())))
        if key in self._monthly_cache:
            return self._monthly_cache[key]
        snapshot = _load_snapshot(book["code"], tables)
        if snapshot is not None:
            if not aux_filters:
                rows = list(snapshot["monthly"])
            else:
                buckets: dict[tuple[int, str, str], list[Decimal]] = {}
                for ym, acct, cur, d, c, aux in snapshot["rows"]:
                    if any(aux[AUX_INDEX[dim]] != wanted for dim, wanted in aux_filters.items()):
                        continue
                    bucket = buckets.setdefault((ym, acct, cur), [Decimal("0"), Decimal("0")])
                    bucket[0] += d
                    bucket[1] += c
                rows = [
                    (ym, acct, cur, values[0], values[1])
                    for (ym, acct, cur), values in sorted(buckets.items())
                ]
            self._monthly_cache[key] = rows
            return rows
        connection = self._connection()
        cur = connection.cursor()
        try:
            actual = self._actual_table_set(cur)
            params: list[Any] = []
            parts: list[str] = []
            for table in tables:
                if not TABLE_NAME_RE.match(table) or table not in actual:
                    raise _ledger_bad(f"账簿登记的年度表不存在或名称不合法：{table}", "LEDGER_TABLE_MISSING", 503)
                columns = self._columns(cur, table)
                required = {"年度", "会计期", "科目代码", "借方金额", "贷方金额"}
                missing = required - columns
                if missing:
                    raise _ledger_bad(
                        f"凭证表 {table} 缺少必要列：{'、'.join(sorted(missing))}。请检查源表结构。",
                        "LEDGER_SCHEMA_CHANGED",
                        503,
                    )
                currency_expr = (
                    "COALESCE(LTRIM(RTRIM(TRY_CAST([币别名称] AS nvarchar(200)))), N'')"
                    if "币别名称" in columns
                    else "N''"
                )
                conditions = ["[年度] IS NOT NULL", "[会计期] IS NOT NULL"]
                for dim_key, wanted in sorted(aux_filters.items()):
                    dim = AUX_BY_KEY[dim_key]
                    code_expr = None
                    name_expr = None
                    if dim["codeColumn"] in columns:
                        code_expr = f"NULLIF(LTRIM(RTRIM(TRY_CAST([{dim['codeColumn']}] AS nvarchar(120)))), N'')"
                    if dim["nameColumn"] in columns:
                        name_expr = f"NULLIF(LTRIM(RTRIM(TRY_CAST([{dim['nameColumn']}] AS nvarchar(400)))), N'')"
                    available = [expr for expr in (code_expr, name_expr) if expr]
                    canonical = f"COALESCE({', '.join(available)}, N'{AUX_BLANK}')" if available else f"N'{AUX_BLANK}'"
                    conditions.append(f"({canonical}) = ?")
                    params.append(wanted)
                parts.append(
                    "SELECT TRY_CONVERT(int, [年度]) * 100 + TRY_CONVERT(int, [会计期]) AS ym, "
                    "LTRIM(RTRIM(TRY_CAST([科目代码] AS nvarchar(40)))) AS acct, "
                    f"{currency_expr} AS cur, "
                    "COALESCE(TRY_CAST([借方金额] AS decimal(38,2)), 0) AS d, "
                    "COALESCE(TRY_CAST([贷方金额] AS decimal(38,2)), 0) AS c "
                    f"FROM [{table.replace(']', ']]')}] WITH (NOLOCK) WHERE "
                    + " AND ".join(conditions)
                )
            inner = " UNION ALL ".join(parts)
            sql = (
                "SELECT ym, acct, cur, SUM(d) AS d, SUM(c) AS c FROM (" + inner + ") AS v "
                "WHERE ym > 0 AND acct IS NOT NULL AND acct <> N'' GROUP BY ym, acct, cur ORDER BY ym, acct, cur"
            )
            cur.execute(sql, params)
            rows = [(int(r[0]), str(r[1]), str(r[2]), Decimal(r[3]), Decimal(r[4])) for r in cur.fetchall()]
        except ServiceError:
            raise
        except Exception as exc:
            raise _ledger_bad(
                f"读取凭证账簿失败：{str(exc).splitlines()[0][:200]}",
                "LEDGER_SOURCE_FAILED",
                502,
            ) from exc
        finally:
            cur.close()
            connection.close()
        self._monthly_cache[key] = rows
        return rows

    # ---------- BAL 求值 ----------
    def resolve(
        self,
        book: str,
        account: str,
        metric: str,
        options: dict[str, Any] | None = None,
    ) -> Decimal:
        options = dict(options or {})
        book_code = str(book or "").strip().upper()
        account_code = str(account or "").strip()
        metric_code = str(metric or "").strip().upper()
        if metric_code not in METRIC_BY_CODE:
            raise _ledger_bad(f"不支持的余额指标：{metric}。", "LEDGER_METRIC_INVALID")
        if not ACCOUNT_CODE_RE.match(account_code):
            raise _ledger_bad(f"科目代码格式不正确：{account}。", "LEDGER_ACCOUNT_INVALID")
        accounts = self._load_accounts()
        _, tables = self._book_tables(book_code)
        # 先读取一次该账套的无辅助筛选月度数据；对账户存在性/前缀活动性做校验。
        base_rows = self._monthly(book_code, {})
        known_codes = set(accounts) | {row[1] for row in base_rows}
        if account_code not in known_codes and not any(code.startswith(account_code) for code in known_codes):
            raise _ledger_bad(f"科目代码不存在：{account_code}。", "LEDGER_ACCOUNT_NOT_FOUND")

        allowed = {"start", "end", "exact", "currency", "aux", "month"}
        unknown = sorted(set(options) - allowed)
        if unknown:
            raise _ledger_bad(f"BAL 不支持参数：{'、'.join(unknown)}。可用参数：start、end、exact、currency、aux、month。", "LEDGER_OPTION_INVALID")
        exact = options.get("exact", False)
        if not isinstance(exact, bool):
            raise _ledger_bad("BAL 的 exact 参数只能是 True 或 False。", "LEDGER_OPTION_INVALID")
        start = options.get("start")
        end = options.get("end")
        relative_month = options.get("month")
        if relative_month is not None:
            if isinstance(relative_month, bool) or not isinstance(relative_month, int) or not 1 <= relative_month <= 12:
                raise _ledger_bad("BAL 的 month 参数应为 1–12 的整数月份。", "LEDGER_OPTION_INVALID")
            if metric_code != "PERIOD_DEBIT" or start is not None or end is not None:
                raise _ledger_bad("BAL 的 month 参数只用于 PERIOD_DEBIT，且不能同时指定 start/end。", "LEDGER_OPTION_INVALID")
            report_year, report_month = divmod(self.period_ym, 100)
            if relative_month > report_month:
                # 报告期之后的月份视为尚未发生；即使账簿存在以后期间数据也不提前透露。
                return Decimal("0.00")
            start = end = f"{report_year:04d}-{relative_month:02d}"
        for name, value in (("start", start), ("end", end)):
            if value is not None and (not isinstance(value, str) or not PERIOD_RE.match(value)):
                raise _ledger_bad(f"BAL 的 {name} 参数应为 YYYY-MM。", "LEDGER_PERIOD_INVALID")
        currency = options.get("currency")
        if currency is not None and not isinstance(currency, str):
            raise _ledger_bad("BAL 的 currency 参数应为字符串。", "LEDGER_OPTION_INVALID")
        aux_raw = options.get("aux") or {}
        if not isinstance(aux_raw, dict):
            raise _ledger_bad("BAL 的 aux 参数应为 {维度: 值} 映射。", "LEDGER_OPTION_INVALID")
        aux_filters: dict[str, str] = {}
        for alias, value in aux_raw.items():
            dim_key = AUX_KEY_BY_ALIAS.get(str(alias)) or AUX_KEY_BY_ALIAS.get(str(alias).lower())
            if dim_key is None:
                raise _ledger_bad(f"不支持的辅助核算维度：{alias}。", "LEDGER_OPTION_INVALID")
            text = str(value or "").strip()
            if not text:
                raise _ledger_bad(f"辅助核算「{alias}」的筛选值不能为空。", "LEDGER_OPTION_INVALID")
            aux_filters[dim_key] = text

        if metric_code in PERIOD_METRICS:
            range_start = int(start.replace("-", "")) if start else self.period_ym
            range_end = int(end.replace("-", "")) if end else self.period_ym
            if range_start > range_end:
                raise _ledger_bad("BAL 的 start 不能晚于 end。", "LEDGER_PERIOD_INVALID")
        elif metric_code in YTD_METRICS:
            if start is not None:
                raise _ledger_bad("YTD 指标只接受 end 作为截止期，不接受 start。", "LEDGER_OPTION_INVALID")
            range_end = int(end.replace("-", "")) if end else self.period_ym
            range_start = (range_end // 100) * 100 + 1
        elif metric_code in PRIOR_METRICS:
            if start is not None:
                raise _ledger_bad("PRIOR 往年累计指标只接受 end 作为截止期，不接受 start。", "LEDGER_OPTION_INVALID")
            range_end = int(end.replace("-", "")) if end else self.period_ym
            range_start = (range_end // 100) * 100 + 1
        elif metric_code in BALANCE_END_METRICS:
            if start is not None:
                raise _ledger_bad("期末类指标只接受 end 作为截止期，不接受 start。", "LEDGER_OPTION_INVALID")
            range_end = int(end.replace("-", "")) if end else self.period_ym
        elif metric_code in BEGIN_METRICS:
            if end is not None:
                raise _ledger_bad("期初类指标只接受 start 作为所属期间，不接受 end。", "LEDGER_OPTION_INVALID")
            target = int(start.replace("-", "")) if start else self.period_ym
            range_end = _previous_month(target)
        else:
            raise _ledger_bad(f"不支持的余额指标：{metric_code}。", "LEDGER_METRIC_INVALID")

        cache_key = (
            book_code,
            account_code,
            metric_code,
            range_start if "range_start" in locals() else None,
            range_end,
            exact,
            currency or "",
            tuple(sorted(aux_filters.items())),
            self.period_ym,
        )
        if cache_key in self._result_cache:
            return self._result_cache[cache_key]

        rows = base_rows if not aux_filters else self._monthly(book_code, aux_filters)
        currency_filter = normalize_currency(currency)
        debit = Decimal("0")
        credit = Decimal("0")
        for ym, acct, cur, d, c in rows:
            if exact:
                if acct != account_code:
                    continue
            elif not acct.startswith(account_code):
                continue
            if currency_filter and cur != currency_filter:
                continue
            if ym > range_end:
                continue
            if metric_code in PERIOD_METRICS or metric_code in YTD_METRICS:
                if ym < range_start:
                    continue
                debit += d
                credit += c
            elif metric_code in PRIOR_METRICS:
                if ym >= range_start:
                    continue
                debit += d
                credit += c
            else:
                debit += d
                credit += c
        net = (debit - credit).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if metric_code.endswith("_DEBIT"):
            value = debit if metric_code in PERIOD_METRICS or metric_code in YTD_METRICS or metric_code in PRIOR_METRICS else max(net, Decimal("0"))
        elif metric_code.endswith("_CREDIT"):
            value = credit if metric_code in PERIOD_METRICS or metric_code in YTD_METRICS or metric_code in PRIOR_METRICS else max(-net, Decimal("0"))
        else:
            value = net
        value = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self._result_cache[cache_key] = value
        return value

    # ---------- 选择器辅助 ----------
    def account_options(self, book_code: str, query: str = "", limit: int = 30) -> list[dict[str, Any]]:
        book, _ = self._book_tables(book_code)
        records = self._load_accounts()
        rows = self._monthly(book["code"], {})
        raw_codes = {row[1] for row in rows}
        needle = (query or "").strip().lower()
        active_cache: dict[str, bool] = {}
        options: list[dict[str, Any]] = []
        for code, name in records.items():
            if needle and needle not in code.lower() and needle not in name.lower():
                continue
            active = active_cache.get(code)
            if active is None:
                active = any(raw.startswith(code) for raw in raw_codes)
                active_cache[code] = active
            options.append({"code": code, "name": name, "active": active})
        options.sort(key=lambda item: (0 if item["active"] else 1, len(item["code"]), item["code"]))
        limit = max(1, min(int(limit), 100))
        return options[:limit]


def search_accounts(book_code: str, query: str = "", limit: int = 30) -> list[dict[str, Any]]:
    # 科目搜索只需要字典与活动科目，不需要余额口径；在这里使用一个默认期间即可，不返回任何金额。
    runtime = LedgerRuntime(datetime.now(timezone.utc).strftime("%Y-%m"))
    try:
        return runtime.account_options(book_code, query, limit)
    finally:
        # LedgerRuntime 不持有跨调用连接；这里仅释放内存引用。
        pass
