from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Frame:
    columns: list[str]
    rows: list[dict[str, Any]]
    lineage: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.rows)

