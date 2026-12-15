"""语义分析单元测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.common.ast_nodes import ASTNode
from src.common.errors import SemanticError
from src.semantics.analyzer import SemanticAnalyzer
from tests.helpers.ast_factory import (
    assign,
    binary,
    block,
    demo_program,
    ident,
    number,
    program,
    read,
    var_decl,
    write,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> ASTNode:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return ASTNode.from_dict(data)


def test_block_scope_assigns_unique_llvm_names() -> None:
    ast = program(
        [
            var_decl("x", number(1), line=1),
            block([var_decl("x", number(2), line=3)], line=2),
            write(ident("x", line=5), line=5),
        ]
    )
    SemanticAnalyzer().analyze(ast)

    outer_decl = ast.child_list("statements")[0]
    inner_decl = ast.child_list("statements")[1].child_list("statements")[0]
    outer_use = ast.child_list("statements")[2].child("value")

    assert outer_decl.fields["llvm_name"] == "x_s1"
    assert inner_decl.fields["llvm_name"] == "x_s2"
    assert outer_use is not None
    assert outer_use.fields["llvm_name"] == "x_s1"


def test_duplicate_declaration_in_same_scope() -> None:
    with pytest.raises(SemanticError, match="重复声明"):
        SemanticAnalyzer().analyze(load_fixture("ast_duplicate.json"))


def test_use_of_undeclared_variable() -> None:
    with pytest.raises(SemanticError, match="未声明"):
        SemanticAnalyzer().analyze(load_fixture("ast_undeclared.json"))


def test_assign_to_undeclared_variable() -> None:
    ast = program([assign("y", number(1), line=1, col=1)])
    with pytest.raises(SemanticError, match="未声明"):
        SemanticAnalyzer().analyze(ast)


def test_read_of_undeclared_variable() -> None:
    ast = program([read("y", line=1, col=1)])
    with pytest.raises(SemanticError, match="未声明"):
        SemanticAnalyzer().analyze(ast)


def test_division_by_constant_zero_is_warning() -> None:
    analyzer = SemanticAnalyzer()
    analyzer.analyze(load_fixture("ast_divzero.json"))

    assert len(analyzer.warnings) == 1
    assert "除以常量 0" in analyzer.warnings[0]


def test_demo_program_annotations() -> None:
    ast = demo_program()
    analyzer = SemanticAnalyzer()
    analyzer.analyze(ast)

    statements = ast.child_list("statements")
    assert statements[0].fields["llvm_name"] == "n_s1"
    assert statements[1].fields["llvm_name"] == "sum_s1"
    assert statements[2].fields["llvm_name"] == "i_s1"
    assert analyzer.warnings == []


def test_ast_dict_round_trip() -> None:
    ast = demo_program()
    restored = ASTNode.from_dict(ast.to_dict())
    assert restored.to_dict() == ast.to_dict()


def test_root_must_be_program() -> None:
    with pytest.raises(SemanticError, match="Program"):
        SemanticAnalyzer().analyze(var_decl("x"))
