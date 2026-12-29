"""进程内登录失败节流。

单进程本地样板足够；多实例生产部署时应把计数放到 Redis 等共享存储，
或直接在反向代理/身份提供方统一限流。按“来源 + 账号”与“来源”双桶限制，
成功登录会清空该来源/账号的失败计数，不影响其他账号。
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from .errors import ServiceError

WINDOW_SECONDS = 300
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_SOURCE = 20
_LOCK = threading.Lock()
_FAILURES: dict[tuple[str, str], list[float]] = defaultdict(list)


def _prune(bucket: list[float], now: float) -> list[float]:
    return [stamp for stamp in bucket if now - stamp < WINDOW_SECONDS]


def _account_key(source: str, username: str) -> tuple[str, str]:
    return (f"account:{source}", username.strip().lower()[:80])


def _source_key(source: str) -> tuple[str, str]:
    return ("source", source[:100])


def check_login_allowed(source: str, username: str) -> None:
    now = time.monotonic()
    with _LOCK:
        account = _prune(_FAILURES.get(_account_key(source, username), []), now)
        _FAILURES[_account_key(source, username)] = account
        source_bucket = _prune(_FAILURES.get(_source_key(source), []), now)
        _FAILURES[_source_key(source)] = source_bucket
        if len(account) >= MAX_FAILURES_PER_ACCOUNT or len(source_bucket) >= MAX_FAILURES_PER_SOURCE:
            raise ServiceError(
                "登录失败次数过多，请稍后再试，或联系管理员处理。",
                code="LOGIN_RATE_LIMITED",
                status=429,
            )


def record_login_failure(source: str, username: str) -> None:
    now = time.monotonic()
    with _LOCK:
        _FAILURES[_account_key(source, username)].append(now)
        _FAILURES[_source_key(source)].append(now)


def clear_login_failures(source: str, username: str) -> None:
    with _LOCK:
        _FAILURES.pop(_account_key(source, username), None)


def reset_login_guard() -> None:
    """仅测试夹具使用。"""

    with _LOCK:
        _FAILURES.clear()
