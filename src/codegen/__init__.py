"""LLVM 后端：AST -> IR -> opt -> 可执行文件。"""

from .llvm_ir import LLVMIRGenerator, compile_to_ir
from .pipeline import process_ast_file
from .toolchain import (
    ToolchainError,
    build_executable,
    find_tool,
    run_executable,
    run_opt,
)

__all__ = [
    "LLVMIRGenerator",
    "compile_to_ir",
    "process_ast_file",
    "ToolchainError",
    "find_tool",
    "run_opt",
    "build_executable",
    "run_executable",
]
