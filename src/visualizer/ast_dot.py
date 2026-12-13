"""把 AST 节点树转换为 Graphviz DOT 文本。

为什么用“通用适配器”而不是直接 ``isinstance(node, BinaryOp)``？
---------------------------------------------------------------
成员 B 负责 AST 节点类，其字段命名可能随联调微调（例如 ``left/right``
改为 ``lhs/rhs``）。可视化层如果硬编码类名，会频繁破坏。因此这里只依赖
两个约定：

1. 每个节点都能通过 ``node_type`` / ``type`` / ``kind`` 之一取到节点类型名；
2. 节点的子节点要么直接是节点对象，要么是“节点对象列表”。

其余字段（``name``、``op``、``value`` 等）只用于显示标签，取不到就不显示。
这样即使成员 B 改用 ``dataclass``、``dict`` 甚至自定义类，绘图代码都不需要改。

DOT 语法要点
------------
- 节点 id 必须是合法标识符，这里统一用 ``n0``、``n1``……顺序编号，
  保证同一棵树每次生成的 DOT 文本完全一致，方便做快照测试；
- 标签里的双引号、反斜杠、换行需要转义；
- ``tooltip`` 属性在 SVG 中会变成 ``<title>``，鼠标悬停可以看到源码位置。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


# ---------------------------------------------------------------------------
# 读取节点属性的兼容层
# ---------------------------------------------------------------------------

_TYPE_KEYS = ("node_type", "type", "kind")

#: 这些字段的值若是节点，则一定是子节点（按语义顺序优先输出）
_ORDERED_CHILD_FIELDS = (
    "cond",
    "condition",
    "then",
    "then_branch",
    "else",
    "else_branch",
    "init",
    "body",
    "step",
    "expr",
    "value",
    "left",
    "lhs",
    "right",
    "rhs",
    "args",
    "arguments",
)

#: 列表型子节点字段
_LIST_CHILD_FIELDS = (
    "children",
    "stmts",
    "statements",
    "items",
    "list",
)

#: 边标签没有信息量的字段（避免满屏 "children"）
_LABELLESS_FIELDS = {"children", "stmts", "statements", "items", "list"}

#: 不可能是子节点的标量字段，提前跳过，减少无谓的递归
_SCALAR_FIELDS = {
    "line",
    "col",
    "column",
    "pos",
    "offset",
    "index",
    "scope",
    "scope_id",
    "vartype",
    "type_name",
    "token",
}

_DEFAULT_FONT = "Helvetica"


def _attr(node: Any, key: str, default: Any = None) -> Any:
    """同时支持 dict 与普通对象的属性读取。"""
    if isinstance(node, dict):
        return node.get(key, default)
    return getattr(node, key, default)


def _node_type(node: Any) -> str | None:
    """取得 AST 节点类型名；不是节点则返回 None。"""
    for key in _TYPE_KEYS:
        value = _attr(node, key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _is_node(value: Any) -> bool:
    """判断一个值是否像 AST 节点。"""
    return _node_type(value) is not None


def _dot_quote(text: str) -> str:
    """转义 DOT 双引号字符串。"""
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def _truncate(text: str, limit: int = 28) -> str:
    text = str(text).replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _node_summary(node: Any) -> str:
    """给节点标签挑一行最有信息量的摘要。

    优先级：运算符 > 变量/函数名 > 常量值；都取不到就不加第二行。
    """
    for key in ("op", "operator"):
        value = _attr(node, key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            return _truncate(str(value))

    for key in ("name", "identifier", "var"):
        value = _attr(node, key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            return _truncate(str(value))

    value = _attr(node, "value")
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        # ``value`` 也可能是子节点，只有标量才作为摘要显示
        return _truncate(str(value))

    return ""


def _node_style(node_type: str) -> tuple[str, str]:
    """按节点类别返回 (填充色, 边框色)。

    颜色只用于图形本身，与 Web 卡片的样式无关；答辩投影时能一眼区分
    “语句（橙色）/ 表达式（蓝色）/ 容器（绿色）”。
    """
    lowered = node_type.lower()
    if lowered in {"program", "block", "stmtlist", "statementlist", "root"}:
        return "#EDF7ED", "#3F7D3F"
    if "stmt" in lowered or "decl" in lowered:
        return "#FFF3E0", "#C07A1E"
    return "#E8F1FD", "#3D6FB4"


# ---------------------------------------------------------------------------
# 子节点枚举
# ---------------------------------------------------------------------------

def _iter_children(node: Any) -> list[tuple[str, Any]]:
    """返回 ``[(边标签, 子节点), ...]``，保持稳定顺序。

    这里不按对象 id 去重：同一个子树被 ``left`` 与 ``right`` 同时引用时，
    两条边都应画出来（节点本身由 :func:`ast_to_dot` 的 ``drawn`` 保证只画一次）。
    只对“字段”去重，避免 dict 兜底扫描把已经处理过的字段再扫一遍。
    """
    items: list[tuple[str, Any]] = []
    consumed: set[str] = set()

    def add(field: str, child: Any) -> None:
        if not _is_node(child):
            return
        items.append(("" if field in _LABELLESS_FIELDS else field, child))

    # 1) 列表型子节点
    for field in _LIST_CHILD_FIELDS:
        value = _attr(node, field)
        if isinstance(value, (list, tuple)):
            consumed.add(field)
            for child in value:
                add(field, child)
        elif _is_node(value):
            consumed.add(field)
            add(field, value)

    # 2) 语义上固定顺序的单个子节点字段（if/while/二元运算等）
    for field in _ORDERED_CHILD_FIELDS:
        value = _attr(node, field)
        if isinstance(value, (list, tuple)):
            consumed.add(field)
            for child in value:
                add(field, child)
        else:
            consumed.add(field)
            add(field, value)

    # 3) 兜底：节点自身还是 dict 时，扫描其他未知字段，兼容成员 B 的自定义结构
    if isinstance(node, dict):
        for field, value in node.items():
            if field in consumed or field in _SCALAR_FIELDS or field in _TYPE_KEYS:
                continue
            if isinstance(value, (list, tuple)):
                for child in value:
                    add(str(field), child)
            elif isinstance(value, dict):
                add(str(field), value)

    return items


# ---------------------------------------------------------------------------
# 公开选项与主函数
# ---------------------------------------------------------------------------

@dataclass
class AstDotOptions:
    """AST 绘图选项。"""

    title: str = "AST"
    rankdir: str = "TB"           # TB 自上而下，LR 自左向右
    show_location: bool = True    # 是否在 tooltip 中显示行/列
    font: str = _DEFAULT_FONT
    dpi: int = 200                # 写入 DOT 的默认分辨率（PNG 使用）


def ast_to_dot(ast: Any, options: AstDotOptions | None = None) -> str:
    """把 AST 转换为 DOT 文本。

    参数
    ----
    ast:
        AST 根节点，或节点列表（列表会被挂到一个虚拟 ``Root`` 下）。
    options:
        绘图选项，见 :class:`AstDotOptions`。

    返回
    ----
    str
        可直接交给 ``dot`` 命令的 DOT 源码。
    """
    options = options or AstDotOptions()
    font = options.font

    lines: list[str] = [
        "digraph AST {",
        (
            f'  graph [rankdir="{options.rankdir}", bgcolor="white", '
            f'nodesep=0.30, ranksep=0.45, pad=0.25, dpi={options.dpi}, '
            f'fontname="{font}"];'
        ),
        (
            f'  node [shape=box, style="rounded,filled", fontname="{font}", '
            'fontsize=11, penwidth=1.2, margin="0.10,0.05"];'
        ),
        (
            f'  edge [color="#7A8AA0", arrowsize=0.65, fontname="{font}", '
            'fontsize=9, fontcolor="#5A6B80"];'
        ),
        f'  label="{_dot_quote(options.title)}";',
        f'  labelloc="t"; fontsize=16; fontname="{font}";',
    ]

    counter = 0
    #: 已经画过的节点，避免共享子树被重复展开、也避免误传的环导致死递归
    drawn: dict[int, str] = {}

    def visit(node: Any, parent_id: str | None, edge_label: str) -> str:
        nonlocal counter
        identity = id(node)
        if identity in drawn:
            # 共享子树 / 误传的环：复用已有节点，只补一条边，绝不重复展开
            existing = drawn[identity]
            if parent_id is not None and parent_id != existing:
                if edge_label:
                    lines.append(
                        f'  {parent_id} -> {existing} [label="{_dot_quote(edge_label)}"];'
                    )
                else:
                    lines.append(f"  {parent_id} -> {existing};")
            return existing
        node_id = f"n{counter}"
        counter += 1
        drawn[identity] = node_id

        node_type = _node_type(node) or "Node"
        summary = _node_summary(node)
        label = node_type if not summary else f"{node_type}\\n{summary}"
        fill, border = _node_style(node_type)

        attrs = [
            f'label="{_dot_quote(label)}"',
            f'fillcolor="{fill}"',
            f'color="{border}"',
        ]

        if options.show_location:
            line = _attr(node, "line")
            col = _attr(node, "col", _attr(node, "column"))
            if isinstance(line, int):
                where = f"line {line}" if not isinstance(col, int) else f"line {line}, col {col}"
                attrs.append(f'tooltip="{_dot_quote(f"{node_type} @ {where}")}"')
        else:
            # tooltip 里也可以放完整摘要，长名字被截断时悬停可看全
            full = str(_attr(node, "name", "") or "")
            if full and len(full) > 28:
                attrs.append(f'tooltip="{_dot_quote(full)}"')

        lines.append(f"  {node_id} [{', '.join(attrs)}];")

        if parent_id is not None:
            if edge_label:
                lines.append(
                    f'  {parent_id} -> {node_id} [label="{_dot_quote(edge_label)}"];'
                )
            else:
                lines.append(f"  {parent_id} -> {node_id};")

        for field, child in _iter_children(node):
            visit(child, node_id, field)
        return node_id

    nodes: Iterable[Any]
    if isinstance(ast, (list, tuple)):
        nodes = ast
        lines.append('  __root [label="Root", shape=box, fillcolor="#EDF7ED", color="#3F7D3F"];')
        for child in nodes:
            if _is_node(child):
                child_id = visit(child, "__root", "")
                del child_id
    elif _is_node(ast):
        visit(ast, None, "")
    else:
        raise TypeError("ast_to_dot 需要 AST 节点或节点列表，实际收到：" + type(ast).__name__)

    lines.append("}")
    return "\n".join(lines) + "\n"
