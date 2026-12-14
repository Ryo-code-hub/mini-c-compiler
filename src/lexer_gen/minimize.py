"""等价状态法（分区细化）：DFA 状态最小化（成员 A）。

算法步骤
--------
1. **去除不可达状态**：从初态 ``dfa.start`` 做广度优先遍历，丢弃不可达状态。
2. **构造初始等价划分 ``Π0``**（词法分析器关键细节）：
   - 所有非终态放入同一初始分组；
   - **不同词素类别的终态必须分在不同初始分组**（以 ``(rule.name, rule.skip)`` 为键），
     绝不能像单正则课本例题那样把所有终态混在一组，否则会把 ``int``、``IDENT``、
     ``NUMBER`` 的接受态错误合并。
3. **迭代细化 ``Πk -> Π(k+1)``**：
   对当前划分中的每个分组 ``G``，计算组内每个状态 ``s`` 在整个字母表上的转移特征向量：
   ``sig(s) = tuple(目标状态所在分组编号，缺转移记为 -1)``。
   特征向量不同的状态不等价，按特征向量拆分成若干子组。重复迭代，直到整轮划分不再
   发生任何分裂（达到不动点）。
4. **重构最小化 DFA**：
   每个最终等价类合并为一个新状态（初态所在等价类固定编号为 ``0``，状态名前缀 ``M``），
   并把该等价类包含的原始 DFA 状态名列表写入 ``members`` 字段，供 Graphviz 可视化展示
   “哪些状态被合并成了同一个等价类”。
"""

from __future__ import annotations

from collections import deque

from .dfa import DFA, DFAState


def _reachable_states(dfa: DFA) -> list[int]:
    """从 ``dfa.start`` 出发广度优先遍历，返回所有可达状态 ID（有序）。"""
    visited: set[int] = {dfa.start}
    queue: deque[int] = deque([dfa.start])

    while queue:
        current = queue.popleft()
        for target in dfa.states[current].transitions.values():
            if target not in visited and target in dfa.states:
                visited.add(target)
                queue.append(target)

    return sorted(visited)


def _initial_partition(dfa: DFA, reachable: list[int]) -> list[list[int]]:
    """构造初始等价划分：非终态一组，每种不同 Token 类型的终态各自独立一组。"""
    buckets: dict[tuple[str, bool] | None, list[int]] = {}
    for state_id in reachable:
        rule = dfa.states[state_id].accept_rule
        key = None if rule is None else (rule.name, rule.skip)
        buckets.setdefault(key, []).append(state_id)
    return list(buckets.values())


def _build_group_index(partition: list[list[int]]) -> dict[int, int]:
    """构建 ``原状态 ID -> 所属分组编号`` 的快速查找表。"""
    mapping: dict[int, int] = {}
    for group_idx, group in enumerate(partition):
        for state_id in group:
            mapping[state_id] = group_idx
    return mapping


def minimize_dfa(dfa: DFA) -> DFA:
    """使用等价状态划分法对 :class:`DFA` 进行状态最小化。"""
    reachable = _reachable_states(dfa)
    partition = _initial_partition(dfa, reachable)

    # 反复细化等价划分，直至划分数量不再增加（达到不动点）
    while True:
        state_to_group = _build_group_index(partition)
        next_partition: list[list[int]] = []

        for group in partition:
            if len(group) == 1:
                next_partition.append(group)
                continue

            subgroups: dict[tuple[int, ...], list[int]] = {}
            for state_id in group:
                transitions = dfa.states[state_id].transitions
                signature = tuple(
                    state_to_group[transitions[sym]] if sym in transitions else -1
                    for sym in dfa.alphabet
                )
                subgroups.setdefault(signature, []).append(state_id)

            next_partition.extend(subgroups.values())

        if len(next_partition) == len(partition):
            break
        partition = next_partition

    # 确定性排序：包含原初态的等价类排在第 0 位（M0），其余按最小原状态 ID 排序
    ordered_groups = sorted(
        (sorted(group) for group in partition),
        key=lambda grp: (0 if dfa.start in grp else 1, grp[0]),
    )
    state_to_new_id = _build_group_index(ordered_groups)

    min_states: dict[int, DFAState] = {}
    for new_id, group in enumerate(ordered_groups):
        rep_state = dfa.states[group[0]]
        new_transitions: dict[str, int] = {}
        for symbol, old_target in rep_state.transitions.items():
            if old_target in state_to_new_id:
                new_transitions[symbol] = state_to_new_id[old_target]

        merged_nfa_states: set[int] = set()
        for old_id in group:
            merged_nfa_states.update(dfa.states[old_id].nfa_states)

        min_states[new_id] = DFAState(
            id=new_id,
            nfa_states=frozenset(merged_nfa_states),
            transitions=new_transitions,
            accept_rule=rep_state.accept_rule,
            members=tuple(dfa.state_name(old_id) for old_id in group),
        )

    return DFA(
        start=state_to_new_id[dfa.start],
        states=min_states,
        alphabet=dfa.alphabet,
        has_other=dfa.has_other,
        state_prefix="M",
    )
