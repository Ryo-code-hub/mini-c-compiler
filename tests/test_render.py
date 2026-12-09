"""Graphviz 渲染封装的单元测试（成员 D）。

测试通过 monkeypatch 伪造 ``dot``，因此 CI / 本机没装 Graphviz 也能跑。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from src.visualizer import render
from src.visualizer.render import RenderResult, render_ast, render_dfa, render_dot
from src.visualizer.dfa_dot import Dfa
from tests.conftest import sample_ast


def test_render_dot_without_graphviz_keeps_dot_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: None)
    result = render_dot("digraph { a -> b }", tmp_path, "ast", formats=("svg",))
    assert isinstance(result, RenderResult)
    assert result.outputs == {}
    assert result.dot_path.exists()
    assert "Graphviz" in (result.error or "")


def test_render_dot_calls_dot_with_format_and_dpi(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: "dot")
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).write_text(f"fake {command[1]}", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(render.subprocess, "run", fake_run)
    result = render_dot("digraph {}", tmp_path, "ast", formats=("SVG", "png"), dpi=300)

    assert result.error is None
    assert set(result.outputs) == {"svg", "png"}
    assert result.outputs["svg"].exists()
    assert commands[0][1] == "-Tsvg"
    assert "-Gdpi=300" in commands[0]
    assert Path(commands[0][-1]).name == "ast.svg"


def test_render_dot_reports_failure(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: "dot")
    monkeypatch.setattr(
        render.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 3, "", "bad dot"),
    )
    result = render_dot("digraph {}", tmp_path, "ast", formats=("svg",))
    assert result.outputs == {}
    assert "退出码 3" in (result.error or "")
    assert "bad dot" in (result.error or "")


def test_render_dot_reports_missing_output(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: "dot")
    monkeypatch.setattr(
        render.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, "", ""),
    )
    result = render_dot("digraph {}", tmp_path, "ast", formats=("svg",))
    assert result.outputs == {}
    assert "未生成" in (result.error or "")


def test_render_dot_handles_os_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: "dot")

    def boom(command, **kwargs):
        raise OSError("cannot execute")

    monkeypatch.setattr(render.subprocess, "run", boom)
    result = render_dot("digraph {}", tmp_path, "ast", formats=("svg",))
    assert "调用 dot 失败" in (result.error or "")


def test_render_ast_writes_dot_and_fallback_svg(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: None)
    result = render_ast(sample_ast(), tmp_path, "ast")
    assert result.dot_path.name == "ast.dot"
    assert "digraph AST" in result.dot_path.read_text(encoding="utf-8")

    # 没有 Graphviz 时退回内置简化渲染器，直接产出可看的 SVG
    assert result.fallback is True
    assert result.error is None
    assert result.outputs["svg"].exists()
    assert "<svg" in result.outputs["svg"].read_text(encoding="utf-8")


def test_render_ast_without_svg_does_not_fallback(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: None)
    result = render_ast(sample_ast(), tmp_path, "ast", formats=("png",))
    assert result.outputs == {}
    assert result.fallback is False
    assert "Graphviz" in (result.error or "")


def test_render_ast_with_broken_dot_keeps_real_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: "dot")
    monkeypatch.setattr(
        render.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 2, "", "syntax error"),
    )
    result = render_ast(sample_ast(), tmp_path, "ast")
    assert result.outputs == {}
    assert result.fallback is False
    assert "syntax error" in (result.error or "")


def test_render_dfa_writes_dot_and_fallback_svg(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "find_dot", lambda: None)
    dfa = Dfa(states=["s0"], start="s0", accepts={"s0"}, edges=[])
    result = render_dfa(dfa, tmp_path, "dfa_min", title="最小化 DFA")
    text = result.dot_path.read_text(encoding="utf-8")
    assert "最小化 DFA" in text
    assert "s0" in text
    assert result.fallback is True
    assert result.outputs["svg"].exists()
