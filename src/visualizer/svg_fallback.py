"""Graphviz 不可用时的纯 Python SVG 兜底渲染（成员 D）。

为什么需要兜底？
----------------
课程要求用 **Graphviz** 导出高清图，``render.py`` 的主路径就是调用本机
``dot``。但答辩机器 / 同学电脑不一定装了 Graphviz；如果此时页面只能看到
一段 DOT 源码，演示效果会很差。这里用标准库直接生成一个“够用”的 SVG：

- AST：分层树布局（先算子树宽度，再自顶向下摆放），圆角矩形 + 折线；
- DFA：圆周布局，初态箭头、终态双圈、转移标签。

它**不是** Graphviz 的替代品（没有交叉最小化、没有复杂图形），只是让
“没装 Graphviz”的环境也能看到结构；安装了 ``dot`` 时永远不会走这里。
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass, field
from typing import Any

from .ast_dot import (
    AstDotOptions,
    _attr,
    _iter_children,
    _node_style,
    _node_summary,
    _node_type,
)
from .dfa_dot import Dfa

_FONT = "'Segoe UI', 'Microsoft YaHei', Helvetica, Arial, sans-serif"
_NODE_H = 46
_ROW_GAP = 78
_SIBLING_GAP = 26
_MARGIN = 28


def _escape(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _text_width(text: str, font_size: float = 11) -> float:
    """粗略估算文本宽度：中文按 2 个字符宽计算。"""
    units = sum(2 if ord(char) > 127 else 1 for char in text)
    return units * font_size * 0.58


# ---------------------------------------------------------------------------
# AST
# ---------------------------------------------------------------------------

@dataclass
class _Box:
    node: Any
    label_lines: list[str]
    width: float
    height: float
    children: list["_Box"] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    subtree_width: float = 0.0
    tooltip: str = ""


def _make_box(node: Any, options: AstDotOptions, seen: set[int]) -> _Box | None:
    identity = id(node)
    if identity in seen:  # 共享子树 / 环：兜底渲染只画第一次出现
        return None
    seen.add(identity)

    node_type = _node_type(node) or "Node"
    summary = _node_summary(node)
    lines = [node_type] + ([summary] if summary else [])
    width = max(
        76.0,
        max(_text_width(line) for line in lines) + 26,
    )
    height = 44.0 if summary else 34.0

    tooltip = ""
    if options.show_location:
        line = _attr(node, "line")
        col = _attr(node, "col", _attr(node, "column"))
        if isinstance(line, int):
            tooltip = f"{node_type} @ line {line}" + (
                f", col {col}" if isinstance(col, int) else ""
            )

    box = _Box(node=node, label_lines=lines, width=width, height=height, tooltip=tooltip)
    for _label, child in _iter_children(node):
        child_box = _make_box(child, options, seen)
        if child_box is not None:
            box.children.append(child_box)
    return box


def _layout_sizes(box: _Box) -> float:
    if not box.children:
        box.subtree_width = box.width
        return box.subtree_width
    total = sum(_layout_sizes(child) for child in box.children) + _SIBLING_GAP * (len(box.children) - 1)
    box.subtree_width = max(box.width, total)
    return box.subtree_width


def _place(box: _Box, left: float, depth: int) -> None:
    box.y = _MARGIN + 40 + depth * _ROW_GAP + box.height / 2
    if not box.children:
        box.x = left + box.width / 2
        return
    cursor = left + (box.subtree_width - (
        sum(child.subtree_width for child in box.children) + _SIBLING_GAP * (len(box.children) - 1)
    )) / 2
    centers: list[float] = []
    for child in box.children:
        _place(child, cursor, depth + 1)
        centers.append(child.x)
        cursor += child.subtree_width + _SIBLING_GAP
    box.x = (centers[0] + centers[-1]) / 2


def _render_box_svg(box: _Box, parts: list[str], depth: int = 0) -> None:
    fill, border = _node_style(_node_type(box.node) or "Node")
    x = box.x - box.width / 2
    y = box.y - box.height / 2
    tooltip = f"<title>{_escape(box.tooltip)}</title>" if box.tooltip else ""
    parts.append(
        f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{box.width:.1f}" height="{box.height:.1f}" '
        f'rx="7" ry="7" fill="{fill}" stroke="{border}" stroke-width="1.4">{tooltip}</rect>'
    )
    line_height = 14
    start_y = box.y - (len(box.label_lines) - 1) * line_height / 2 + 4
    for index, line in enumerate(box.label_lines):
        weight = "600" if index == 0 else "400"
        size = 11.5 if index == 0 else 10
        parts.append(
            f'<text x="{box.x:.1f}" y="{start_y + index * line_height:.1f}" text-anchor="middle" '
            f'font-family="{_FONT}" font-size="{size}" font-weight="{weight}" fill="#20303f">'
            f"{_escape(line)}</text>"
        )
    parts.append("</g>")

    for child in box.children:
        x1, y1 = box.x, box.y + box.height / 2
        x2, y2 = child.x, child.y - child.height / 2
        mid = (y1 + y2) / 2
        parts.append(
            f'<path d="M {x1:.1f} {y1:.1f} C {x1:.1f} {mid:.1f}, {x2:.1f} {mid:.1f}, {x2:.1f} {y2:.1f}" '
            'fill="none" stroke="#8a99ad" stroke-width="1.3" marker-end="url(#arrow)"/>'
        )
        _render_box_svg(child, parts, depth + 1)


def ast_to_svg(ast: Any, options: AstDotOptions | None = None) -> str:
    """把 AST 渲染成 SVG 字符串（兜底渲染器）。"""
    options = options or AstDotOptions()
    if isinstance(ast, (list, tuple)):
        root_node = {"node_type": "Root", "children": [node for node in ast if _node_type(node)]}
    elif _node_type(ast) is not None:
        root_node = ast
    else:
        raise TypeError("ast_to_svg 需要 AST 节点或节点列表，实际收到：" + type(ast).__name__)

    box = _make_box(root_node, options, set())
    assert box is not None
    width = _layout_sizes(box) + _MARGIN * 2
    # 计算最大深度，决定画布高度
    max_depth = 0

    def depth_of(item: _Box, depth: int = 0) -> None:
        nonlocal max_depth
        max_depth = max(max_depth, depth)
        for child in item.children:
            depth_of(child, depth + 1)

    depth_of(box)
    height = _MARGIN * 2 + 40 + (max_depth + 1) * _ROW_GAP + 20
    _place(box, _MARGIN, 0)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="0 0 {width:.0f} {height:.0f}">',
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 0 L 10 5 L 0 10 z" fill="#8a99ad"/></marker>',
        "</defs>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{width / 2:.0f}" y="26" text-anchor="middle" font-family="{_FONT}" '
        f'font-size="15" font-weight="600" fill="#25313f">{_escape(options.title)}</text>',
    ]
    _render_box_svg(box, parts)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# DFA
# ---------------------------------------------------------------------------

def _edge_path(x1: float, y1: float, x2: float, y2: float, radius: float, bend: float) -> tuple[str, float, float]:
    """返回 (path d, 标签 x, 标签 y)；bend 为垂直方向偏移。"""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    start_x, start_y = x1 + ux * radius, y1 + uy * radius
    end_x, end_y = x2 - ux * radius, y2 - uy * radius
    cx, cy = (start_x + end_x) / 2 + nx * bend, (start_y + end_y) / 2 + ny * bend
    return (
        f"M {start_x:.1f} {start_y:.1f} Q {cx:.1f} {cy:.1f} {end_x:.1f} {end_y:.1f}",
        cx,
        cy,
    )


def dfa_to_svg(
    dfa: Dfa,
    title: str = "DFA",
    *,
    highlight: set[str] | None = None,
    show_members: bool = False,
) -> str:
    """把 DFA 渲染成 SVG 字符串（兜底渲染器，圆周布局）。"""
    states = list(dfa.states)
    if not states:
        states = ["(empty)"]
    count = len(states)
    radius = max(120.0, min(340.0, count * 48.0 / math.pi))
    center_x = radius + 120
    center_y = radius + 110
    width = 2 * (radius + 120)
    height = 2 * radius + 190

    positions: dict[str, tuple[float, float]] = {}
    for index, state in enumerate(states):
        angle = -math.pi / 2 + 2 * math.pi * index / count
        positions[state] = (
            center_x + radius * math.cos(angle),
            center_y + radius * math.sin(angle),
        )

    highlight = highlight or set()
    node_radius = 21.0
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="0 0 {width:.0f} {height:.0f}">',
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 0 L 10 5 L 0 10 z" fill="#7a8aa0"/></marker>',
        "</defs>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{width / 2:.0f}" y="30" text-anchor="middle" font-family="{_FONT}" '
        f'font-size="15" font-weight="600" fill="#25313f">{_escape(title)}</text>',
    ]

    # 初态箭头
    if dfa.start in positions:
        sx, sy = positions[dfa.start]
        parts.append(
            f'<path d="M {sx - node_radius - 46:.1f} {sy:.1f} L {sx - node_radius - 6:.1f} {sy:.1f}" '
            'stroke="#4a5a70" stroke-width="2" marker-end="url(#arrow)"/>'
        )
        parts.append(
            f'<text x="{sx - node_radius - 52:.1f}" y="{sy - 8:.1f}" text-anchor="end" '
            f'font-family="{_FONT}" font-size="10" fill="#4a5a70">start</text>'
        )

    for index, (source, target, symbols) in enumerate(dfa.edges):
        if source not in positions or target not in positions:
            continue
        x1, y1 = positions[source]
        label = ", ".join(str(symbol) for symbol in symbols)
        if source == target:
            parts.append(
                f'<path d="M {x1 - 9:.1f} {y1 - node_radius:.1f} '
                f'C {x1 - 52:.1f} {y1 - node_radius - 62:.1f}, {x1 + 52:.1f} {y1 - node_radius - 62:.1f}, '
                f'{x1 + 9:.1f} {y1 - node_radius:.1f}" fill="none" stroke="#7a8aa0" '
                'stroke-width="1.4" marker-end="url(#arrow)"/>'
            )
            parts.append(
                f'<text x="{x1:.1f}" y="{y1 - node_radius - 58:.1f}" text-anchor="middle" '
                f'font-family="{_FONT}" font-size="10.5" fill="#40506a">{_escape(label)}</text>'
            )
            continue
        x2, y2 = positions[target]
        bend = 18.0 if index % 2 == 0 else -18.0
        path, label_x, label_y = _edge_path(x1, y1, x2, y2, node_radius, bend)
        parts.append(f'<path d="{path}" fill="none" stroke="#7a8aa0" stroke-width="1.4" marker-end="url(#arrow)"/>')
        parts.append(
            f'<text x="{label_x:.1f}" y="{label_y - 4:.1f}" text-anchor="middle" '
            f'font-family="{_FONT}" font-size="10.5" fill="#40506a">{_escape(label)}</text>'
        )

    for state in states:
        x, y = positions[state]
        accept = state in dfa.accepts
        fill = "#FFE08A" if state in highlight else "#EAF2FB"
        parts.append(
            f'<g><circle cx="{x:.1f}" cy="{y:.1f}" r="{node_radius}" fill="{fill}" '
            f'stroke="#3d6fb4" stroke-width="1.6"/>'
        )
        if accept:
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{node_radius - 4:.1f}" fill="none" '
                'stroke="#3d6fb4" stroke-width="1.4"/>'
            )
        parts.append(
            f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle" font-family="{_FONT}" '
            f'font-size="11" fill="#20303f">{_escape(state)}</text></g>'
        )
        if show_members and dfa.members.get(state):
            parts.append(
                f'<text x="{x:.1f}" y="{y + node_radius + 14:.1f}" text-anchor="middle" '
                f'font-family="{_FONT}" font-size="9" fill="#7a8aa0">'
                f"{_escape(','.join(dfa.members[state]))}</text>"
            )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"
