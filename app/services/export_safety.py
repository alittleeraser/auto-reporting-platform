"""Shared safeguards for Excel and template-file outputs."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import settings

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def excel_safe_text(value: Any) -> Any:
    """Neutralize spreadsheet formula prefixes when a text value is exported."""

    if not isinstance(value, str):
        return value
    return "'" + value if value.startswith(_FORMULA_PREFIXES) else value


def validate_template_filename(name: Any) -> str:
    """Only allow a basename .xlsx directly below a trusted template directory."""

    text = str(name or "").strip()
    if (not text or len(text) > 200 or "/" in text or "\\" in text or ":" in text
            or text in {".", ".."} or text.startswith(".") or not text.lower().endswith(".xlsx")):
        raise ValueError("导出模板文件名不合法，只允许模板目录下的 .xlsx 文件名。")
    if Path(text).name != text:
        raise ValueError("导出模板文件名不合法，只允许模板目录下的 .xlsx 文件名。")
    return text


def resolve_template_workbook(name: Any) -> Path:
    """Resolve a whitelisted workbook basename within the two configured data dirs."""

    filename = validate_template_filename(name)
    bases = [(settings.root_dir / "data" / "report_templates").resolve(),
             (settings.data_dir / "report_templates").resolve()]
    seen: set[Path] = set()
    for base in bases:
        if base in seen:
            continue
        seen.add(base)
        candidate = (base / filename).resolve()
        if candidate.parent != base:
            raise ValueError("导出模板路径越界。")
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(filename)
