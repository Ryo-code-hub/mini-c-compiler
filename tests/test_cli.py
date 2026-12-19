"""统一命令行入口测试（成员 D）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src import cli, pipeline
from src.visualizer.render import RenderResult
from tests.conftest import FakeCompileError, install_fake_compiler


def write_source(tmp_path: Path, text: str = "int n;\nn = 3;\n") -> Path:
    path = tmp_path / "demo.minic"
    path.write_text(text, encoding="utf-8")
    return path


def test_doctor_runs(capsys) -> None:
    assert cli.main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "环境自检" in output
    assert "通过" in output


def test_no_command_prints_help(capsys) -> None:
    assert cli.main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_compile_writes_artifacts(fake_compiler, tmp_path, capsys) -> None:
    source = write_source(tmp_path)
    out = tmp_path / "out"
    code = cli.main(
        [
            "compile",
            str(source),
            "-o",
            str(out),
            "--no-opt",
            "--no-build",
            "--format",
            "",
        ]
    )
    assert code == 0
    assert (out / "tokens.json").exists()
    assert (out / "ast.json").exists()
    assert (out / "demo.ll").exists()
    output = capsys.readouterr().out
    assert "Token" in output
    assert "AST" in output


def test_compile_json_report(fake_compiler, tmp_path, capsys) -> None:
    source = write_source(tmp_path)
    code = cli.main(
        ["compile", str(source), "-o", str(tmp_path / "out"), "--no-opt", "--no-build", "--json"]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["stages"]["lex"]["ok"] is True


def test_compile_lexical_error_returns_1(monkeypatch, tmp_path, capsys) -> None:
    def broken_lexer(source: str):
        raise FakeCompileError("非法字符 @", 1, 1)

    install_fake_compiler(monkeypatch, lexer=broken_lexer)
    source = write_source(tmp_path, "@\n")
    code = cli.main(["compile", str(source), "--no-opt", "--no-build"])
    assert code == 1
    assert "词法分析" in capsys.readouterr().err


def test_compile_not_ready_reports(tmp_path, capsys, monkeypatch) -> None:
    def missing(*args, **kwargs):
        raise pipeline.CompilerNotReady("词法分析", "Lexer 类未接入（测试模拟）")

    monkeypatch.setattr(pipeline, "compile_source", missing)
    source = write_source(tmp_path)
    code = cli.main(["compile", str(source), "-o", str(tmp_path / "out"), "--no-opt", "--no-build"])
    assert code == 1
    err = capsys.readouterr().err
    assert "编译失败" in err
    assert "词法分析" in err


def test_viz_ast_uses_renderer(monkeypatch, tmp_path, capsys) -> None:
    ast_path = tmp_path / "ast.json"
    ast_path.write_text(
        json.dumps({"node_type": "Program", "children": []}), encoding="utf-8"
    )

    def fake_render(dot_source, out_dir, stem, formats=("svg",), **kwargs):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{stem}.dot").write_text(dot_source, encoding="utf-8")
        svg = out_dir / f"{stem}.svg"
        svg.write_text("<svg/>", encoding="utf-8")
        return RenderResult(dot_path=out_dir / f"{stem}.dot", outputs={"svg": svg})

    monkeypatch.setattr(cli, "render_dot", fake_render)
    code = cli.main(["viz", "ast", "-i", str(ast_path), "-o", str(tmp_path / "viz")])
    assert code == 0
    assert "DOT 已保存" in capsys.readouterr().out
    assert (tmp_path / "viz" / "ast.svg").exists()


def test_viz_missing_file_returns_2(tmp_path, capsys) -> None:
    code = cli.main(["viz", "ast", "-i", str(tmp_path / "nope.json")])
    assert code == 2
    assert "找不到 AST 文件" in capsys.readouterr().err


def test_generate_lexer_only(monkeypatch, tmp_path, capsys) -> None:
    module = type(__import__("sys"))("src.lexer_gen")

    def generate_lexer(rules_path, output_path):
        Path(output_path).write_text("# generated lexer", encoding="utf-8")
        return output_path

    module.generate_lexer = generate_lexer
    monkeypatch.setitem(__import__("sys").modules, "src.lexer_gen", module)

    code = cli.main(
        [
            "generate",
            "--lexer-only",
            "--rules-dir",
            str(tmp_path / "rules"),
            "--out-dir",
            str(tmp_path / "generated"),
        ]
    )
    assert code == 0
    assert (tmp_path / "generated" / "mini_c_lexer.py").read_text(encoding="utf-8") == "# generated lexer"


def test_generate_not_ready_returns_1(tmp_path, capsys, monkeypatch) -> None:
    def missing(*args, **kwargs):
        raise pipeline.CompilerNotReady("生成器", "生成器尚未接入（测试模拟）")

    monkeypatch.setattr(pipeline, "generate_lexer", missing)
    monkeypatch.setattr(pipeline, "generate_parser", missing)
    code = cli.main(
        ["generate", "--out-dir", str(tmp_path / "generated")]
    )
    assert code == 1
    assert "生成器" in capsys.readouterr().out
