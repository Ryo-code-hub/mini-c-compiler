"""端到端验收测试（成员 D）。

分两层验证：
1. **前端到 IR**（只依赖 A/B/C 的模块）：6 个正向示例都能得到 AST + 文本 LLVM IR，
   8 个错误示例都在预期阶段报错——不需要 LLVM 工具链即可回归；
2. **LLVM 后端到可执行**（需要本机 clang/opt）：编译、O2 优化、生成机器码并比对
   程序 stdout。工具链缺失时只跳过这一层，并说明缺什么。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from src import pipeline

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MANIFEST = json.loads((EXAMPLES / "expected.json").read_text(encoding="utf-8"))


def _missing_modules() -> list[str]:
    missing: list[str] = []
    for stage, label in (
        ("lexer", "词法分析器"),
        ("parser", "语法分析器"),
        ("semantics", "语义分析"),
        ("codegen", "LLVM IR 生成"),
    ):
        if not pipeline.has_stage(stage):
            missing.append(label)
    return missing


def _missing_toolchain() -> list[str]:
    missing: list[str] = []
    if pipeline.find_clang() is None:
        missing.append("clang")
    if pipeline.find_opt() is None:
        missing.append("opt")
    return missing


MISSING_MODULES = _missing_modules()
MISSING_TOOLCHAIN = _missing_toolchain()

requires_modules = pytest.mark.skipif(
    bool(MISSING_MODULES),
    reason="需要 A/B/C 模块，当前缺少：" + "、".join(MISSING_MODULES),
)
requires_toolchain = pytest.mark.skipif(
    bool(MISSING_MODULES or MISSING_TOOLCHAIN),
    reason="需要 A/B/C 模块与 LLVM 工具链，当前缺少："
    + "、".join(MISSING_MODULES + MISSING_TOOLCHAIN),
)

PROGRAM_IDS = [item["file"] for item in MANIFEST["programs"]]
ERROR_IDS = [item["file"] for item in MANIFEST["errors"]]


def _lines(text: str) -> list[str]:
    return [
        line.strip()
        for line in (text or "").replace("\r\n", "\n").split("\n")
        if line.strip()
    ]


@requires_modules
@pytest.mark.parametrize("item", MANIFEST["programs"], ids=PROGRAM_IDS)
def test_program_compiles_frontend_to_ir(item, tmp_path) -> None:
    """真实 A/B/C 模块：源码 -> Token -> AST -> 语义检查 -> LLVM IR。"""
    source = (EXAMPLES / item["file"]).read_text(encoding="utf-8")
    stem = Path(item["file"]).stem
    out_dir = tmp_path / stem
    result = pipeline.compile_source(
        source,
        out_dir=out_dir,
        stem=stem,
        do_opt=False,
        do_build=False,
        do_run=False,
        render_formats=("svg",),
    )
    assert result.tokens, "应产出 Token 序列"
    assert result.tokens[-1]["type"] == "EOF"
    assert result.ast.node_type == "Program"
    assert "define i32 @main" in result.ir
    assert (out_dir / "tokens.json").exists()
    assert (out_dir / "ast.json").exists()
    assert (out_dir / f"{stem}.ll").exists()
    assert (out_dir / "report.json").exists()
    # 无 Graphviz 时应由内置 SVG 兜底出图，而不是让编译失败
    assert any(path.suffix == ".svg" for path in result.images.values())


@requires_toolchain
@pytest.mark.parametrize("item", MANIFEST["programs"], ids=PROGRAM_IDS)
def test_program_runs_and_matches_expected_output(item, tmp_path) -> None:
    source = (EXAMPLES / item["file"]).read_text(encoding="utf-8")
    result = pipeline.compile_source(
        source,
        out_dir=tmp_path / Path(item["file"]).stem,
        stem=Path(item["file"]).stem,
        do_opt=True,
        do_build=True,
        do_run=True,
        stdin_text=item["stdin"],
        render_formats=("svg",),
    )
    assert result.exe_path is not None and result.exe_path.exists()
    assert result.ir_opt, "应生成优化后的 IR"
    assert result.run_result is not None
    assert result.run_result["ok"] is True, result.run_result
    assert _lines(result.run_result["stdout"]) == _lines(item["stdout"])


@requires_modules
@pytest.mark.parametrize("item", MANIFEST["errors"], ids=ERROR_IDS)
def test_error_example_fails_at_expected_stage(item, tmp_path) -> None:
    source = (EXAMPLES / item["file"]).read_text(encoding="utf-8")
    if item.get("warning"):
        # 语言约定中「除以常量 0」是告警而非致命错误：编译应继续并带出告警
        result = pipeline.compile_source(
            source,
            out_dir=tmp_path / Path(item["file"]).stem,
            do_opt=False,
            do_build=False,
            render_formats=(),
        )
        assert any(item["warning"] in warning for warning in result.warnings), result.warnings
        return
    with pytest.raises(pipeline.CompileError) as info:
        pipeline.compile_source(
            source,
            out_dir=tmp_path / Path(item["file"]).stem,
            do_opt=False,
            do_build=False,
            render_formats=(),
        )
    exc = info.value
    assert exc.stage == item["stage"], (
        f"{item['file']}: 期望 {item['stage']}，实际 {exc.stage}（{exc.message}）"
    )
    if item["stage"] != "语义分析" or exc.line is not None:
        assert exc.line is None or exc.line > 0


@requires_toolchain
def test_e2e_environment_is_ready() -> None:
    # 能执行到这里说明前置条件齐全；再确认 clang 至少可运行
    if sys.platform == "win32":
        assert pipeline.find_clang() and pipeline.find_clang().endswith(".exe")
