"""工具链端到端测试：opt -O2 + clang + 运行。

本机没有安装 LLVM 时整组用例自动跳过，不会把缺工具误判成代码缺陷。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.codegen.pipeline import process_ast_file
from src.codegen.toolchain import find_tool

FIXTURES = Path(__file__).parent / "fixtures"

pytestmark = pytest.mark.skipif(
    find_tool("clang") is None,
    reason="本机未安装 LLVM（clang）",
)


def test_demo_program_optimize_build_and_run(tmp_path) -> None:
    result = process_ast_file(
        FIXTURES / "ast_demo.json",
        out_dir=tmp_path,
        optimize=True,
        build=True,
        run=True,
        stdin_text="5\n",
    )

    assert Path(result["ast"]).is_file()
    assert Path(result["raw_ir"]).is_file()
    assert Path(result["optimized_ir"]).is_file()
    assert Path(result["executable"]).is_file()
    assert result["returncode"] == 0
    assert result["stdout"].strip() == "15"
    assert result["warnings"] == []
