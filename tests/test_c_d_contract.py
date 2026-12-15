"""C 模块与成员 D 流水线/可视化之间的接口契约测试。"""

from __future__ import annotations

from src import pipeline
from src.visualizer.ast_dot import ast_to_dot
from tests.helpers.ast_factory import (
    block,
    demo_program,
    ident,
    if_stmt,
    number,
    program,
    rel,
    var_decl,
    write,
)


def test_pipeline_discovers_semantics_and_codegen() -> None:
    assert pipeline.has_stage("semantics") is True
    assert pipeline.has_stage("codegen") is True


def test_check_ast_returns_symbol_table_and_annotates_ast() -> None:
    ast = demo_program()

    symbols = pipeline.check_ast(ast)

    assert [item["llvm_name"] for item in symbols] == ["n_s1", "sum_s1", "i_s1"]
    assert ast.child_list("statements")[0].fields["llvm_name"] == "n_s1"


def test_generate_ir_via_pipeline_entry() -> None:
    ir = pipeline.generate_ir(demo_program())

    assert "define i32 @main()" in ir
    assert "icmp sle i32" in ir
    assert "br label %while.cond" in ir


def test_astnode_fields_are_attribute_accessible() -> None:
    decl = var_decl("x", number(1))

    assert decl.name == "x"
    assert decl.init is not None
    assert decl.init.value == 1
    assert decl.child("init").value == 1


def test_visualizer_walks_astnode_children() -> None:
    ast = program(
        [
            var_decl("x", number(1)),
            if_stmt(
                rel(">", ident("x"), number(0)),
                block([write(number(1))]),
                block([write(number(0))]),
            ),
        ]
    )
    pipeline.check_ast(ast)

    dot = ast_to_dot(ast)

    assert "IfStmt" in dot
    assert "WriteStmt" in dot
    assert 'label="then"' in dot
    assert 'label="else"' in dot
