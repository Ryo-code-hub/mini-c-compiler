"""统一命令行入口（成员 D）。

设计目标
--------
1. **纯 CLI 优先**：所有能力（生成分析器、编译源码、可视化、跑测试）都能在
   命令行完成，Web 界面只是这层 CLI 的封装，便于自动化回归。
2. **一键全流程**：``python -m src.cli compile examples/demo.minic --run``
   一条命令完成 词法 -> 语法 -> 语义 -> IR -> 优化 -> 机器码 -> 运行，
   并把所有产物保存到 ``output/<程序名>/``。
3. **优雅降级**：A/B/C 的模块未接入、本机没装 Graphviz/LLVM 时，给出可执行
   的提示而不是堆栈；已经完成的部分（如 Token、AST）仍然落盘。

常用命令
--------
::

    python -m src.cli doctor
    python -m src.cli generate
    python -m src.cli compile examples/demo.minic
    python -m src.cli run examples/demo.minic --stdin-text 10
    python -m src.cli viz ast --input output/demo/ast.json
    python -m src.cli web --port 8000

退出码约定：0 成功；1 编译错误；2 环境未就绪 / 用法错误。
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from . import pipeline
from .visualizer import (
    AstDotOptions,
    ast_to_dot,
    dfa_to_dot,
    find_dot,
    load_dfa_bundle,
    render_dot,
)


# ---------------------------------------------------------------------------
# 输出辅助
# ---------------------------------------------------------------------------

def _setup_stdout() -> None:
    """尽量把标准输出切到 UTF-8，避免 Windows 控制台把中文变成乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _print_artifacts(result: pipeline.CompileResult) -> None:
    print(f"\n输出目录：{result.out_dir}")
    print("-" * 60)
    print(f"  Token      : {len(result.tokens)} 个 -> tokens.json")
    print("  AST        : ast.json")
    for key, path in sorted(result.images.items()):
        if path.suffix.lower() in {".svg", ".png"}:
            print(f"  {key:<12}: {path.name} ({_format_bytes(path.stat().st_size)})")
    if result.ir:
        print(f"  LLVM IR    : {result.stem}.ll ({_format_bytes(len(result.ir.encode('utf-8')))})")
    if result.ir_opt:
        print(f"  优化后 IR  : {result.stem}_opt.ll ({_format_bytes(len(result.ir_opt.encode('utf-8')))})")
    if result.exe_path is not None:
        print(f"  可执行文件 : {result.exe_path.name}")

    if result.run_result is not None:
        print("-" * 60)
        print("运行输出：")
        stdout = (result.run_result.get("stdout") or "").rstrip()
        stderr = (result.run_result.get("stderr") or "").rstrip()
        print(stdout if stdout else "(无标准输出)")
        if stderr:
            print("[stderr]", stderr)
        print(f"退出码：{result.run_result.get('returncode')}")

    if result.warnings:
        print("-" * 60)
        for warning in result.warnings:
            print(f"[警告] {warning}")


# ---------------------------------------------------------------------------
# 子命令：doctor
# ---------------------------------------------------------------------------

def cmd_doctor(_args: argparse.Namespace) -> int:
    checks = pipeline.probe_environment()
    print("mini-C 编译器环境自检")
    print("=" * 72)
    ready = 0
    for check in checks:
        mark = "OK " if check["ok"] else "-- "
        detail = check["detail"]
        print(f"[{mark}] {check['name']:<16} {detail}")
        if check["ok"]:
            ready += 1
        elif check.get("hint"):
            print(f"       提示：{check['hint']}")
    print("=" * 72)
    print(f"通过 {ready}/{len(checks)} 项。")
    if ready < len(checks):
        print("未通过项通常对应尚未提交的模块或未安装的外部工具，见上方提示。")
    return 0


# ---------------------------------------------------------------------------
# 子命令：generate
# ---------------------------------------------------------------------------

