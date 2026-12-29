from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from .api import current_user
from .services import ledger


router = APIRouter(prefix="/api/ledger")


@router.get("/catalog")
def ledger_catalog(_: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return ledger.get_catalog()


@router.get("/accounts")
def ledger_accounts(
    book: str = Query(min_length=1, max_length=20),
    query: str = Query(default="", max_length=80),
    limit: int = Query(default=30, ge=1, le=100),
    _: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    return {"items": ledger.search_accounts(book, query, limit)}

