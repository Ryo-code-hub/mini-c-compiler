"""内置 SVG 兜底渲染器测试（成员 D）。

没装 Graphviz 时，Web 演示与文档配图仍需要“一图胜千言”。这里验证兜底
SVG 的结构、文本转义与 DFA 符号布局。
"""

from __future__ import annotations

from src.visualizer.svg_fallback import ast_to_svg, dfa_to_svg
from src.visualizer.ast_dot import AstDotOptions
from src.visualizer.dfa_dot import Dfa
from tests.conftest import sample_ast


def test_ast_svg_contains_title_and_nodes() -> None:
    svg = ast_to_svg(sample_ast(), AstDotOptions(title="表达式 AST"))
    assert svg.startswith("<svg")
    assert 'width="' in svg and 'height="' in svg
    assert "表达式 AST" in svg
    assert "Program" in svg
    assert 'marker-end="url(#arrow)"' in svg


def test_ast_svg_escapes_markup() -> None:
    ast = {"node_type": "NUMBER", "value": "<42&>", "line": 2, "col": 9}
    svg = ast_to_svg(ast)
    assert "&lt;42&amp;&gt;" in svg
    assert "<42&>" not in svg


def test_ast_svg_tooltip_has_location() -> None:
    ast = {"node_type": "IDENT", "name": "count", "line": 3, "col": 5}
    svg = ast_to_svg(ast, AstDotOptions(show_location=True))
    assert "line 3" in svg
    assert "col 5" in svg

    hidden = ast_to_svg(ast, AstDotOptions(show_location=False))
    assert "line 3" not in hidden


def test_ast_svg_accepts_list_root_and_rejects_other_values() -> None:
    svg = ast_to_svg([sample_ast()])
    assert "Root" in svg
    assert "Program" in svg

    try:
        ast_to_svg(object())
    except TypeError:
        pass
    else:  # pragma: no cover - 防御性断言
        raise AssertionError("非 AST 输入应当抛 TypeError")


def test_ast_svg_shared_subtree_is_drawn_once() -> None:
    shared = {"node_type": "IDENT", "name": "x", "line": 1, "col": 1}
    ast = {
        "node_type": "Add",
        "line": 1,
        "col": 1,
        "left": shared,
        "right": shared,
    }
    svg = ast_to_svg(ast)
    # 根节点 + 唯一一次的共享子树
    assert svg.count(">IDENT<") == 1
    assert svg.count(">Add<") == 1


def test_dfa_svg_draws_start_accept_and_edges() -> None:
    dfa = Dfa(
        states=["s0", "s1"],
        start="s0",
        accepts={"s1"},
        edges=[("s0", "s1", ["a"]), ("s1", "s1", ["b", "c"])],
    )
    svg = dfa_to_svg(dfa, title="最小化 DFA", highlight={"s1"})
    assert "最小化 DFA" in svg
    assert 'stroke="#4a5a70"' in svg  # 初态箭头
    assert "s0" in svg and "s1" in svg
    assert ">a<" in svg
    assert ">b, c<" in svg
    assert "#FFE08A" in svg  # 高亮


def test_dfa_svg_escapes_title() -> None:
    dfa = Dfa(states=["A"], start="A", accepts=set(), edges=[])
    svg = dfa_to_svg(dfa, title="<DFA & co>")
    assert "&lt;DFA &amp; co&gt;" in svg