def cmd_generate(args: argparse.Namespace) -> int:
    rules_dir = Path(args.rules_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    tasks: list[tuple[str, Path, Path, str]] = []
    if not args.parser_only:
        tasks.append(("词法分析器", rules_dir / "minic.lex", out_dir / "mini_c_lexer.py", "lexer"))
    if not args.lexer_only:
        tasks.append(("语法分析器", rules_dir / "minic.cfg", out_dir / "mini_c_parser.py", "parser"))

    failed = 0
    for label, rules_path, output_path, kind in tasks:
        print(f"[生成] {label} <- {rules_path}")
        try:
            if kind == "lexer":
                produced = pipeline.generate_lexer(rules_path, output_path)
            else:
                produced = pipeline.generate_parser(rules_path, output_path)
        except pipeline.CompileError as exc:
            print(exc.format())
            failed += 1
            continue
        print(f"       完成 -> {produced}")
        print("       提示：生成器产出的文件可单独运行，便于单元测试。")
    return 1 if failed else 0


# ---------------------------------------------------------------------------
# 子命令：compile / run
# ---------------------------------------------------------------------------

def _read_source(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8")


def _run_compile(args: argparse.Namespace, *, do_run: bool) -> int:
    source = _read_source(args.source)
    stem = args.stem or (Path(args.source).stem if args.source != "-" else "stdin")
    out_dir = Path(args.out) if args.out else pipeline.PROJECT_ROOT / "output" / stem

    stdin_text = ""
    if getattr(args, "stdin_file", None):
        stdin_text = Path(args.stdin_file).read_text(encoding="utf-8")
    elif getattr(args, "stdin_text", None):
        stdin_text = args.stdin_text

    try:
        result = pipeline.compile_source(
            source,
            out_dir=out_dir,
            stem=stem,
            do_opt=not args.no_opt,
            do_build=not args.no_build,
            do_run=do_run,
            stdin_text=stdin_text,
            render_formats=tuple(part.strip() for part in args.format.split(",") if part.strip()),
            dpi=args.dpi,
        )
    except pipeline.CompileError as exc:
        print(f"编译失败：{exc.format()}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result.report, ensure_ascii=False, indent=2))
    else:
        _print_artifacts(result)
    return 0


def cmd_compile(args: argparse.Namespace) -> int:
    return _run_compile(args, do_run=bool(args.run))


def cmd_run(args: argparse.Namespace) -> int:
    args.run = True
    return _run_compile(args, do_run=True)


# ---------------------------------------------------------------------------
# 子命令：viz
# ---------------------------------------------------------------------------

def cmd_viz(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    formats = tuple(part.strip() for part in args.format.split(",") if part.strip())

    if args.target == "ast":
        ast_path = Path(args.input)
        if not ast_path.exists():
            print(f"找不到 AST 文件：{ast_path}", file=sys.stderr)
            return 2
        ast = json.loads(ast_path.read_text(encoding="utf-8"))
        dot_source = ast_to_dot(ast, AstDotOptions(title=args.title or "mini-C AST", dpi=args.dpi))
        stem = args.stem or ast_path.stem
    else:
        dfa_path = Path(args.input)
        if not dfa_path.exists():
            print(f"找不到 DFA 文件：{dfa_path}", file=sys.stderr)
            return 2
        bundle = load_dfa_bundle(dfa_path)
        if bundle.is_empty():
            print("DFA 文件中没有可识别的 states/transitions 数据。", file=sys.stderr)
            return 2
        dot_source = dfa_to_dot(
            bundle.after or bundle.before,
            args.title or "DFA",
            dpi=args.dpi,
        )
        stem = args.stem or (f"{dfa_path.stem}_min" if bundle.after else dfa_path.stem)

    rendered = render_dot(dot_source, out_dir, stem, formats=formats, dpi=args.dpi)
    print(f"DOT 已保存：{rendered.dot_path}")
    if rendered.error:
        print(f"[警告] {rendered.error}")
    for fmt, path in rendered.outputs.items():
        print(f"  {fmt.upper():<4} -> {path}")
    return 0 if rendered.outputs or rendered.dot_path.exists() else 1


# ---------------------------------------------------------------------------
# 子命令：web
# ---------------------------------------------------------------------------

def cmd_web(args: argparse.Namespace) -> int:
    from .web_app import serve

    if not args.no_browser and args.host in {"127.0.0.1", "localhost"}:
        webbrowser.open(f"http://{args.host}:{args.port}/")
    serve(host=args.host, port=args.port)
    return 0


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------

def _add_compile_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", help="mini-C 源文件路径；用 - 表示从标准输入读取")
    parser.add_argument("-o", "--out", help="输出目录（默认 output/<程序名>）")
    parser.add_argument("--stem", help="产物文件名前缀（默认取源文件名）")
    parser.add_argument("--no-opt", action="store_true", help="跳过 opt -O2 优化")
    parser.add_argument("--no-build", action="store_true", help="跳过 clang 机器码生成")
    parser.add_argument("--format", default="svg,png", help="可视化格式，逗号分隔（默认 svg,png）")
    parser.add_argument("--dpi", type=int, default=200, help="PNG 分辨率（默认 200）")
    parser.add_argument("--stdin-file", help="运行程序时从文件读取标准输入")
    parser.add_argument("--stdin-text", default="", help="运行程序时直接提供标准输入文本")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印编译报告")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="minic",
        description="mini-C 编译器 / 编译器生成器 —— 统一命令行入口（成员 D）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python -m src.cli doctor\n"
            "  python -m src.cli generate\n"
            "  python -m src.cli compile examples/demo.minic\n"
            "  python -m src.cli run examples/demo.minic --stdin-text 10\n"
            "  python -m src.cli web --port 8000\n"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", metavar="命令")

    doctor = subparsers.add_parser("doctor", help="检查环境与各成员模块的接入状态")
    doctor.set_defaults(func=cmd_doctor)

    generate = subparsers.add_parser("generate", help="运行生成器，产出独立的词法/语法分析器")
    generate.add_argument("--rules-dir", default="rules", help="规则目录（默认 rules）")
    generate.add_argument("--out-dir", default="src/generated", help="产物目录（默认 src/generated）")
    generate.add_argument("--lexer-only", action="store_true", help="只生成词法分析器")
    generate.add_argument("--parser-only", action="store_true", help="只生成语法分析器")
    generate.set_defaults(func=cmd_generate)

    compile_parser = subparsers.add_parser("compile", help="编译源码并保存 Token/AST/IR/可执行文件")
    _add_compile_arguments(compile_parser)
    compile_parser.add_argument("--run", action="store_true", help="编译完成后立即运行")
    compile_parser.set_defaults(func=cmd_compile)

    run_parser = subparsers.add_parser("run", help="编译并运行（等价于 compile --run）")
    _add_compile_arguments(run_parser)
    run_parser.set_defaults(func=cmd_run)

    viz = subparsers.add_parser("viz", help="把 AST / DFA 导出为 DOT 并渲染 SVG/PNG")
    viz.add_argument("target", choices=["ast", "dfa"], help="要绘制的内容")
    viz.add_argument("-i", "--input", required=True, help="ast.json 或 dfa.json 路径")
    viz.add_argument("-o", "--out", default="output/viz", help="输出目录（默认 output/viz）")
    viz.add_argument("--stem", help="输出文件名前缀")
    viz.add_argument("--title", help="图标题")
    viz.add_argument("--format", default="svg,png", help="输出格式，逗号分隔")
    viz.add_argument("--dpi", type=int, default=200, help="PNG 分辨率")
    viz.set_defaults(func=cmd_viz)

    web = subparsers.add_parser("web", help="启动本地 Web 演示界面")
    web.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    web.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    web.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    web.set_defaults(func=cmd_web)

    return parser


def main(argv: list[str] | None = None) -> int:
    _setup_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2

    try:
        return int(args.func(args))
    except pipeline.CompileError as exc:
        print(f"错误：{exc.format()}", file=sys.stderr)
        return 2 if isinstance(exc, pipeline.CompilerNotReady) else 1
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
