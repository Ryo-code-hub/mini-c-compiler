"""正则表达式预处理与中缀转后缀模块（成员 A）。

处理管线
--------
输入一条正规式字符串（例如 ``[a-zA-Z_][a-zA-Z0-9_]*``），依次执行三步：

1. :func:`tokenize_regex`：词法拆分正规式本身，解析转义符、字符类 ``[...]``、
   取反字符类 ``[^...]``、通配符 ``.`` 以及正则运算符 ``| * + ? ( )``；
2. :func:`insert_concat`：在相邻操作数/子表达式之间显式补全连接运算符 ``CONCAT``；
3. :func:`to_postfix`：使用 Shunting-Yard（调度场）算法将中缀正则转为后缀序列，
   方便下一阶段的 Thompson 算法直接用栈构造 NFA。

为什么使用 :class:`CharSet` 而不是把字符类展开成一堆 ``|``？
----------------------------------------------------------
1. ``[^\\n]`` 等取反字符类需要匹配包含中文注释在内的任意非换行 Unicode 字符，
   无法靠枚举 ASCII 展开；用 ``CharSet(chars={'\\n'}, negated=True)`` 即可精确表达。
2. 单个字符类作为一个叶子操作数进入 Thompson 算法，NFA/DFA 状态数大幅减少，
   且便于后续按字符等价类构造并可视化清晰的状态转移图。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

_ESCAPE_MAP: dict[str, str] = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
}


class RegexTokenKind(Enum):
    """正则词元类型。"""

    CHARSET = "CHARSET"      # 字符或字符集合（操作数）
    UNION = "UNION"          # 选择运算符 |
    CONCAT = "CONCAT"        # 显式连接运算符 ·
    STAR = "STAR"            # 克林闭包 *
    PLUS = "PLUS"            # 正闭包 +
    OPTIONAL = "OPTIONAL"    # 可选 ?
    LPAREN = "LPAREN"        # 左括号 (
    RPAREN = "RPAREN"        # 右括号 )


_UNARY_KINDS = {RegexTokenKind.STAR, RegexTokenKind.PLUS, RegexTokenKind.OPTIONAL}
_BINARY_KINDS = {RegexTokenKind.UNION, RegexTokenKind.CONCAT}
_PRECEDENCE: dict[RegexTokenKind, int] = {
    RegexTokenKind.UNION: 1,
    RegexTokenKind.CONCAT: 2,
    RegexTokenKind.STAR: 3,
    RegexTokenKind.PLUS: 3,
    RegexTokenKind.OPTIONAL: 3,
}


@dataclass(frozen=True)
class CharSet:
    """正则表达式中的单个字符匹配集合。

    - ``negated=False``：匹配 ``chars`` 中的任意一个字符；
    - ``negated=True``：匹配除 ``chars`` 以外的任意字符（支持完整 Unicode）。
    """

    chars: frozenset[str]
    negated: bool = False

    @classmethod
    def single(cls, ch: str) -> "CharSet":
        return cls(chars=frozenset((ch,)), negated=False)

    @classmethod
    def any_except_newline(cls) -> "CharSet":
        return cls(chars=frozenset(("\n",)), negated=True)

    def matches(self, ch: str) -> bool:
        """判断单个字符是否满足该字符集合。"""
        if len(ch) != 1:
            return False
        return (ch not in self.chars) if self.negated else (ch in self.chars)

    def describe(self) -> str:
        """生成便于调试与可视化展示的紧凑标签。"""
        if not self.negated and len(self.chars) == 1:
            return _format_char(next(iter(self.chars)))
        body = _format_char_ranges(self.chars)
        prefix = "^" if self.negated else ""
        return f"[{prefix}{body}]"


@dataclass(frozen=True)
class RegexToken:
    """正则解析过程中的中间词元。"""

    kind: RegexTokenKind
    charset: CharSet | None = None

    def __repr__(self) -> str:
        if self.kind is RegexTokenKind.CHARSET and self.charset is not None:
            return f"RegexToken(CHARSET, {self.charset.describe()!r})"
        return f"RegexToken({self.kind.name})"


def _format_char(ch: str) -> str:
    specials = {"\n": r"\n", "\t": r"\t", "\r": r"\r", " ": "SP"}
    return specials.get(ch, ch)


def _format_char_ranges(chars: frozenset[str]) -> str:
    """将有序字符集压缩为连续区间表示，例如 ``a-z0-9_``。"""
    ordered = sorted(chars, key=ord)
    if not ordered:
        return ""
    parts: list[str] = []
    start = prev = ordered[0]

    def flush(lo: str, hi: str) -> None:
        if lo == hi:
            parts.append(_format_char(lo))
        elif ord(hi) - ord(lo) == 1:
            parts.append(_format_char(lo) + _format_char(hi))
        else:
            parts.append(f"{_format_char(lo)}-{_format_char(hi)}")

    for ch in ordered[1:]:
        if ord(ch) == ord(prev) + 1 and ch.isalnum() and prev.isalnum():
            prev = ch
        else:
            flush(start, prev)
            start = prev = ch
    flush(start, prev)
    return "".join(parts)


def _read_escape(pattern: str, index: int) -> tuple[str, int]:
    """读取位于 ``index``（指向反斜杠）的转义字符，返回 ``(真实字符, 下一索引)``。"""
    if index + 1 >= len(pattern):
        raise ValueError(f"正则表达式末尾存在未完成的转义符 '\\'：{pattern!r}")
    escaped = pattern[index + 1]
    return _ESCAPE_MAP.get(escaped, escaped), index + 2


def _read_char_class(pattern: str, start_index: int) -> tuple[CharSet, int]:
    """解析从 ``start_index``（指向 ``[``）开始的字符类 ``[...]`` 或 ``[^...]``。"""
    idx = start_index + 1
    length = len(pattern)
    if idx >= length:
        raise ValueError(f"正则表达式存在未闭合的字符类 '['：{pattern!r}")

    negated = False
    if pattern[idx] == "^":
        negated = True
        idx += 1

    # 记录字符类的元素及其是否为转义字面量，防止 [a\-z] 被误当成区间
    items: list[tuple[str, bool]] = []
    closed = False
    while idx < length:
        ch = pattern[idx]
        if ch == "]":
            closed = True
            idx += 1
            break
        if ch == "\\":
            real_ch, idx = _read_escape(pattern, idx)
            items.append((real_ch, True))
        else:
            items.append((ch, False))
            idx += 1

    if not closed:
        raise ValueError(f"正则表达式存在未闭合的字符类 '['：{pattern!r}")
    if not items:
        raise ValueError(f"正则表达式不允许空字符类 '[]'：{pattern!r}")

    chars: set[str] = set()
    pos = 0
    while pos < len(items):
        ch, _ = items[pos]
        # 检查是否构成合法的字符区间 a-z（中间的 '-' 不能是转义字面量）
        if (
            pos + 2 < len(items)
            and items[pos + 1] == ("-", False)
        ):
            end_ch, _ = items[pos + 2]
            if ord(ch) > ord(end_ch):
                raise ValueError(
                    f"字符类区间非法 '{ch}-{end_ch}'（起始码点大于结束码点）：{pattern!r}"
                )
            for code in range(ord(ch), ord(end_ch) + 1):
                chars.add(chr(code))
            pos += 3
        else:
            chars.add(ch)
            pos += 1

    return CharSet(chars=frozenset(chars), negated=negated), idx


def tokenize_regex(pattern: str) -> list[RegexToken]:
    """第一步：将正则字符串拆分为 :class:`RegexToken` 序列。"""
    if not pattern:
        raise ValueError("正则表达式不能为空")

    tokens: list[RegexToken] = []
    idx = 0
    length = len(pattern)

    while idx < length:
        ch = pattern[idx]
        if ch == "\\":
            real_ch, idx = _read_escape(pattern, idx)
            tokens.append(RegexToken(RegexTokenKind.CHARSET, CharSet.single(real_ch)))
        elif ch == "[":
            charset, idx = _read_char_class(pattern, idx)
            tokens.append(RegexToken(RegexTokenKind.CHARSET, charset))
        elif ch == ".":
            tokens.append(RegexToken(RegexTokenKind.CHARSET, CharSet.any_except_newline()))
            idx += 1
        elif ch == "|":
            tokens.append(RegexToken(RegexTokenKind.UNION))
            idx += 1
        elif ch == "*":
            tokens.append(RegexToken(RegexTokenKind.STAR))
            idx += 1
        elif ch == "+":
            tokens.append(RegexToken(RegexTokenKind.PLUS))
            idx += 1
        elif ch == "?":
            tokens.append(RegexToken(RegexTokenKind.OPTIONAL))
            idx += 1
        elif ch == "(":
            tokens.append(RegexToken(RegexTokenKind.LPAREN))
            idx += 1
        elif ch == ")":
            tokens.append(RegexToken(RegexTokenKind.RPAREN))
            idx += 1
        else:
            tokens.append(RegexToken(RegexTokenKind.CHARSET, CharSet.single(ch)))
            idx += 1

    return tokens


def insert_concat(tokens: list[RegexToken]) -> list[RegexToken]:
    """第二步：在需要隐式连接的相邻词元之间插入显式 ``CONCAT`` 运算符。

    规则：当前一个词元可以是“完整子表达式的结尾”（``CHARSET`` / ``)`` / ``*`` / ``+`` / ``?``），
    且后一个词元可以是“新子表达式的开头”（``CHARSET`` / ``(``）时，插入 ``CONCAT``。
    """
    if not tokens:
        return []

    left_end_kinds = {
        RegexTokenKind.CHARSET,
        RegexTokenKind.RPAREN,
        RegexTokenKind.STAR,
        RegexTokenKind.PLUS,
        RegexTokenKind.OPTIONAL,
    }
    right_start_kinds = {
        RegexTokenKind.CHARSET,
        RegexTokenKind.LPAREN,
    }

    result: list[RegexToken] = [tokens[0]]
    for current in tokens[1:]:
        prev = result[-1]
        if prev.kind in left_end_kinds and current.kind in right_start_kinds:
            result.append(RegexToken(RegexTokenKind.CONCAT))
        result.append(current)
    return result


def to_postfix(tokens: list[RegexToken]) -> list[RegexToken]:
    """第三步：使用 Shunting-Yard（调度场）算法将中缀正则词元转为后缀序列。

    运算符优先级（由高到低）：
    1. 一元后缀闭包：``*``、``+``、``?``（直接作用于前一个子表达式）；
    2. 二元连接：``CONCAT``（左结合）；
    3. 二元选择：``|``（左结合）。
    """
    if not tokens:
        raise ValueError("正则词元序列为空")

    output: list[RegexToken] = []
    op_stack: list[RegexToken] = []
    prev_kind: RegexTokenKind | None = None

    for token in tokens:
        kind = token.kind
        if kind is RegexTokenKind.CHARSET:
            output.append(token)
        elif kind is RegexTokenKind.LPAREN:
            op_stack.append(token)
        elif kind is RegexTokenKind.RPAREN:
            if prev_kind is RegexTokenKind.LPAREN:
                raise ValueError("正则表达式中不允许空括号 '()'")
            if prev_kind in _BINARY_KINDS:
                raise ValueError("右括号 ')' 前存在缺少操作数的二元运算符")
            matched_lparen = False
            while op_stack:
                top = op_stack.pop()
                if top.kind is RegexTokenKind.LPAREN:
                    matched_lparen = True
                    break
                output.append(top)
            if not matched_lparen:
                raise ValueError("正则表达式中存在多余的右括号 ')'")
        elif kind in _UNARY_KINDS:
            if prev_kind not in {
                RegexTokenKind.CHARSET,
                RegexTokenKind.RPAREN,
                RegexTokenKind.STAR,
                RegexTokenKind.PLUS,
                RegexTokenKind.OPTIONAL,
            }:
                raise ValueError(f"一元运算符 {kind.name} 缺少左侧操作数")
            # 一元后缀运算符优先级最高，直接输出到后缀序列
            output.append(token)
        elif kind in _BINARY_KINDS:
            if prev_kind is None or prev_kind in (_BINARY_KINDS | {RegexTokenKind.LPAREN}):
                raise ValueError(f"二元运算符 {kind.name} 缺少左侧操作数")
            curr_prec = _PRECEDENCE[kind]
            while (
                op_stack
                and op_stack[-1].kind is not RegexTokenKind.LPAREN
                and _PRECEDENCE[op_stack[-1].kind] >= curr_prec
            ):
                output.append(op_stack.pop())
            op_stack.append(token)
        else:  # pragma: no cover - 防御性分支
            raise ValueError(f"未知正则词元类型：{kind}")

        prev_kind = kind

    if prev_kind in _BINARY_KINDS:
        raise ValueError(f"正则表达式末尾存在缺少右侧操作数的运算符 {prev_kind.name}")

    while op_stack:
        top = op_stack.pop()
        if top.kind is RegexTokenKind.LPAREN:
            raise ValueError("正则表达式中存在未闭合的左括号 '('")
        output.append(top)

    _validate_postfix(output)
    return output


def _validate_postfix(postfix: list[RegexToken]) -> None:
    """用模拟栈深度校验后缀表达式结构完整性。"""
    depth = 0
    for token in postfix:
        if token.kind is RegexTokenKind.CHARSET:
            depth += 1
        elif token.kind in _UNARY_KINDS:
            if depth < 1:
                raise ValueError(f"后缀表达式非法：{token.kind.name} 缺少操作数")
        elif token.kind in _BINARY_KINDS:
            if depth < 2:
                raise ValueError(f"后缀表达式非法：{token.kind.name} 缺少操作数")
            depth -= 1
    if depth != 1:
        raise ValueError(f"后缀表达式结构非法（最终栈深度为 {depth}，应为 1）")


def regex_to_postfix(pattern: str) -> list[RegexToken]:
    """一站式入口：正则字符串 -> 词元化 -> 补全显式连接 -> 后缀表达式。"""
    return to_postfix(insert_concat(tokenize_regex(pattern)))
