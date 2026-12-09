"""把 DFA 状态图转换为 Graphviz DOT 文本。

DFA 数据由成员 A 的生成器导出，格式允许有几种常见写法（``states`` + ``transitions``
列表、``{状态: {字符: 目标}}`` 的嵌套字典、以及 ``dfa`` / ``min_dfa`` 双份数据）。
本模块先用 :func:`normalize_dfa` 统一成内部结构，再绘图，避免上游格式微调时
可视化模块跟着返工。

最小化前后对比
--------------
``rules`` 生成器通常同时给出“子集法得到的 DFA”和“最小化后的 DFA”。
:func:`load_dfa_bundle` 会自动识别这两种数据；若状态带有 ``members``
（被合并的原始状态集合），绘图时会在状态名下方标注，答辩时能直观看到
“哪些状态被合并成了一个等价类”。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# 规范化后的 DFA
# ---------------------------------------------------------------------------

@dataclass
class Dfa:
    """绘图用的最小 DFA 表示。

    Attributes
    ----------
    states:     状态 id 列表（保持输入顺序，保证图形稳定）
    start:      初态 id
    accepts:    终态集合
    edges:      ``[(from, to, [符号标签...]), ...]``，相同起止的边已合并
    labels:     状态显示名（缺省用 id）
    members:    最小化后每个状态包含的原始状态集合
    """

    states: list[str] = field(default_factory=list)
    start: str | None = None
    accepts: set[str] = field(default_factory=set)
    edges: list[tuple[str, str, list[str]]] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    members: dict[str, list[str]] = field(default_factory=dict)


def _state_id(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("id", "name", "state", "index"):
            if key in value:
                return str(value[key])
        return str(id(value))
    return str(value)


def _symbol_list(value: Any) -> list[str]:
    """把 ``on`` / ``chars`` / ``symbols`` 字段统一成字符串列表。"""
    if value is None:
        return ["ε"]
    if isinstance(value, (list, tuple, set)):
        result = [str(item) for item in value]
        return result or ["ε"]
    if isinstance(value, bool):
        return [str(value).lower()]
    return [str(value)]


def _unwrap(raw: Any) -> dict:
    """如果数据被包在 ``{"dfa": {...}}`` 之类的壳里，剥掉外壳。"""
    if not isinstance(raw, dict):
        raise TypeError("DFA 数据必须是 dict（JSON 对象）")
    wrapped_keys = ("dfa", "automaton", "data", "minimized_dfa")
    if "states" not in raw:
        for key in wrapped_keys:
            inner = raw.get(key)
            if isinstance(inner, dict):
                return inner
    return raw


def normalize_dfa(raw: Any) -> Dfa:
    """把上游导出的 DFA 数据统一成 :class:`Dfa`。

    支持的写法（可混用）::

        {"states": [0, 1], "start": 0, "accept": [1],
         "transitions": [{"from": 0, "to": 1, "on": "a"}]}

        {"states": ["A", "B"], "start_state": "A", "accept_states": ["B"],
         "transitions": {"A": {"a": "B"}}}

        {"states": {"A": {"accept": false}, "B": {"accept": true}},
         "start": "A", "transitions": [...]}
    """
    raw = _unwrap(raw)
    if not isinstance(raw, dict):
        raise TypeError("DFA 数据必须是 dict（JSON 对象）")

    states: list[str] = []
    labels: dict[str, str] = {}
    members: dict[str, list[str]] = {}
    accepts: set[str] = set()

    raw_states = raw.get("states")
    if isinstance(raw_states, dict):
        for state_value, info in raw_states.items():
            state = str(state_value)
            states.append(state)
            if isinstance(info, dict):
                label = info.get("label") or info.get("name")
                if label is not None:
                    labels[state] = str(label)
                if info.get("accept") or info.get("accepting") or info.get("final"):
                    accepts.add(state)
                merged = info.get("members") or info.get("states") or info.get("merged")
                if isinstance(merged, (list, tuple, set)):
                    members[state] = [str(item) for item in merged]
    elif isinstance(raw_states, (list, tuple)):
        for item in raw_states:
            state = _state_id(item)
            if state in states:
                continue
            states.append(state)
            if isinstance(item, dict):
                if item.get("label") is not None:
                    labels[state] = str(item["label"])
                if item.get("accept") or item.get("accepting") or item.get("final"):
                    accepts.add(state)
                merged = item.get("members") or item.get("states")
                if isinstance(merged, (list, tuple, set)):
                    members[state] = [str(x) for x in merged]

    # 终态：兼容多种字段名
    for key in ("accept", "accepts", "accepting", "final", "final_states", "accept_states"):
        value = raw.get(key)
        if isinstance(value, (list, tuple, set)):
            accepts.update(str(item) for item in value)
        elif isinstance(value, str):
            accepts.add(value)

    start = raw.get("start", raw.get("start_state", raw.get("initial", raw.get("initial_state"))))
    start = str(start) if start is not None else None

    transitions = raw.get("transitions", raw.get("edges", raw.get("delta", [])))
    edge_accumulator: dict[tuple[str, str], list[str]] = {}

    def add_edge(source: Any, target: Any, symbols: Any) -> None:
        source_id, target_id = str(source), str(target)
        for state in (source_id, target_id):
            if state not in states:
                states.append(state)
        bucket = edge_accumulator.setdefault((source_id, target_id), [])
        for symbol in _symbol_list(symbols):
            if symbol not in bucket:
                bucket.append(symbol)

    if isinstance(transitions, dict):
        for source, outgoing in transitions.items():
            if not isinstance(outgoing, dict):
                continue
            for symbol, target in outgoing.items():
                if isinstance(target, (list, tuple, set)):
                    for one in target:
                        add_edge(source, one, symbol)
                else:
                    add_edge(source, target, symbol)
    elif isinstance(transitions, (list, tuple)):
        for item in transitions:
            if not isinstance(item, dict):
                continue
            source = item.get("from", item.get("source", item.get("state")))
            target = item.get("to", item.get("target", item.get("next")))
            if source is None or target is None:
                continue
            symbols = item.get("symbols", item.get("chars", item.get("on", item.get("symbol"))))
            add_edge(source, target, symbols)

    edges = [(source, target, symbols) for (source, target), symbols in edge_accumulator.items()]

    # 若终态或初态未出现在状态表中（数据不完整），补进去，避免丢点
    if start is None and states:
        start = states[0]
    if start is not None and start not in states:
        states.insert(0, start)
    for state in sorted(accepts):
        if state not in states:
            states.append(state)

    return Dfa(
        states=states,
        start=start,
        accepts=accepts,
        edges=edges,
        labels=labels,
        members=members,
    )


# ---------------------------------------------------------------------------
# 成对数据（最小化前 / 后）
# ---------------------------------------------------------------------------

@dataclass
class DfaBundle:
    """一份规则文件对应的 DFA 数据集合。"""

    before: Dfa | None = None
    after: Dfa | None = None
    raw: dict = field(default_factory=dict)

    def is_empty(self) -> bool:
        return self.before is None and self.after is None


_BEFORE_KEYS = ("before", "dfa", "dfa_before", "before_dfa", "raw_dfa", "subset_dfa")
_AFTER_KEYS = (
    "after",
    "min_dfa",
    "dfa_after",
    "after_dfa",
    "minimized_dfa",
    "dfa_minimized",
    "minimized",
)


def _as_dfa(value: Any) -> Dfa | None:
    if not isinstance(value, dict):
        return None
    try:
        return normalize_dfa(value)
    except (TypeError, ValueError):
        return None


def load_dfa_bundle(path: str | Path) -> DfaBundle:
    """读取 DFA JSON 文件，并识别“最小化前后”两份数据。"""
    path = Path(path)
    with path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    if not isinstance(raw, dict):
        raise TypeError(f"{path} 的顶层必须是 JSON 对象")

    before = None
    after = None

    for key in _BEFORE_KEYS:
        candidate = raw.get(key)
        if isinstance(candidate, dict):
            before = _as_dfa(candidate)
            if before is not None:
                break

    for key in _AFTER_KEYS:
        candidate = raw.get(key)
        if isinstance(candidate, dict):
            after = _as_dfa(candidate)
            if after is not None:
                break

    # 只有一份数据时：如果显式标记 minimized 就当作最小化后，否则当作最小化前
    if before is None and after is None and "states" in raw:
        single = _as_dfa(raw)
        if raw.get("minimized") is True:
            after = single
        else:
            before = single

    return DfaBundle(before=before, after=after, raw=raw)


# ---------------------------------------------------------------------------
# DOT 生成
# ---------------------------------------------------------------------------

def _dot_quote(text: str) -> str:
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def _edge_label(symbols: list[str]) -> str:
    # 符号较多时截断，避免标签把图撑得过大；完整符号仍可在 DOT 里看到
    joined = ", ".join(symbols)
    if len(joined) > 48:
        joined = joined[:45] + "..."
    return joined


def dfa_to_dot(
    dfa: Dfa,
    title: str = "DFA",
    *,
    highlight: set[str] | None = None,
    show_members: bool = True,
    dpi: int = 200,
    font: str = "Helvetica",
) -> str:
    """把 :class:`Dfa` 渲染为 DOT 文本。

    ``highlight`` 中的状态会被标成黄色，可用于答辩时强调某个等价类。
    """
    highlight = highlight or set()

    lines: list[str] = [
        "digraph DFA {",
        (
            f'  graph [rankdir=LR, bgcolor="white", nodesep=0.35, ranksep=0.55, '
            f'pad=0.25, dpi={dpi}, fontname="{font}"];'
        ),
        (
            f'  node [shape=circle, style="filled", fontname="{font}", fontsize=12, '
            'fillcolor="#E8F1FD", color="#3D6FB4", penwidth=1.3, width=0.55, fixedsize=false];'
        ),
        (
            f'  edge [color="#5A6B80", arrowsize=0.65, fontname="{font}", '
            'fontsize=10, fontcolor="#33475B"];'
        ),
        f'  label="{_dot_quote(title)}"; labelloc="t"; fontsize=16;',
    ]

    # 初态用一个指向它的小黑点表示
    if dfa.start is not None:
        lines.append('  __start [shape=point, width=0.12, color="#333333"];')
        lines.append(f'  __start -> "{_dot_quote(dfa.start)}";')

    for state in dfa.states:
        label = dfa.labels.get(state, state)
        if show_members and state in dfa.members and len(dfa.members[state]) > 1:
            label = f"{label}\\n{{{','.join(dfa.members[state])}}}"

        attrs = [f'label="{_dot_quote(label)}"']
        if state in dfa.accepts:
            attrs.extend(["shape=doublecircle", 'fillcolor="#E4F4E4"', 'color="#3F7D3F"'])
        if state in highlight:
            attrs.append('fillcolor="#FFE08A"')

        lines.append(f'  "{_dot_quote(state)}" [{", ".join(attrs)}];')

    for source, target, symbols in dfa.edges:
        lines.append(
            f'  "{_dot_quote(source)}" -> "{_dot_quote(target)}" '
            f'[label="{_dot_quote(_edge_label(symbols))}"];'
        )

    lines.append("}")
    return "\n".join(lines) + "\n"
