"""手工构造 mini-C AST 的辅助函数。

成员 B 的真实语法分析器尚未交付时，成员 C 用这些函数编写单元测试，
字段命名与 ``src/common/ast_nodes.py`` 的契约保持一致。
"""

from __future__ import annotations

from src.common.ast_nodes import ASTNode


def program(statements: list[ASTNode], line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("Program", line, col, {"statements": list(statements)})


def block(statements: list[ASTNode], line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("CompoundStmt", line, col, {"statements": list(statements)})


def number(value: int, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("Number", line, col, {"value": value})


def ident(name: str, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("Ident", line, col, {"name": name})


def binary(op: str, left: ASTNode, right: ASTNode, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("BinaryExpr", line, col, {"op": op, "left": left, "right": right})


def rel(op: str, left: ASTNode, right: ASTNode, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("RelExpr", line, col, {"op": op, "left": left, "right": right})


def var_decl(name: str, init: ASTNode | None = None, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("VarDecl", line, col, {"name": name, "init": init})


def assign(name: str, value: ASTNode, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("AssignStmt", line, col, {"name": name, "value": value})


def if_stmt(
    cond: ASTNode,
    then_stmt: ASTNode,
    else_stmt: ASTNode | None = None,
    line: int = 1,
    col: int = 1,
) -> ASTNode:
    return ASTNode(
        "IfStmt",
        line,
        col,
        {"cond": cond, "then_stmt": then_stmt, "else_stmt": else_stmt},
    )


def while_stmt(
    cond: ASTNode, body: ASTNode, line: int = 1, col: int = 1
) -> ASTNode:
    return ASTNode("WhileStmt", line, col, {"cond": cond, "body": body})


def read(name: str, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("ReadStmt", line, col, {"name": name})


def write(value: ASTNode, line: int = 1, col: int = 1) -> ASTNode:
    return ASTNode("WriteStmt", line, col, {"value": value})


def demo_program() -> ASTNode:
    """覆盖声明、赋值、while、read/write 的累加示例：

    int n; int sum; int i;
    read(n);
    sum = 0;
    i = 1;
    while (i <= n) {
        sum = sum + i;
        i = i + 1;
    }
    write(sum);
    """
    return program(
        [
            var_decl("n", line=1, col=1),
            var_decl("sum", line=2, col=1),
            var_decl("i", line=3, col=1),
            read("n", line=4, col=1),
            assign("sum", number(0, line=5, col=7), line=5, col=1),
            assign("i", number(1, line=6, col=5), line=6, col=1),
            while_stmt(
                rel(
                    "<=",
                    ident("i", line=7, col=8),
                    ident("n", line=7, col=13),
                    line=7,
                    col=7,
                ),
                block(
                    [
                        assign(
                            "sum",
                            binary(
                                "+",
                                ident("sum", line=8, col=9),
                                ident("i", line=8, col=15),
                                line=8,
                                col=8,
                            ),
                            line=8,
                            col=1,
                        ),
                        assign(
                            "i",
                            binary(
                                "+",
                                ident("i", line=9, col=5),
                                number(1, line=9, col=9),
                                line=9,
                                col=4,
                            ),
                            line=9,
                            col=1,
                        ),
                    ],
                    line=7,
                    col=17,
                ),
                line=7,
                col=1,
            ),
            write(ident("sum", line=11, col=7), line=11, col=1),
        ],
        line=1,
        col=1,
    )
