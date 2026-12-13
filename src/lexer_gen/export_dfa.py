"""DFA 结构 JSON 导出器（供成员 D 的 Graphviz 可视化模块渲染）。

导出格式严格对齐 ``docs/接口说明.md`` §5 与 ``src/visualizer/dfa_dot.py``：
- 顶层包含 ``dfa``（子集法产物）、``min_dfa``（最小化产物）和 ``stats`` 统计信息；
- 相同起止状态的多条字符转移边自动合并并压缩连续字符区间（如 ``a-z``、``0-9``），
  防止渲染状态图时边标签过长；
- 最小化状态保留 ``members`` 字段（合并前的原始状态名列表），绘图时直观体现等价类合并。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .dfa import DFA, OTHER_SYMBOL

_SPECIAL_LABELS: dict[str, str] = {
    "\n": r"\n",
    "\t": r"\t",
    "\r": r"\r",
    " ": "SP",
    OTHER_SYMBOL: "OTHER",
}


def compress_symbols(symbols: list[str]) -> list[str]:
    """把指向同一目标状态的字符集合压缩为简洁区间标签列表。

    例如 ``['0','1',...,'9','_','a',...,'z']`` 压缩为 ``['0-9', '_', 'a-z']``。
    """
    specials: list[str] = []
    normals: list[str] = []

    for sym in symbols:
        if sym in _SPECIAL_LABELS:
            specials.append(_SPECIAL_LABELS[sym])
        else:
            normals.append(sym)

    normals.sort(key=ord)
    compressed: list[str] = []

    if normals:
        start = prev = normals[0]

        def flush(lo: str, hi: str) -> None:
            if lo == hi:
                compressed.append(lo)
            elif ord(hi) - ord(lo) == 1:
                compressed.append(lo)
                compressed.append(hi)
            else:
                compressed.append(f"{lo}-{hi}")

        for ch in normals[1:]:
            # 仅对连续数字或连续同大小写字母做区间合并，符号保持独立以免歧义
            same_range_family = (
                (prev.isdigit() and ch.isdigit())
                or (prev.islower() and ch.islower())
                or (prev.isupper() and ch.isupper())
            )
            if same_range_family and ord(ch) == ord(prev) + 1:
                prev = ch
            else:
                flush(start, prev)
                start = prev = ch
        flush(start, prev)

    # 特殊符号去重并保持稳定顺序追加在末尾
    for item in dict.fromkeys(specials):
        compressed.append(item)
    return compressed


def dfa_to_dict(dfa: DFA) -> dict[str, Any]:
    """将单个 :class:`DFA` 序列化为成员 D 可直接读取的字典结构。"""
    states_payload: list[dict[str, Any]] = []
    accept_names: list[str] = []

    for state_id in sorted(dfa.states):
        state = dfa.states[state_id]
        name = dfa.state_name(state_id)
        is_accept = state.accept_rule is not None
        if is_accept:
            accept_names.append(name)

        entry: dict[str, Any] = {
            "id": name,
            "label": f"{name}:{state.accept_rule.name}" if state.accept_rule else name,
            "accept": is_accept,
        }
        if state.accept_rule is not None:
            entry["token"] = state.accept_rule.name
            entry["skip"] = state.accept_rule.skip
        if state.members:
            entry["members"] = list(state.members)
        states_payload.append(entry)

    # 按 (source, target) 聚合转移符号
    grouped_edges: dict[tuple[str, str], list[str]] = {}
    for state_id in sorted(dfa.states):
        source_name = dfa.state_name(state_id)
        for symbol, target_id in dfa.states[state_id].transitions.items():
            target_name = dfa.state_name(target_id)
            grouped_edges.setdefault((source_name, target_name), []).append(symbol)

    transitions_payload: list[dict[str, Any]] = [
        {
            "from": source_name,
            "to": target_name,
            "symbols": compress_symbols(symbols),
        }
        for (source_name, target_name), symbols in grouped_edges.items()
    ]

    return {
        "states": states_payload,
        "start": dfa.state_name(dfa.start),
        "accept": accept_names,
        "transitions": transitions_payload,
    }


def build_dfa_bundle_dict(dfa_before: DFA, dfa_min: DFA) -> dict[str, Any]:
    """构造包含最小化前后双份 DFA 与统计信息的完整导出字典。"""
    return {
        "dfa": dfa_to_dict(dfa_before),
        "min_dfa": dfa_to_dict(dfa_min),
        "stats": {
            "before_states": dfa_before.state_count,
            "after_states": dfa_min.state_count,
            "reduced_states": dfa_before.state_count - dfa_min.state_count,
        },
    }


def export_dfa_bundle(dfa_before: DFA, dfa_min: DFA, output_path: str | Path) -> Path:
    """将最小化前后的 DFA 写入指定 JSON 文件（例如 ``src/generated/mini_c_dfa.json``）。"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_dfa_bundle_dict(dfa_before, dfa_min)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
