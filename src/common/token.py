"""Token 内部表达（对应 output/tokens.json 的单条记录）。

字段约定见 AGENTS.md 第 4.2 节：

    {"type": "IDENT", "value": "count", "line": 3, "col": 5}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Token:
    """词法分析器输出的一个词法单元。"""

    type: str
    value: str
    line: int
    col: int

    def to_dict(self) -> dict[str, Any]:
        """转为可直接写入 JSON 的字典。"""
        return {
            "type": self.type,
            "value": self.value,
            "line": self.line,
            "col": self.col,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Token":
        """从 JSON 字典还原 Token。"""
        return cls(
            type=str(data["type"]),
            value=str(data["value"]),
            line=int(data.get("line", 0)),
            col=int(data.get("col", 0)),
        )
