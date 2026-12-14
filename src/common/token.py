"""单词符号（Token）内部表达定义。

契约约定（见 ``docs/接口说明.md`` §1）：
- ``type``：Token 类别；关键字与运算符/界符直接用原文，标识符为 ``IDENT``，
  整型常数为 ``NUMBER``，文件结束符为 ``EOF``；
- ``value``：源程序中的词素原文（EOF 的 ``value`` 固定为 ``"$"``）；
- ``line`` / ``col``：1-based 行号与列号，指向词素首字符。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

EOF_TOKEN_TYPE = "EOF"


@dataclass(frozen=True)
class Token:
    """不可变的词法单元对象。"""

    type: str
    value: str
    line: int
    col: int

    def to_dict(self) -> dict[str, Any]:
        """转换为可 JSON 序列化的契约字典。"""
        return {
            "type": self.type,
            "value": self.value,
            "line": self.line,
            "col": self.col,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Token":
        """从 JSON 字典还原 Token，便于读取 output/tokens.json。"""
        return cls(
            type=str(data["type"]),
            value=str(data["value"]),
            line=int(data.get("line", 0)),
            col=int(data.get("col", 0)),
        )


def make_eof(line: int, col: int) -> Token:
    """构造位于指定位置的 EOF 结束标记，供 LR(1) 语法分析器使用。"""
    return Token(type=EOF_TOKEN_TYPE, value="$", line=line, col=col)
