"""成员 C 的全流程集成：AST JSON -> 语义分析 -> IR -> 优化 -> 可执行文件。

成员 D 的 CLI 与 Web 页面可以直接调用 ``process_ast_file``，
无需重复拼接 opt/clang 命令。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..common.ast_nodes import ASTNode
from ..semantics.analyzer import SemanticAnalyzer
from .llvm_ir import LLVMIRGenerator
from .toolchain import build_executable, run_executable, run_opt


def process_ast_file(
    ast_json: str | Path,
    out_dir: str | Path = "output",
    optimize: bool = True,
    build: bool = True,
    run: bool = False,
    stdin_text: str = "",
    exe_name: str = "program",
) -> dict[str, Any]:
    """跑完整条后端链路，返回产物路径与运行结果。"""
    source = Path(ast_json)
    data = json.loads(source.read_text(encoding="utf-8"))
    ast = ASTNode.from_dict(data)

    analyzer = SemanticAnalyzer()
    analyzer.analyze(ast)
    ir_text = LLVMIRGenerator().generate(ast)

    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    annotated_ast = output_dir / f"{source.stem}_ast.json"
    annotated_ast.write_text(
        json.dumps(ast.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    raw_ir = output_dir / f"{source.stem}.ll"
    raw_ir.write_text(ir_text, encoding="utf-8")

    result: dict[str, Any] = {
        "ast": annotated_ast,
        "raw_ir": raw_ir,
        "warnings": list(analyzer.warnings),
        "optimized_ir": None,
        "executable": None,
        "returncode": None,
        "stdout": "",
        "stderr": "",
    }

    final_ir = raw_ir
    if optimize:
        final_ir = run_opt(raw_ir, output_dir / f"{source.stem}_opt.ll")
        result["optimized_ir"] = final_ir

    if build:
        executable = build_executable(final_ir, output_dir / f"{exe_name}.exe")
        result["executable"] = executable
        if run:
            returncode, stdout, stderr = run_executable(executable, stdin_text)
            result["returncode"] = returncode
            result["stdout"] = stdout
            result["stderr"] = stderr

    return result
