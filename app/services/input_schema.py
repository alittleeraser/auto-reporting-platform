"""手填单元格的结构指纹。

每一条手填值按“单元格坐标 + 存储格式”绑定，而不是只按坐标覆盖。草稿把
数字格改成文字格时，旧数字值仍归原发布版本，新文字值另存一份；其他未变化的
手填格不受影响。整张表样的结构指纹另用于运行快照和审计。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _cell_order(key: str) -> tuple[int, int]:
    try:
        row, col = key.split(":", 1)
        return int(row), int(col)
    except (ValueError, AttributeError):
        return (10**9, 10**9)


def input_schema_key(spec: dict[str, Any]) -> str:
    """返回只由手填格位置和展示/存储格式决定的稳定指纹。"""

    cells = spec.get("cells") if isinstance(spec, dict) else None
    cells = cells if isinstance(cells, dict) else {}
    inputs: list[dict[str, str]] = []
    for key in sorted(cells, key=_cell_order):
        cell = cells.get(key)
        if not isinstance(cell, dict) or cell.get("kind") != "input":
            continue
        inputs.append(
            {
                "cell": str(key),
                "format": str(cell.get("format") or "number2"),
            }
        )
    payload = json.dumps({"version": 1, "inputs": inputs}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def input_cell_key(cell_key: str, fmt: str) -> str:
    """单个手填格的存储绑定指纹（坐标 + 格式）。"""

    payload = json.dumps(
        {"version": 1, "cell": str(cell_key), "format": str(fmt or "number2")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def input_cell_keys(spec: dict[str, Any]) -> dict[str, str]:
    """当前表样的每个手填格分别对应哪个存储绑定。"""

    cells = spec.get("cells") if isinstance(spec, dict) else None
    cells = cells if isinstance(cells, dict) else {}
    return {
        str(key): input_cell_key(str(key), str(cell.get("format") or "number2"))
        for key, cell in cells.items()
        if isinstance(cell, dict) and cell.get("kind") == "input"
    }
