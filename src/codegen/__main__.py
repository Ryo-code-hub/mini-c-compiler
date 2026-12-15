"""成员 C 的开发入口：python -m src.codegen <ast.json> -o output [--run]。

正式的统一 CLI 由成员 D 的 src/cli.py 提供，这里只用于后端自测。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..common.errors import CompilerError
from .pipeline import process_ast_file
from .toolchain import ToolchainError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="读取 AST JSON，生成 LLVM IR，可选优化、编译并运行。"
    )
    parser.add_argument("ast", help="AST JSON 文件路径")
    parser.add_argument("-o", "--out-dir", default="output", help="产物输出目录")
    parser.add_argument("--no-opt", action="store_true", help="跳过 opt -O2 优化")
    parser.add_argument("--no-build", action="store_true", help="只生成 IR，不调用 clang")
    parser.add_argument("--run", action="store_true", help="编译后立即运行")
    parser.add_argument("--stdin", default="", help="运行程序时喂入的标准输入")
    args = parser.parse_args(argv)

    try:
        result = process_ast_file(
            ast_json=args.ast,
            out_dir=args.out_dir,
            optimize=not args.no_opt,
            build=not args.no_build,
            run=args.run,
            stdin_text=args.stdin,
        )
    except (CompilerError, ToolchainError, OSError, ValueError) as error:
        print(f"错误: {error}", file=sys.stderr)
        return 1

    print(f"AST 标注: {result['ast']}")
    print(f"原始 IR:  {result['raw_ir']}")
    if result["optimized_ir"]:
        print(f"优化 IR:  {result['optimized_ir']}")
    if result["executable"]:
        print(f"可执行:   {result['executable']}")
    for warning in result["warnings"]:
        print(f"警告: {warning}")

    if args.run and result["executable"]:
        print(f"退出码: {result['returncode']}")
        print("程序输出:")
        print(result["stdout"], end="")
        if result["stderr"]:
            print("标准错误:")
            print(result["stderr"], end="")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
