"""子集法（Subset Construction）：将 ε-NFA 确定化为 DFA（成员 A）。

算法步骤
--------
1. **收集有限字母表**（:func:`collect_alphabet`）：
   收集 NFA 中所有 :class:`CharSet` 显式提到的字符集合；若存在取反字符类（例如
   单行注释中的 ``[^\\n]``），额外引入一个哨兵符号 ``OTHER_SYMBOL``（``"<OTHER>"``），
   代表“未在任何显式字符集中出现的任意 Unicode 字符（如中文注释或非法字符 ``@``）”。
   这样字母表严格有限且规模很小，又能 100% 兼容任意 Unicode 输入。
2. **求初态闭包**：计算 ``D0 = ε-closure({nfa.start})`` 并加入待处理队列。
3. **广度优先扩展**：对队列中的每个 DFA 状态（本质是一个 NFA 状态子集 ``T``），
   枚举字母表中的每个符号 ``a``：
   - 计算 ``U = ε-closure(move(T, a))``；
   - 若 ``U`` 非空且尚未编号，则分配新的 DFA 状态 ID 并入队；
   - 记录确定转移 ``δ(T, a) = U``。
4. **终态冲突裁决**：若某 DFA 状态对应的 NFA 子集同时包含多个规则的终态
   （例如匹配完 ``int`` 时同时落入关键字 ``int`` 与标识符 ``IDENT`` 的终态），
   选择 ``priority`` 最小（规则文件中排在更前面）的规则作为该 DFA 状态的接受规则。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Iterable

from .nfa import NFA
from .regex_parser import CharSet
from .rules_parser import LexRule

#: 代表“未在任何显式字符集中出现的所有其他 Unicode 字符”的哨兵符号
OTHER_SYMBOL = "<OTHER>"


@dataclass
class DFAState:
    """DFA 中的单个状态节点。"""

    id: int
    nfa_states: frozenset[int] = field(default_factory=frozenset)
    transitions: dict[str, int] = field(default_factory=dict)
    accept_rule: LexRule | None = None
    #: 最小化后用于记录被合并进该等价类的原始 DFA 状态名称列表（供可视化展示）
    members: tuple[str, ...] = ()


@dataclass
class DFA:
    """确定有限自动机（同时用于子集法产物与最小化产物）。"""

    start: int
    states: dict[int, DFAState]
    alphabet: tuple[str, ...]
    has_other: bool = False
    state_prefix: str = "D"

    @property
    def state_count(self) -> int:
        return len(self.states)

    @property
    def accept_state_ids(self) -> tuple[int, ...]:
        return tuple(
            state_id
            for state_id, state in sorted(self.states.items())
            if state.accept_rule is not None
        )

    def state_name(self, state_id: int) -> str:
        return f"{self.state_prefix}{state_id}"

    def map_char(self, ch: str) -> str | None:
        """把输入源码中的单个字符映射到 DFA 字母表符号；无对应符号返回 None。"""
        if ch in self._explicit_chars:
            return ch
        return OTHER_SYMBOL if self.has_other else None

    @property
    def _explicit_chars(self) -> frozenset[str]:
        cached = getattr(self, "_explicit_chars_cache", None)
        if cached is None:
            cached = frozenset(sym for sym in self.alphabet if sym != OTHER_SYMBOL)
            object.__setattr__(self, "_explicit_chars_cache", cached)
        return cached

    def match_full(self, text: str) -> LexRule | None:
        """从初态开始完整消费 ``text``，若停在终态则返回对应规则，否则返回 None。"""
        current = self.start
        for ch in text:
            symbol = self.map_char(ch)
            if symbol is None:
                return None
            next_state = self.states[current].transitions.get(symbol)
            if next_state is None:
                return None
            current = next_state
        return self.states[current].accept_rule


def _charset_matches_symbol(charset: CharSet, symbol: str) -> bool:
    """判断 ``charset`` 是否匹配字母表符号 ``symbol``（含 ``OTHER_SYMBOL``）。"""
    if symbol == OTHER_SYMBOL:
        return charset.negated
    return charset.matches(symbol)


def collect_alphabet(nfa: NFA) -> tuple[tuple[str, ...], bool]:
    """收集 NFA 的有限输入字母表，返回 ``(alphabet, has_other)``。"""
    explicit_chars: set[str] = set()
    has_negated = False

    for state in nfa.states.values():
        for charset, _target in state.transitions:
            explicit_chars.update(charset.chars)
            if charset.negated:
                has_negated = True

    symbols = sorted(explicit_chars, key=ord)
    if has_negated:
        symbols.append(OTHER_SYMBOL)
    return tuple(symbols), has_negated


def epsilon_closure(nfa: NFA, state_ids: Iterable[int]) -> frozenset[int]:
    """计算状态集合的 ε-闭包：从 ``state_ids`` 仅沿 ε-边可达的所有 NFA 状态。"""
    closure: set[int] = set(state_ids)
    stack: list[int] = list(closure)

    while stack:
        current = stack.pop()
        for target in nfa.states[current].epsilon:
            if target not in closure:
                closure.add(target)
                stack.append(target)

    return frozenset(closure)


def move(nfa: NFA, state_ids: Iterable[int], symbol: str) -> frozenset[int]:
    """计算 ``move(T, a)``：从 ``state_ids`` 经由符号 ``symbol`` 一步可达的 NFA 状态集合。"""
    reached: set[int] = set()
    for state_id in state_ids:
        for charset, target in nfa.states[state_id].transitions:
            if _charset_matches_symbol(charset, symbol):
                reached.add(target)
    return frozenset(reached)


def _select_accept_rule(nfa: NFA, nfa_subset: frozenset[int]) -> LexRule | None:
    """若 NFA 子集包含多个规则终态，按 ``priority`` 最小者裁决。"""
    candidates = [
        nfa.states[state_id].accept_rule
        for state_id in nfa_subset
        if nfa.states[state_id].accept_rule is not None
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda rule: rule.priority)


def subset_construction(nfa: NFA) -> DFA:
    """执行子集法，将 ε-NFA 确定化为 :class:`DFA`。"""
    alphabet, has_other = collect_alphabet(nfa)
    start_subset = epsilon_closure(nfa, (nfa.start,))

    subset_to_id: dict[frozenset[int], int] = {start_subset: 0}
    dfa_states: dict[int, DFAState] = {
        0: DFAState(
            id=0,
            nfa_states=start_subset,
            accept_rule=_select_accept_rule(nfa, start_subset),
        )
    }

    queue: deque[frozenset[int]] = deque([start_subset])

    while queue:
        current_subset = queue.popleft()
        current_id = subset_to_id[current_subset]
        current_state = dfa_states[current_id]

        for symbol in alphabet:
            moved = move(nfa, current_subset, symbol)
            if not moved:
                continue
            target_subset = epsilon_closure(nfa, moved)
            target_id = subset_to_id.get(target_subset)
            if target_id is None:
                target_id = len(subset_to_id)
                subset_to_id[target_subset] = target_id
                dfa_states[target_id] = DFAState(
                    id=target_id,
                    nfa_states=target_subset,
                    accept_rule=_select_accept_rule(nfa, target_subset),
                )
                queue.append(target_subset)
            current_state.transitions[symbol] = target_id

    return DFA(
        start=0,
        states=dfa_states,
        alphabet=alphabet,
        has_other=has_other,
        state_prefix="D",
    )
