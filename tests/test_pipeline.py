"""流水线集成测试（成员 D）：用契约替身验证编排、落盘与错误转换。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src import pipeline
from tests.conftest import FakeCompileError, install_fake_compiler, sample_tokens


# ---------------------------------------------------------------------------
# 正常路径：五份契约产物
# ---------------------------------------------------------------------------

def test_compile_writes_contract_artifacts(fake_compiler, tmp_path) -> None:
    out = tmp_path / "demo"
    result = pipeline.compile_source(
        "int n;\nn = 3;",
        out_dir=out,
        stem="demo",
        do_opt=False,
        do_build=False,
    )

    assert (out / "source.minic").read_text(encoding="utf-8") == "int n;\nn = 3;"
    tokens = json.loads((out / "tokens.json").read_text(encoding="utf-8"))
    assert tokens[-1]["type"] == "EOF"
    assert tokens[-1]["value"] == "$"
    assert len(tokens) == len(sample_tokens()) + 1

    ast = json.loads((out / "ast.json").read_text(encoding="utf-8"))
    assert ast["node_type"] == "Program"

    assert result.ir == (out / "demo.ll").read_text(encoding="utf-8")
    assert "define i32 @main" in result.ir

    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    for stage in ("lex", "parse", "semantics", "codegen"):
        assert report["stages"][stage]["ok"] is True
    assert "tokens" in report["artifacts"]
    assert "ast" in report["artifacts"]
    assert "ir" in report["artifacts"]


def test_compile_without_graphviz_still_succeeds(fake_compiler, monkeypatch, tmp_path) -> None:
    from src.visualizer import render

    monkeypatch.setattr(render, "find_dot", lambda: None)
    result = pipeline.compile_source(
        "int n;", out_dir=tmp_path / "g", do_opt=False, do_build=False
    )
    # 没有 Graphviz 时退回内置 SVG 渲染，仍应产出可看的 AST 图
    assert "ast_svg" in result.images
    assert result.images["ast_svg"].exists()
    assert any("内置" in warning for warning in result.warnings)


def test_compile_renders_dfa_when_export_exists(fake_compiler, tmp_path) -> None:
    out = tmp_path / "with-dfa"
    out.mkdir()
    (out / "dfa.json").write_text(
        json.dumps(
            {
                "dfa": {
                    "states": ["A", "B"],
                    "start": "A",
                    "accept": ["B"],
                    "transitions": {"A": {"a": "B"}},
                },
                "min_dfa": {
                    "states": ["M"],
                    "start": "M",
                    "accept": ["M"],
                    "transitions": {"M": {"a": "M"}},
                },
            }
        ),
        encoding="utf-8",
    )
    result = pipeline.compile_source(
        "int n;", out_dir=out, do_opt=False, do_build=False, render_formats=()
    )
    assert "dfa_before_dot" in result.images
    assert "dfa_min_dot" in result.images


# ---------------------------------------------------------------------------
# 错误路径：统一错误对象带行列号
# ---------------------------------------------------------------------------

def test_missing_modules_raise_not_ready(monkeypatch, tmp_path) -> None:
    # Isolate module discovery; the real parser may be installed.
    import_module = pipeline._import_module
    def without_parser(name):
        if name == "src.generated.mini_c_parser":
            return None, "parser unavailable in this test"
        return import_module(name)
    monkeypatch.setattr(pipeline, "_import_module", without_parser)
    with pytest.raises(pipeline.CompilerNotReady) as info:
        pipeline.compile_source("int n;", out_dir=tmp_path / "x", do_opt=False, do_build=False)
    assert info.value.stage == "语法分析"
    assert "尚未找到" in info.value.message


def test_semantic_error_keeps_line_and_column(monkeypatch, tmp_path) -> None:
    def broken_check(ast):
        raise FakeCompileError("变量 x 未声明", 3, 5)

    install_fake_compiler(monkeypatch, semantics=broken_check)
    with pytest.raises(pipeline.CompileError) as info:
        pipeline.compile_source("x = 1;", out_dir=tmp_path / "err", do_opt=False, do_build=False)

    exc = info.value
    assert exc.stage == "语义分析"
    assert exc.line == 3 and exc.col == 5
    assert "第 3 行" in exc.format()
    # 错误发生前的产物仍然落盘，便于定位问题
    assert (tmp_path / "err" / "tokens.json").exists()
    assert (tmp_path / "err" / "ast.json").exists()


def test_lexical_error_is_wrapped(monkeypatch, tmp_path) -> None:
    def broken_lexer(source):
        raise FakeCompileError("非法字符 @", 1, 7)

    install_fake_compiler(monkeypatch, lexer=broken_lexer)
    with pytest.raises(pipeline.CompileError) as info:
        pipeline.compile_source("@", out_dir=tmp_path / "l", do_opt=False, do_build=False)
    assert info.value.stage == "词法分析"
    assert info.value.line == 1 and info.value.col == 7


# ---------------------------------------------------------------------------
# 序列化辅助
# ---------------------------------------------------------------------------

def test_normalize_tokens_appends_eof_once() -> None:
    raw = sample_tokens()
    tokens = pipeline.normalize_tokens(raw)
    assert tokens[-1]["type"] == "EOF"

    with_eof = pipeline.normalize_tokens(
        raw + [{"type": "EOF", "value": "$", "line": 3, "col": 1}]
    )
    assert [item["type"] for item in with_eof].count("EOF") == 1


def test_normalize_tokens_accepts_dicts() -> None:
    tokens = pipeline.normalize_tokens([{"type": "INT", "value": "int", "line": 1, "col": 1}])
    assert tokens[0] == {"type": "INT", "value": "int", "line": 1, "col": 1}
    assert tokens[-1]["type"] == "EOF"


class WithToDict:
    def __init__(self) -> None:
        self.hidden = object()

    def to_dict(self) -> dict:
        return {"node_type": "Number", "value": 1}


def test_to_jsonable_supports_to_dict_and_cycles() -> None:
    assert pipeline.to_jsonable(WithToDict()) == {"node_type": "Number", "value": 1}

    tree: dict = {"node_type": "Program", "children": []}
    tree["children"].append(tree)
    assert pipeline.to_jsonable(tree)["children"][0] == "<cycle>"


# ---------------------------------------------------------------------------
# 工具链与生成器
# ---------------------------------------------------------------------------

def test_run_executable_feeds_stdin(monkeypatch, tmp_path) -> None:
    captured: dict = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, "42\n", "")

    monkeypatch.setattr(pipeline, "_run_command", fake_run)
    exe = tmp_path / "program.exe"
    result = pipeline.run_executable(exe, stdin_text="42\n")

    assert captured["command"] == [str(exe)]
    assert captured["kwargs"]["input_text"] == "42\n"
    assert captured["kwargs"]["cwd"] == exe.parent
    assert result == {"ok": True, "stdout": "42\n", "stderr": "", "returncode": 0}


def test_run_executable_timeout(monkeypatch, tmp_path) -> None:
    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 15)

    monkeypatch.setattr(pipeline, "_run_command", fake_run)
    result = pipeline.run_executable(tmp_path / "loop.exe", timeout=15)
    assert result["ok"] is False
    assert result["returncode"] is None
    assert "超时" in result["stderr"]


def test_write_llvm_ir_type_error(tmp_path, monkeypatch) -> None:
    install_fake_compiler(monkeypatch, codegen=lambda ast: 12345)
    with pytest.raises(pipeline.CompileError) as info:
        pipeline.compile_source("int n;", out_dir=tmp_path / "bad-ir", do_opt=False, do_build=False)
    assert info.value.stage == "代码生成"
    assert "str" in info.value.message


def test_has_generator_discovers_module(monkeypatch, tmp_path) -> None:
    # 成员 A 的生成器已提交，真实模块应被自动发现。
    assert pipeline.has_generator("lexer") is True

    module = type(sys)("src.lexer_gen")
    module.generate_lexer = lambda rules, out: Path(out).write_text("# generated", encoding="utf-8") or out
    monkeypatch.setitem(sys.modules, "src.lexer_gen", module)

    assert pipeline.has_generator("lexer") is True
    produced = pipeline.generate_lexer(tmp_path / "minic.lex", tmp_path / "mini_c_lexer.py")
    assert produced.read_text(encoding="utf-8") == "# generated"


def test_generate_lexer_requires_existing_rules(tmp_path) -> None:
    # 生成器已接入；规则文件不存在时应直接暴露文件错误，而不是“模块未就绪”。
    with pytest.raises(FileNotFoundError):
        pipeline.generate_lexer(tmp_path / "minic.lex", tmp_path / "out.py")


def test_probe_environment_contains_checks() -> None:
    checks = pipeline.probe_environment()
    names = {check["name"] for check in checks}
    assert "Python" in names
    assert "Graphviz dot" in names
    assert "词法分析器" in names


@pytest.mark.skipif(sys.platform != "win32", reason="仅 Windows 目录约定")
def test_find_tool_honours_llvm_home(monkeypatch, tmp_path) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake_clang = bindir / "clang.exe"
    fake_clang.write_text("", encoding="utf-8")

    monkeypatch.setenv("LLVM_HOME", str(tmp_path))
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: None)
    assert pipeline._find_tool("clang") == str(fake_clang)


def test_toolchain_available_prefers_builtin_lookup(monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "find_opt", lambda: "/usr/bin/opt")
    monkeypatch.setattr(pipeline, "find_clang", lambda: None)
    assert pipeline.toolchain_available("optimize") is True
    assert pipeline.toolchain_available("build") is False
    assert pipeline.toolchain_available("unknown") is False


def test_toolchain_available_uses_member_c_wrapper_fallback(monkeypatch) -> None:
    """无 opt、但成员 C 能用 clang -S -emit-llvm 回退时，Web 不应提前降级。"""
    monkeypatch.setattr(pipeline, "find_opt", lambda: None)
    monkeypatch.setattr(pipeline, "find_clang", lambda: None)
    monkeypatch.setattr(pipeline, "_toolchain_entry", lambda name: object())

    class FakeToolchain:
        @staticmethod
        def find_tool(name: str) -> str | None:
            return r"C:\llvm-mingw\bin\clang.exe" if name == "clang" else None

    monkeypatch.setattr(pipeline, "_import_module", lambda name: (FakeToolchain, None))
    assert pipeline.toolchain_available("optimize") is True
    assert pipeline.toolchain_available("build") is True

