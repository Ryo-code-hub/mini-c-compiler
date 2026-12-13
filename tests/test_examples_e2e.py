"""端到端验收测试（成员 D）：真实跑通「源码 -> Token/AST/IR -> 可执行 -> 输出」。

A/B/C 的模块或本机 LLVM 工具链尚未就绪时，整组测试自动 skip，并说明缺什么，
这样在并行开发阶段仓库始终是绿的；联调完成后无需改测试即可生效。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from src import pipeline

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MANIFEST = json.loads((EXAMPLES / "expected.json").read_text(encoding="utf-8"))


def _missing_prerequisites() -> list[str]:
    missing: list[str] = []
    for stage, label in (
        ("lexer", "词法分析器"),
        ("parser", "语法分析器"),
        ("semantics", "语义分析"),
        ("codegen", "LLVM IR 生成"),
    ):
        if not pipeline.has_stage(stage):
            missing.append(label)
    if pipeline.find_clang() is None:
        missing.append("clang")
    if pipeline.find_opt() is None:
        missing.append("opt")
    return missing


MISSING = _missing_prerequisites()

pytestmark = pytest.mark.skipif(
    bool(MISSING),
    reason="端到端测试需要 A/B/C 模块与 LLVM 工具链，当前缺少：" + "、".join(MISSING),
)


def _lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").replace("\r\n", "\n").split("\n") if line.strip()]


@pytest.mark.parametrize("item", MANIFEST["programs"], ids=[item["file"] for item in MANIFEST["programs"]])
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


@pytest.mark.parametrize("item", MANIFEST["errors"], ids=[item["file"] for item in MANIFEST["errors"]])
def test_error_example_fails_at_expected_stage(item, tmp_path) -> None:
    source = (EXAMPLES / item["file"]).read_text(encoding="utf-8")
    with pytest.raises(pipeline.CompileError) as info:
        pipeline.compile_source(
            source,
            out_dir=tmp_path / Path(item["file"]).stem,
            do_opt=False,
            do_build=False,
            render_formats=(),
        )
    exc = info.value
    assert exc.stage == item["stage"], f"{item['file']}: 期望 {item['stage']}，实际 {exc.stage}（{exc.message}）"
    if item["stage"] != "语义分析" or exc.line is not None:
        assert exc.line is None or exc.line > 0


def test_e2e_environment_is_ready() -> None:
    # 能执行到这里说明前置条件齐全；再确认 clang 至少可运行
    if sys.platform == "win32":
        assert pipeline.find_clang() and pipeline.find_clang().endswith(".exe")
