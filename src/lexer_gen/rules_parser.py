"""词法规则文件（``.lex``）解析器（成员 A）。

支持语法
--------
- 空行与以 ``#`` 开头的注释行自动忽略；
- ``@block_comment <起始符> <结束符>``：声明块注释边界（如 ``/*`` 与 ``*/``）；
- ``@skip <规则名> : <正则表达式>``：声明需跳过、不产出 Token 的规则（如空白、单行注释）；
- ``<Token类别> : <正则表达式>``：声明正式词素规则。

优先级约定
----------
按规则在文件中出现的顺序分配递增的 ``priority``（数字越小优先级越高）。
当两个规则匹配到相同长度的前缀时，优先选择 ``priority`` 更小的规则，
因此关键字规则排在 ``IDENT`` 之前即可保证关键字优先。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_RULE_LINE_RE = re.compile(r"^(\S+)\s*:\s+(.+)$")


@dataclass(frozen=True)
class LexRule:
    """单条词法规则。"""

    name: str
    pattern: str
    priority: int
    skip: bool = False
    line: int = 0


@dataclass(frozen=True)
class BlockCommentSpec:
    """成对块注释配置（例如 ``/*`` 与 ``*/``）。"""

    start: str
    end: str
    line: int = 0


@dataclass(frozen=True)
class LexRuleSet:
    """从 ``.lex`` 文件解析得到的完整规则集。"""

    rules: tuple[LexRule, ...]
    block_comments: tuple[BlockCommentSpec, ...] = ()

    @property
    def token_rules(self) -> tuple[LexRule, ...]:
        """返回所有会产出正式 Token 的规则（不含 ``@skip`` 规则）。"""
        return tuple(rule for rule in self.rules if not rule.skip)

    @property
    def skip_rules(self) -> tuple[LexRule, ...]:
        """返回所有需跳过的规则（空白、单行注释等）。"""
        return tuple(rule for rule in self.rules if rule.skip)


def parse_lex_rules(text: str, *, source_name: str = "<string>") -> LexRuleSet:
    """解析词法规则文本，返回 :class:`LexRuleSet`。"""
    rules: list[LexRule] = []
    block_comments: list[BlockCommentSpec] = []

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        # 只去掉行首空白与行尾换行，避免误删正则末尾可能存在的显式字符
        stripped = raw_line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue

        if stripped.startswith("@block_comment"):
            parts = stripped.split()
            if len(parts) != 3:
                raise ValueError(
                    f"{source_name} 第 {line_no} 行：@block_comment 语法应为 "
                    "`@block_comment <起始符> <结束符>`"
                )
            block_comments.append(
                BlockCommentSpec(start=parts[1], end=parts[2], line=line_no)
            )
            continue

        skip = False
        body = stripped
        if body.startswith("@skip"):
            after_skip = body[len("@skip") :]
            if not after_skip or not after_skip[0].isspace():
                raise ValueError(
                    f"{source_name} 第 {line_no} 行：@skip 后必须跟空白和规则定义"
                )
            skip = True
            body = after_skip.lstrip()

        match = _RULE_LINE_RE.match(body)
        if not match:
            raise ValueError(
                f"{source_name} 第 {line_no} 行：无法解析词法规则 {raw_line!r}，"
                "期望格式为 `<名称> : <正则表达式>`"
            )

        name = match.group(1)
        pattern = match.group(2).rstrip("\r\n")
        if not pattern:
            raise ValueError(f"{source_name} 第 {line_no} 行：规则 {name!r} 的正则表达式为空")

        rules.append(
            LexRule(
                name=name,
                pattern=pattern,
                priority=len(rules),
                skip=skip,
                line=line_no,
            )
        )

    if not rules:
        raise ValueError(f"{source_name} 中未定义任何词法规则")

    return LexRuleSet(rules=tuple(rules), block_comments=tuple(block_comments))


def parse_lex_file(path: str | Path) -> LexRuleSet:
    """从文件路径读取并解析 ``.lex`` 词法规则文件。"""
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")
    return parse_lex_rules(text, source_name=str(file_path))
