"""调用本机 Graphviz ``dot`` 命令，把 DOT 渲染为 SVG / PNG。

为什么要包一层，而不是直接用 ``graphviz`` Python 包？
-----------------------------------------------------
本课程要求“调用本机工具链”，而且答辩机器不一定安装了 PyPI 的 ``graphviz``
包；直接 ``subprocess`` 调用 ``dot`` 更接近“工具链”的真实使用方式，也让
依赖清单里少一个运行时库。若本机没有 ``dot``，模块会正常返回错误信息
（DOT 文件仍然会写出），不会让整个编译流程崩溃。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .ast_dot import AstDotOptions, ast_to_dot
from .dfa_dot import Dfa, dfa_to_dot
from .svg_fallback import ast_to_svg, dfa_to_svg

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: Windows 上 Graphviz 的常见安装位置（winget / 官方安装包 / 便携版）
_WINDOWS_CANDIDATES = (
    r"C:\Program Files\Graphviz\bin\dot.exe",
    r"C:\Program Files (x86)\Graphviz\bin\dot.exe",
    r"C:\Program Files\Graphviz\bin\dot",
    str(_PROJECT_ROOT / "tools" / "graphviz" / "bin" / "dot.exe"),
)


@dataclass
class RenderResult:
    """一次 DOT 渲染的结果。

    ``error`` 非空表示渲染失败（通常是没找到 ``dot`` 或 DOT 语法有误），
    此时 ``dot_path`` 仍然有效，可用于手工排查。
    """

    dot_path: Path
    outputs: dict[str, Path] = field(default_factory=dict)
    error: str | None = None
    #: 没有 Graphviz 时是否使用了内置简化 SVG 渲染
    fallback: bool = False


def find_dot() -> str | None:
    """寻找本机 ``dot`` 可执行文件，找不到返回 None。"""
    env_value = os.environ.get("GRAPHVIZ_DOT")
    if env_value and Path(env_value).exists():
        return env_value

    found = shutil.which("dot")
    if found:
        return found

    if sys.platform == "win32":
        for candidate in _WINDOWS_CANDIDATES:
            if Path(candidate).exists():
                return candidate

    return None


def _quote_for_dot_path(path: Path) -> str:
    return str(path)


def render_dot(
    dot_source: str,
    out_dir: str | Path,
    stem: str,
    formats: Iterable[str] = ("svg", "png"),
    *,
    dpi: int = 200,
    timeout: int = 90,
) -> RenderResult:
    """把 DOT 源码写盘并渲染为指定格式。

    参数
    ----
    dot_source: DOT 文本
    out_dir:    输出目录（自动创建）
    stem:       输出文件名（不含扩展名）
    formats:    需要渲染的格式，如 ``("svg", "png")``
    dpi:        PNG 的分辨率，默认 200（答辩投影足够清晰）

    返回
    ----
    :class:`RenderResult`
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dot_path = out_dir / f"{stem}.dot"
    dot_path.write_text(dot_source, encoding="utf-8")

    formats = tuple(dict.fromkeys(fmt.lower() for fmt in formats))
    result = RenderResult(dot_path=dot_path)

    dot_bin = find_dot()
    if dot_bin is None:
        result.error = (
            "未找到 Graphviz 的 dot 命令，已仅保存 DOT 文件。"
            "请安装 Graphviz 并确保 dot 在 PATH 中，或设置环境变量 GRAPHVIZ_DOT。"
        )
        return result

    for fmt in formats:
        target = out_dir / f"{stem}.{fmt}"
        command = [dot_bin, f"-T{fmt}", f"-Gdpi={dpi}", _quote_for_dot_path(dot_path), "-o", str(target)]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            result.error = f"调用 dot 失败：{exc}"
            continue

        if completed.returncode != 0:
            message = (completed.stderr or completed.stdout or "").strip()
            result.error = f"dot 渲染 {fmt} 失败（退出码 {completed.returncode}）：{message}"
            continue

        if target.exists() and target.stat().st_size > 0:
            result.outputs[fmt] = target
        else:
            result.error = f"dot 未生成 {target.name}"

    return result


def render_ast(
    ast: Any,
    out_dir: str | Path,
    stem: str = "ast",
    *,
    options: AstDotOptions | None = None,
    formats: Iterable[str] = ("svg", "png"),
    dpi: int = 200,
) -> RenderResult:
    """AST -> DOT -> SVG/PNG 的便捷入口。

    没有 Graphviz 时，若请求了 ``svg``，用内置简化渲染器生成一张可看的
    SVG（``result.fallback`` 为 True），避免演示页面只剩一段 DOT 源码。
    """
    options = options or AstDotOptions(dpi=dpi)
    formats = tuple(formats)
    result = render_dot(ast_to_dot(ast, options), out_dir, stem, formats=formats, dpi=dpi)
    if result.error and not result.outputs and "svg" in {fmt.lower() for fmt in formats}:
        if find_dot() is None:
            svg_path = Path(out_dir) / f"{stem}.svg"
            svg_path.write_text(ast_to_svg(ast, options), encoding="utf-8")
            result.outputs["svg"] = svg_path
            result.fallback = True
            result.error = None
    return result


def render_dfa(
    dfa: Dfa,
    out_dir: str | Path,
    stem: str = "dfa",
    *,
    title: str | None = None,
    formats: Iterable[str] = ("svg", "png"),
    dpi: int = 200,
    highlight: set[str] | None = None,
) -> RenderResult:
    """DFA -> DOT -> SVG/PNG 的便捷入口（同样支持无 Graphviz 的 SVG 兜底）。"""
    formats = tuple(formats)
    result = render_dot(
        dfa_to_dot(dfa, title or stem, highlight=highlight, dpi=dpi),
        out_dir,
        stem,
        formats=formats,
        dpi=dpi,
    )
    if result.error and not result.outputs and "svg" in {fmt.lower() for fmt in formats}:
        if find_dot() is None:
            svg_path = Path(out_dir) / f"{stem}.svg"
            svg_path.write_text(dfa_to_svg(dfa, title or stem, highlight=highlight), encoding="utf-8")
            result.outputs["svg"] = svg_path
            result.fallback = True
            result.error = None
    return result
