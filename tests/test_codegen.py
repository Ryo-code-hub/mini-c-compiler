"""LLVM IR 生成单元测试。"""

from __future__ import annotations

import subprocess

import pytest

from src.codegen.llvm_ir import LLVMIRGenerator, compile_to_ir
from src.codegen.toolchain import find_tool
from src.common.errors import CodegenError
from tests.helpers.ast_factory import (
    binary,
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


def test_demo_ir_contains_expected_structure() -> None:
    ir, warnings = compile_to_ir(demo_program())

    assert warnings == []
    assert "define i32 @main()" in ir
    assert "declare i32 @printf(ptr, ...)" in ir
    assert "declare i32 @scanf(ptr, ...)" in ir
    assert "%n_s1 = alloca i32" in ir
    assert "call i32 (ptr, ...) @scanf" in ir
    assert "call i32 (ptr, ...) @printf" in ir
    assert "icmp ne i32" in ir
    assert "icmp sle i32" in ir
    assert "zext i1" in ir
    assert "br label %while.cond" in ir
    assert "while.end" in ir


def test_arithmetic_and_relation_opcodes() -> None:
    ast = program(
        [
            var_decl(
                "a",
                binary(
                    "/",
                    binary(
                        "*",
                        binary("+", number(1), number(2)),
                        number(3),
                    ),
                    number(4),
                ),
            ),
            var_decl("b", rel(">=", ident("a"), number(0))),
        ]
    )
    ir, _ = compile_to_ir(ast)

    assert "add i32" in ir
    assert "mul i32" in ir
    assert "sdiv i32" in ir
    assert "icmp sge i32" in ir


def test_if_else_labels() -> None:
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
    ir, _ = compile_to_ir(ast)

    assert "then" in ir
    assert "else" in ir
    assert "endif" in ir
    assert ir.count("br i1") == 1


def test_generate_requires_semantic_annotation() -> None:
    with pytest.raises(CodegenError, match="llvm_name"):
        LLVMIRGenerator().generate(program([var_decl("x")]))


@pytest.mark.skipif(find_tool("clang") is None, reason="本机未安装 clang")
def test_generated_ir_is_accepted_by_llvm(tmp_path) -> None:
    ir, _ = compile_to_ir(demo_program())
    source = tmp_path / "demo.ll"
    source.write_text(ir, encoding="utf-8")

    clang = find_tool("clang")
    assert clang is not None
    completed = subprocess.run(
        [clang, "-c", str(source), "-o", str(tmp_path / "demo.obj")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert completed.returncode == 0, completed.stderr
