"""Thompson 算法：从后缀正则表达式构造 ε-NFA（成员 A）。

算法核心
--------
按照编译原理教材的经典 Thompson 构造法，为每个正则子表达式维护一个拥有
**唯一初态**和**唯一终态**的片段 :class:`NFAFragment`：

1. 基本字符集 ``c``：新建初态 ``s`` 与终态 ``e``，加一条带标签 ``c`` 的转移边；
2. 连接 ``r1 · r2``：用一条 ε-边把 ``r1.accept`` 接到 ``r2.start``；
3. 选择 ``r1 | r2``：新建 ``s`` 和 ``e``，``s`` 经 ε 分别连向 ``r1.start``、``r2.start``，
   ``r1.accept``、``r2.accept`` 经 ε 汇入 ``e``；
4. 克林闭包 ``r*``：新建 ``s`` 和 ``e``，加入进入循环、回边、跳过（0 次）和离开 4 条 ε-边；
5. 正闭包 ``r+``：与 ``r*`` 类似，但去掉 ``s -> e`` 的跳过边（至少匹配 1 次）；
6. 可选 ``r?``：新建 ``s`` 和 ``e``，允许直接 ``s -> e`` 或经过 ``r`` 到达 ``e``。

多条词法规则合并
----------------
为整份词法规则集构造一个**全局初态**，经 ε-边分别指向每条规则 NFA 的初态；
每条规则的终态挂载对应的 :class:`LexRule`（含 ``name``、``priority``、``skip``），
供下一阶段的子集法在终态冲突时按优先级裁决。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .regex_parser import CharSet, RegexToken, RegexTokenKind, regex_to_postfix
from .rules_parser import LexRule, LexRuleSet


@dataclass
class NFAState:
    """NFA 中的单个状态节点。"""

    id: int
    epsilon: list[int] = field(default_factory=list)
    transitions: list[tuple[CharSet, int]] = field(default_factory=list)
    accept_rule: LexRule | None = None


@dataclass(frozen=True)
class NFAFragment:
    """Thompson 构造过程中的 NFA 片段（唯一初态与唯一终态）。"""

    start: int
    accept: int


@dataclass
class NFA:
    """完整的非确定有限自动机（含多规则接受态映射）。"""

    start: int
    states: dict[int, NFAState]
    accept_states: dict[int, LexRule]

    @property
    def state_count(self) -> int:
        return len(self.states)


class _NFABuilder:
    """内部状态编号分配器与 Thompson 片段构造器。"""

    def __init__(self) -> None:
        self._next_id = 0
        self.states: dict[int, NFAState] = {}

    def new_state(self) -> int:
        state_id = self._next_id
        self._next_id += 1
        self.states[state_id] = NFAState(id=state_id)
        return state_id

    def add_epsilon(self, source: int, target: int) -> None:
        self.states[source].epsilon.append(target)

    def add_transition(self, source: int, charset: CharSet, target: int) -> None:
        self.states[source].transitions.append((charset, target))

    def build_fragment(self, postfix: list[RegexToken]) -> NFAFragment:
        """按后缀正则序列，用操作数栈构造 Thompson NFA 片段。"""
        stack: list[NFAFragment] = []

        for token in postfix:
            kind = token.kind
            if kind is RegexTokenKind.CHARSET:
                assert token.charset is not None
                s = self.new_state()
                e = self.new_state()
                self.add_transition(s, token.charset, e)
                stack.append(NFAFragment(s, e))

            elif kind is RegexTokenKind.CONCAT:
                frag2 = stack.pop()
                frag1 = stack.pop()
                self.add_epsilon(frag1.accept, frag2.start)
                stack.append(NFAFragment(frag1.start, frag2.accept))

            elif kind is RegexTokenKind.UNION:
                frag2 = stack.pop()
                frag1 = stack.pop()
                s = self.new_state()
                e = self.new_state()
                self.add_epsilon(s, frag1.start)
                self.add_epsilon(s, frag2.start)
                self.add_epsilon(frag1.accept, e)
                self.add_epsilon(frag2.accept, e)
                stack.append(NFAFragment(s, e))

            elif kind is RegexTokenKind.STAR:
                frag = stack.pop()
                s = self.new_state()
                e = self.new_state()
                self.add_epsilon(s, frag.start)
                self.add_epsilon(s, e)
                self.add_epsilon(frag.accept, frag.start)
                self.add_epsilon(frag.accept, e)
                stack.append(NFAFragment(s, e))

            elif kind is RegexTokenKind.PLUS:
                frag = stack.pop()
                s = self.new_state()
                e = self.new_state()
                self.add_epsilon(s, frag.start)
                self.add_epsilon(frag.accept, frag.start)
                self.add_epsilon(frag.accept, e)
                stack.append(NFAFragment(s, e))

            elif kind is RegexTokenKind.OPTIONAL:
                frag = stack.pop()
                s = self.new_state()
                e = self.new_state()
                self.add_epsilon(s, frag.start)
                self.add_epsilon(s, e)
                self.add_epsilon(frag.accept, e)
                stack.append(NFAFragment(s, e))

            else:  # pragma: no cover - 后缀序列不应包含括号
                raise ValueError(f"Thompson 构造不支持的后缀词元：{kind}")

        if len(stack) != 1:
            raise ValueError(f"Thompson 构造结束时栈长度异常（应为 1，实际为 {len(stack)}）")
        return stack[0]


def build_rule_nfa(rule: LexRule) -> NFA:
    """为单条词法规则构造 Thompson ε-NFA。"""
    builder = _NFABuilder()
    postfix = regex_to_postfix(rule.pattern)
    frag = builder.build_fragment(postfix)
    builder.states[frag.accept].accept_rule = rule
    return NFA(
        start=frag.start,
        states=builder.states,
        accept_states={frag.accept: rule},
    )


def build_regex_nfa(pattern: str, *, rule_name: str = "REGEX") -> NFA:
    """便捷接口：直接从单个正则表达式字符串构造 ε-NFA（常用于单元测试）。"""
    return build_rule_nfa(LexRule(name=rule_name, pattern=pattern, priority=0))


def build_combined_nfa(rule_set: LexRuleSet) -> NFA:
    """把词法规则集中的所有规则合并为单个总 ε-NFA。

    全局初态通过 ε-转移同时连接所有规则的初态；各规则的终态分别记录对应
    :class:`LexRule`，保留其声明优先级。
    """
    if not rule_set.rules:
        raise ValueError("规则集为空，无法构造合并 NFA")

    builder = _NFABuilder()
    global_start = builder.new_state()
    accept_states: dict[int, LexRule] = {}

    for rule in rule_set.rules:
        postfix = regex_to_postfix(rule.pattern)
        frag = builder.build_fragment(postfix)
        builder.add_epsilon(global_start, frag.start)
        builder.states[frag.accept].accept_rule = rule
        accept_states[frag.accept] = rule

    return NFA(
        start=global_start,
        states=builder.states,
        accept_states=accept_states,
    )
