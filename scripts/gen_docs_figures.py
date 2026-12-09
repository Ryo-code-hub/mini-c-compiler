"""生成 docs/figures 下的示例配图（成员 D）。

为什么单独留脚本？
------------------
《程序设计文档》需要 AST / DFA 配图。团队机器不一定装了 Graphviz，因此这里
直接用内置 SVG 渲染器生成 SVG（矢量图，Word/PDF 里放大不糊）。装了 Graphviz
的同学可以把 ``render_ast`` 换成 dot 版本重新导出 PNG。

用法::

    python scripts/gen_docs_figures.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.visualizer import AstDotOptions, Dfa, ast_to_svg, dfa_to_svg  # noqa: E402

FIGURES = ROOT / "docs" / "figures"


def demo_ast() -> dict:
    """一段覆盖声明 / 赋值 / while / if-else / write 的示例 AST。"""
    number = lambda value, line, col: {"node_type": "NUMBER", "value": str(value), "line": line, "col": col}
    ident = lambda name, line, col: {"node_type": "IDENT", "name": name, "line": line, "col": col}
    return {
        "node_type": "Program",
        "line": 1,
        "col": 1,
        "children": [
            {
                "node_type": "VarDecl",
                "name": "i",
                "line": 1,
                "col": 1,
                "children": [number(0, 1, 9)],
            },
            {
                "node_type": "WhileStmt",
                "line": 2,
                "col": 1,
                "cond": {
                    "node_type": "RelExpr",
                    "op": "<",
                    "line": 2,
                    "col": 8,
                    "left": ident("i", 2, 8),
                    "right": number(10, 2, 12),
                },
                "body": {
                    "node_type": "CompoundStmt",
                    "line": 2,
                    "col": 15,
                    "children": [
                        {
                            "node_type": "WriteStmt",
                            "line": 3,
                            "col": 3,
                            "children": [ident("i", 3, 9)],
                        },
                        {
                            "node_type": "AssignStmt",
                            "name": "i",
                            "line": 4,
                            "col": 3,
                            "children": [
                                {
                                    "node_type": "AddExpr",
                                    "op": "+",
                                    "line": 4,
                                    "col": 7,
                                    "left": ident("i", 4, 7),
                                    "right": number(1, 4, 11),
                                }
                            ],
                        },
                    ],
                },
            },
            {
                "node_type": "IfStmt",
                "line": 6,
                "col": 1,
                "cond": {
                    "node_type": "RelExpr",
                    "op": "!=",
                    "line": 6,
                    "col": 5,
                    "left": ident("i", 6, 5),
                    "right": number(0, 6, 9),
                },
                "then": {
                    "node_type": "WriteStmt",
                    "line": 7,
                    "col": 3,
                    "children": [ident("i", 7, 9)],
                },
            },
        ],
    }


def demo_dfa() -> Dfa:
    """mini-C 词法的简化 DFA 示意（关键字 / 标识符 / 数字）。"""
    return Dfa(
        states=["S0", "S1", "S2", "S3", "S4"],
        start="S0",
        accepts={"S1", "S2", "S3", "S4"},
        edges=[
            ("S0", "S0", ["空白", "\\n", "\\t"]),
            ("S0", "S1", ["int", "if", "else", "while", "read", "write"]),
            ("S0", "S2", ["letter", "_"]),
            ("S2", "S2", ["letter", "digit", "_"]),
            ("S0", "S3", ["digit"]),
            ("S3", "S3", ["digit"]),
            ("S0", "S4", ["+", "-", "*", "/", "=", ";", "(", ")", "{", "}"]),
        ],
        members={
            "S1": ["int", "if", "else", "while", "read", "write"],
            "S2": ["IDENT"],
            "S3": ["NUMBER"],
            "S4": ["运算符 / 界符"],
        },
    )


def main() -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    (FIGURES / "ast_example.svg").write_text(
        ast_to_svg(demo_ast(), AstDotOptions(title="mini-C AST 示例（覆盖五类语句）", dpi=200)),
        encoding="utf-8",
    )
    (FIGURES / "dfa_example.svg").write_text(
        dfa_to_svg(demo_dfa(), "mini-C 词法 DFA 示意（简化）", show_members=True),
        encoding="utf-8",
    )
    print(f"已生成：{FIGURES / 'ast_example.svg'}")
    print(f"已生成：{FIGURES / 'dfa_example.svg'}")


if __name__ == "__main__":
    main()
