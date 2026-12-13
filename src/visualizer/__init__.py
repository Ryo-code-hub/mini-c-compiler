"""可视化模块（成员 D）。

职责：把编译器内部数据（AST、DFA）转换成 Graphviz DOT 脚本，
并调用本机 ``dot`` 命令渲染为高清 SVG / PNG，供文档、答辩与 Web 演示使用。

模块划分：

- :mod:`src.visualizer.ast_dot`   AST 节点树 -> DOT
- :mod:`src.visualizer.dfa_dot`   DFA 状态图 -> DOT（最小化前后均支持）
- :mod:`src.visualizer.render`    DOT -> SVG / PNG（封装 Graphviz 命令行）
- :mod:`src.visualizer.svg_fallback` 无 Graphviz 时的纯 Python SVG 兜底渲染

设计原则：输入既可以是 ``dict``（来自 ``output/ast.json``），
也可以是成员 B 定义的 AST 对象；可视化层通过统一的适配函数读取
``node_type`` 与子节点字段，因此不会与成员 B 的类定义强耦合。
"""

from .ast_dot import AstDotOptions, ast_to_dot
from .dfa_dot import Dfa, DfaBundle, dfa_to_dot, load_dfa_bundle, normalize_dfa
from .render import RenderResult, find_dot, render_ast, render_dfa, render_dot
from .svg_fallback import ast_to_svg, dfa_to_svg

__all__ = [
    "AstDotOptions",
    "ast_to_dot",
    "Dfa",
    "DfaBundle",
    "dfa_to_dot",
    "load_dfa_bundle",
    "normalize_dfa",
    "RenderResult",
    "find_dot",
    "render_ast",
    "render_dfa",
    "render_dot",
    "ast_to_svg",
    "dfa_to_svg",
]
