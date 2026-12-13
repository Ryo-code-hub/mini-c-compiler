"""AST -> DOT 的单元测试（成员 D）。"""

from __future__ import annotations

import re

import pytest

from src.visualizer import AstDotOptions, ast_to_dot
from tests.conftest import sample_ast


def node_declarations(dot: str) -> list[str]:
    return re.findall(r"^\s+(n\d+) \[", dot, flags=re.MULTILINE)


class Node:
    """模拟成员 B 可能使用的自定义 AST 节点类（非 dict）。"""

    def __init__(self, node_type: str, line: int, col: int, **fields):
        self.node_type = node_type
        self.line = line
        self.col = col
        for key, value in fields.items():
            setattr(self, key, value)


def test_ast_to_dot_contains_nodes_and_edges() -> None:
    dot = ast_to_dot(sample_ast())
    assert dot.startswith("digraph AST {")
    assert "Program" in dot
    assert "VarDecl" in dot
    assert "AssignStmt" in dot
    assert "Number" in dot
    assert "n0 -> n1" in dot
    assert "n0 -> n2" in dot
    assert "n2 -> n3" in dot


def test_ast_to_dot_uses_tooltip_for_location() -> None:
    dot = ast_to_dot(sample_ast())
    assert 'tooltip="Program @ line 1, col 1"' in dot


def test_ast_to_dot_can_hide_location() -> None:
    dot = ast_to_dot(sample_ast(), AstDotOptions(show_location=False))
    assert "tooltip=" not in dot


def test_ast_to_dot_honours_options() -> None:
    dot = ast_to_dot(
        sample_ast(),
        AstDotOptions(title="示例 AST", rankdir="LR", font="SimHei", dpi=150),
    )
    assert 'rankdir="LR"' in dot
    assert 'fontname="SimHei"' in dot
    assert "dpi=150" in dot
    assert 'label="示例 AST"' in dot


def test_ast_to_dot_accepts_object_nodes() -> None:
    tree = Node(
        "Program",
        1,
        1,
        children=[
            Node("VarDecl", 1, 1, name="count"),
            Node(
                "AssignStmt",
                2,
                1,
                name="count",
                value=Node("Number", 2, 9, value=42),
            ),
        ],
    )
    dot = ast_to_dot(tree)
    assert "count" in dot
    assert "42" in dot
    assert len(node_declarations(dot)) == 4


def test_ast_to_dot_accepts_list_root() -> None:
    dot = ast_to_dot([Node("VarDecl", 1, 1, name="a"), Node("VarDecl", 2, 1, name="b")])
    assert "__root" in dot
    assert dot.count("__root ->") == 2


def test_ast_to_dot_deduplicates_shared_subtree() -> None:
    shared = {"node_type": "Number", "value": 1, "line": 1, "col": 1}
    tree = {
        "node_type": "Program",
        "children": [
            {"node_type": "AssignStmt", "left": shared, "right": shared},
        ],
    }
    dot = ast_to_dot(tree)
    # Program + AssignStmt + Number = 3 个节点声明；共享节点只画一次
    assert len(node_declarations(dot)) == 3
    assert dot.count("-> n2") == 2


def test_ast_to_dot_survives_accidental_cycle() -> None:
    tree: dict = {"node_type": "Program", "children": []}
    tree["children"].append(tree)
    dot = ast_to_dot(tree)  # 不应递归爆栈
    assert dot.startswith("digraph AST {")


def test_ast_to_dot_rejects_non_node() -> None:
    with pytest.raises(TypeError):
        ast_to_dot("not an ast")


def test_ast_to_dot_escapes_quotes_in_labels() -> None:
    tree = {"node_type": 'Weird"Name', "line": 1, "col": 1}
    dot = ast_to_dot(tree)
    assert 'Weird\\"Name' in dot
