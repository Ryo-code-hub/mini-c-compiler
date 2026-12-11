"""LLVM 后端：AST -> IR -> opt -> 可执行文件。"""

from __future__ import annotations

from ..common.ast_nodes import ASTNode
from .llvm_ir import LLVMIRGenerator, compile_to_ir
from .pipeline import process_ast_file
from .toolchain import (
    ToolchainError,
    build_executable,
    find_tool,
    run_executable,
    run_opt,
)


def generate(ast: ASTNode) -> str:
    """成员 D 的流水线约定入口：AST -> LLVM IR 文本。

    先执行语义分析（回填 ``llvm_name``），再生成 IR；即使上游只调用了
    本函数而没有单独调用 ``src.semantics.check``，也能得到合法 IR。
    """
    ir, _ = compile_to_ir(ast)
    return ir


__all__ = [
    "LLVMIRGenerator",
    "compile_to_ir",
    "generate",
    "process_ast_file",
    "ToolchainError",
    "find_tool",
    "run_opt",
    "build_executable",
    "run_executable",
]
