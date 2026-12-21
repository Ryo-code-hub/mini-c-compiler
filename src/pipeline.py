"""编译流水线编排（成员 D）。

本模块是“集成层”：把 成员 A 生成的词法分析器、成员 B 生成的语法分析器、
成员 C 的语义检查与 LLVM IR 生成器串成一条流水线，并负责落盘所有中间产物。

为什么用“动态发现 + 可选依赖”？
--------------------------------
四人并行开发时，D 不可能等到 A/B/C 全部提交再动手。这里按 AGENTS.md 的
接口契约，用 :func:`_find_callable` 动态查找各模块的入口函数：

- 找不到时抛出 :class:`CompilerNotReady`，CLI/Web 会显示“哪个模块还没接入”，
  而不是抛出一堆 ``ModuleNotFoundError``；
- 找到时按约定调用，D 的测试可以用 monkeypatch 注入模拟实现，验证集成逻辑。

各阶段约定的入口（按优先级）
----------------------------
========================  ==================================================
阶段                       模块与函数
========================  ==================================================
词法                       ``src.generated.mini_c_lexer.tokenize(source)``
                           （或 ``Lexer(source).tokenize()``）
语法                       ``src.generated.mini_c_parser.parse(tokens)``
                           （或 ``Parser(tokens).parse()``）
语义                       ``src.semantics.check(ast)``
代码生成                   ``src.codegen.generate(ast)`` -> LLVM IR 文本
工具链                     ``src.codegen.toolchain.optimize`` / ``build``
========================  ==================================================

若上游接口命名与本表不同，优先改 :data:`_ENTRY_CANDIDATES`，不要改调用方。
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .visualizer import (
    AstDotOptions,
    find_dot,
    load_dfa_bundle,
    render_ast,
    render_dfa,
)

# ---------------------------------------------------------------------------
# 常量与异常
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: 各阶段候选入口；按顺序尝试，第一个可调用的胜出
_ENTRY_CANDIDATES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "lexer": (
        ("src.generated.mini_c_lexer",),
        ("tokenize", "scan", "lex", "tokenize_source"),
    ),
    "parser": (
        ("src.generated.mini_c_parser",),
        ("parse", "parse_tokens", "parse_source_tokens"),
    ),
    "semantics": (
        ("src.semantics", "src.semantics.checker", "src.semantics.analyzer"),
        ("check", "analyze", "check_program", "semantic_check"),
    ),
    "codegen": (
        ("src.codegen", "src.codegen.llvm_ir", "src.codegen.ir_generator"),
        ("generate", "generate_ir", "emit_ir", "ast_to_ir"),
    ),
}

#: 生成器入口（成员 A / B）
_GENERATOR_CANDIDATES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "lexer": (
        ("src.lexer_gen", "src.lexer_gen.generator"),
        ("generate_lexer", "generate", "build"),
    ),
    "parser": (
        ("src.parser_gen", "src.parser_gen.generator"),
        ("generate_parser", "generate", "build"),
    ),
}


class CompileError(Exception):
    """编译阶段的统一错误（词法 / 语法 / 语义 / 代码生成）。

    上游的异常对象通常带有 ``line`` / ``col`` 属性；这里统一转成 CLI 与
    Web 都能直接展示的结构，避免到处写 ``getattr``。
    """

    def __init__(
        self,
        stage: str,
        message: str,
        line: int | None = None,
        col: int | None = None,
        *,
        hint: str | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.line = line
        self.col = col
        self.hint = hint
        self.detail = detail

    @classmethod
    def from_exception(cls, stage: str, exc: BaseException) -> "CompileError":
        """把上游异常转换成统一错误；尽量保留行列号与异常类名。"""
        line = getattr(exc, "line", None)
        col = getattr(exc, "col", getattr(exc, "column", None))
        message = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
        detail = None
        if exc.__class__.__name__ not in {"Exception", "ValueError", "RuntimeError"}:
            detail = f"{exc.__class__.__name__}: {message}"
        return cls(
            stage,
            message,
            line if isinstance(line, int) else None,
            col if isinstance(col, int) else None,
            detail=detail,
        )

    def format(self) -> str:
        """单行格式化，供 CLI 直接打印。"""
        prefix = f"[{self.stage}] "
        location = ""
        if isinstance(self.line, int):
            location = f"第 {self.line} 行"
            if isinstance(self.col, int):
                location += f" 第 {self.col} 列"
            location = f"（{location}）"
        text = f"{prefix}{self.message}{location}"
        if self.hint:
            text += f"\n提示：{self.hint}"
        return text


class CompilerNotReady(CompileError):
    """某个成员的模块尚未接入（仓库刚初始化时最常见）。"""

    def __init__(self, stage: str, expected: str, hint: str | None = None) -> None:
        super().__init__(
            stage,
            f"尚未找到{stage}模块：{expected}",
            hint=hint or "请确认该模块已实现并提交到仓库；联调前可先运行 `python -m src.cli doctor` 自检。",
        )


class ToolchainUnavailable(CompileError):
    """本机缺少 opt / clang，无法完成优化或机器码生成。"""


# ---------------------------------------------------------------------------
# 动态发现
# ---------------------------------------------------------------------------

def _import_module(module_name: str) -> tuple[Any | None, str | None]:
    """导入模块；返回 ``(module, error)``，不抛异常。"""
    try:
        return importlib.import_module(module_name), None
    except ImportError as exc:
        return None, f"{module_name}: {exc}"
    except Exception as exc:  # 模块自身语法错误 / 导入期异常
        return None, f"{module_name}: {exc.__class__.__name__}: {exc}"


def _find_callable(stage: str) -> tuple[Callable[..., Any] | None, str | None]:
    """按候选表查找某阶段的入口函数。

    返回 ``(callable, error_detail)``。找不到时 error_detail 记录尝试过的模块，
    方便 doctor 命令定位。
    """
    modules, names = _ENTRY_CANDIDATES[stage]
    errors: list[str] = []
    for module_name in modules:
        module, error = _import_module(module_name)
        if module is None:
            if error:
                errors.append(error)
            continue
        for name in names:
            candidate = getattr(module, name, None)
            if callable(candidate):
                return candidate, None
    return None, "; ".join(errors) if errors else f"模块 {modules[0]} 不存在"


def _find_class(stage: str, class_names: Iterable[str]) -> type | None:
    """查找驱动类（如 ``Lexer`` / ``Parser``），作为函数入口的兜底。"""
    modules, _ = _ENTRY_CANDIDATES[stage]
    for module_name in modules:
        module, _ = _import_module(module_name)
        if module is None:
            continue
        for class_name in class_names:
            candidate = getattr(module, class_name, None)
            if isinstance(candidate, type):
                return candidate
    return None


def has_stage(stage: str) -> bool:
    """某阶段是否已接入（供 doctor / Web 健康检查使用）。"""
    if stage in _ENTRY_CANDIDATES:
        callable_entry, _ = _find_callable(stage)
        if callable_entry is not None:
            return True
        class_names = {
            "lexer": ("Lexer", "Scanner"),
            "parser": ("Parser", "LRParser"),
            "semantics": ("SemanticAnalyzer", "Checker", "SemanticChecker"),
            "codegen": ("LLVMIRGenerator", "IRGenerator", "CodeGenerator"),
        }[stage]
        return _find_class(stage, class_names) is not None
    return False


def has_generator(kind: str) -> bool:
    """词法/语法分析器生成器是否已接入（成员 A / B 的生成器模块）。"""
    modules, names = _GENERATOR_CANDIDATES[kind]
    for module_name in modules:
        module, _ = _import_module(module_name)
        if module is None:
            continue
        if any(callable(getattr(module, name, None)) for name in names):
            return True
    return False


# ---------------------------------------------------------------------------
# 各阶段调用
# ---------------------------------------------------------------------------

def lex_source(source: str) -> Any:
    """调用词法分析器，返回 token 列表（保留上游对象类型）。"""
    entry, detail = _find_callable("lexer")
    if entry is not None:
        return entry(source)

    lexer_class = _find_class("lexer", ("Lexer", "Scanner"))
    if lexer_class is not None:
        instance = lexer_class(source)
        for method_name in ("tokenize", "scan", "lex", "get_tokens"):
            method = getattr(instance, method_name, None)
            if callable(method):
                return method()
        raise CompilerNotReady("词法分析", "Lexer 类缺少 tokenize() 方法")

    raise CompilerNotReady(
        "词法分析",
        "src/generated/mini_c_lexer.py 的 tokenize(source)",
        hint="成员 A 的生成器尚未产出词法分析器；可先运行 `python -m src.cli doctor` 查看状态。",
    )


def parse_tokens(tokens: Any) -> Any:
    """调用语法分析器，返回 AST 根节点。"""
    entry, detail = _find_callable("parser")
    if entry is not None:
        return entry(tokens)

    parser_class = _find_class("parser", ("Parser", "LRParser"))
    if parser_class is not None:
        instance = parser_class(tokens)
        method = getattr(instance, "parse", None)
        if callable(method):
            return method()
        raise CompilerNotReady("语法分析", "Parser 类缺少 parse() 方法")

    raise CompilerNotReady(
        "语法分析",
        "src/generated/mini_c_parser.py 的 parse(tokens)",
        hint="成员 B 的生成器尚未产出语法分析器；可先运行 `python -m src.cli doctor` 查看状态。",
    )


def _required_positional_count(func: Callable[..., Any]) -> int:
    """粗略统计函数“必须传入”的位置参数个数，用于兼容一参/两参入口。"""
    try:
        import inspect

        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return 1
    count = 0
    for parameter in signature.parameters.values():
        if parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ) and parameter.default is inspect.Parameter.empty:
            count += 1
    return count


def check_ast(ast: Any) -> Any:
    """调用语义检查；没有错误则返回（可能返回符号表）。"""
    entry, detail = _find_callable("semantics")
    if entry is not None:
        # 兼容 ``check(ast)`` 与 ``check(ast, symbol_table)`` 两种签名，
        # 用签名探测而不是 try/except TypeError，避免把上游真实的 TypeError 吞掉。
        if _required_positional_count(entry) >= 2:
            return entry(ast, None)
        return entry(ast)

    analyzer_class = _find_class(
        "semantics", ("SemanticAnalyzer", "Checker", "SemanticChecker")
    )
    if analyzer_class is not None:
        analyzer = analyzer_class(ast) if _accepts_one_arg(analyzer_class) else analyzer_class()
        for method_name in ("check", "analyze", "run"):
            method = getattr(analyzer, method_name, None)
            if callable(method):
                return method(ast) if _required_positional_count(method) >= 1 else method()

    raise CompilerNotReady(
        "语义分析",
        "src/semantics/ 的 check(ast)",
        hint="成员 C 的语义模块尚未接入；语法树仍可正常导出与可视化。",
    )


def semantic_warnings(ast: Any) -> list[str]:
    """收集语义分析器的告警（如「除以常量 0」只告警不报错）。

    ``src.semantics.check(ast)`` 的契约只返回符号表摘要，不包含警告；
    这里按同样的发现规则直接驱动 ``SemanticAnalyzer``/``analyzer`` 拿到
    ``warnings``，让告警也能进入 ``report.json`` 与 CLI/Web 展示。
    收集失败不应影响编译主流程，因此异常时返回空列表。
    """
    analyzer_class = _find_class(
        "semantics", ("SemanticAnalyzer", "Checker", "SemanticChecker")
    )
    if analyzer_class is None:
        return []
    try:
        analyzer = analyzer_class(ast) if _accepts_one_arg(analyzer_class) else analyzer_class()
        for method_name in ("analyze", "check", "run"):
            method = getattr(analyzer, method_name, None)
            if callable(method):
                if _required_positional_count(method) >= 1:
                    method(ast)
                else:
                    method()
                break
        raw = getattr(analyzer, "warnings", [])
        return [str(item) for item in raw]
    except Exception:
        return []


def _accepts_one_arg(cls: type) -> bool:
    try:
        import inspect

        signature = inspect.signature(cls)
        return any(
            parameter.default is inspect.Parameter.empty
            and parameter.kind in (parameter.POSITIONAL_ONLY, parameter.POSITIONAL_OR_KEYWORD)
            for parameter in signature.parameters.values()
            if parameter.name != "self"
        )
    except (TypeError, ValueError):
        return True


def generate_ir(ast: Any) -> str:
    """调用代码生成器，返回 LLVM IR 文本。"""
    entry, detail = _find_callable("codegen")
    if entry is not None:
        ir = entry(ast)
        if not isinstance(ir, str):
            raise CompileError("代码生成", f"generate(ast) 应返回 str，实际返回 {type(ir).__name__}")
        return ir

    generator_class = _find_class("codegen", ("LLVMIRGenerator", "IRGenerator", "CodeGenerator"))
    if generator_class is not None:
        generator = generator_class() if not _accepts_one_arg(generator_class) else generator_class(ast)
        for method_name in ("generate", "emit", "run", "build"):
            method = getattr(generator, method_name, None)
            if callable(method):
                result = method(ast) if _required_positional_count(method) >= 1 else method()
                if isinstance(result, str):
                    return result
                raise CompileError("代码生成", "代码生成器的 generate() 未返回 IR 文本")

    raise CompilerNotReady(
        "代码生成",
        "src/codegen/ 的 generate(ast)",
        hint="成员 C 的 LLVM IR 生成器尚未接入；Token、AST 与可视化不受影响。",
    )


# ---------------------------------------------------------------------------
# 序列化辅助
# ---------------------------------------------------------------------------

def token_to_dict(token: Any) -> dict[str, Any]:
    """把任意 Token 对象/字典统一成契约里的 JSON 结构。"""
    if isinstance(token, dict):
        token_type = token.get("type", token.get("kind", "UNKNOWN"))
        return {
            "type": str(token_type),
            "value": token.get("value", token.get("lexeme", "")),
            "line": token.get("line"),
            "col": token.get("col", token.get("column")),
        }

    token_type = getattr(token, "type", getattr(token, "kind", "UNKNOWN"))
    value = getattr(token, "value", getattr(token, "lexeme", ""))
    line = getattr(token, "line", None)
    col = getattr(token, "col", getattr(token, "column", None))
    return {
        "type": str(token_type),
        "value": value,
        "line": line,
        "col": col,
    }


def normalize_tokens(tokens: Any) -> list[dict[str, Any]]:
    """Token 列表 -> 契约格式，并在末尾补齐 EOF。"""
    raw_list = list(tokens) if not isinstance(tokens, list) else tokens
    result = [token_to_dict(token) for token in raw_list]

    has_eof = any(str(item["type"]).upper() == "EOF" for item in result)
    if not has_eof:
        last_line = result[-1]["line"] if result else 1
        last_col = result[-1]["col"] if result else 1
        result.append(
            {
                "type": "EOF",
                "value": "$",
                "line": last_line if isinstance(last_line, int) else 1,
                "col": (last_col + len(str(result[-1]["value"]))) if isinstance(last_col, int) and result else 1,
            }
        )
    return result


def to_jsonable(value: Any, _seen: set[int] | None = None) -> Any:
    """把 AST（dict / dataclass / 自定义对象）转换为可 JSON 序列化的结构。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item, _seen) for item in value]

    _seen = _seen or set()
    if id(value) in _seen:
        return "<cycle>"
    _seen = _seen | {id(value)}

    if isinstance(value, dict):
        return {str(key): to_jsonable(item, _seen) for key, item in value.items()}
    if hasattr(value, "to_dict"):
        return to_jsonable(value.to_dict(), _seen)

    attributes = getattr(value, "__dict__", None)
    if isinstance(attributes, dict):
        return {
            key: to_jsonable(item, _seen)
            for key, item in attributes.items()
            if not key.startswith("_")
        }

    return str(value)


# ---------------------------------------------------------------------------
# 工具链封装（优先使用成员 C 的封装，缺失时用标准命令兜底）
# ---------------------------------------------------------------------------

def _toolchain_entry(name: str) -> Callable[..., Any] | None:
    """查找成员 C 的工具链封装；允许几种常见命名。"""
    aliases = {
        "optimize": ("optimize", "optimize_ir", "run_opt"),
        "build": ("build", "build_executable", "compile", "link", "clang_build"),
    }.get(name, (name,))
    for module_name in ("src.codegen.toolchain", "src.codegen.build"):
        module, _ = _import_module(module_name)
        if module is None:
            continue
        for alias in aliases:
            candidate = getattr(module, alias, None)
            if callable(candidate):
                return candidate
    return None


def _find_tool(name: str) -> str | None:
    """在 PATH 与常见安装目录中查找 LLVM 工具。

    Windows 上 LLVM 官方安装包默认装到 ``C:\\Program Files\\LLVM``，且``bin``
    目录不一定进入 PATH；为了答辩现场少一次手工配置，这里主动检查几个位置。
    仓库内的 ``tools/llvm/bin`` 也纳入搜索，方便把便携版放进仓库外的工具目录。
    """
    found = shutil.which(name) or shutil.which(name + ".exe")
    if found:
        return found
    if sys.platform != "win32":
        return None

    candidates: list[Path] = []
    for env_name in ("LLVM_HOME", "LLVM_ROOT"):
        env_value = os.environ.get(env_name)
        if env_value:
            candidates.append(Path(env_value) / "bin" / f"{name}.exe")
    candidates.extend(
        [
            Path(r"C:\Program Files\LLVM\bin") / f"{name}.exe",
            Path(r"C:\Program Files (x86)\LLVM\bin") / f"{name}.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "LLVM" / "bin" / f"{name}.exe",
            PROJECT_ROOT / "tools" / "llvm" / "bin" / f"{name}.exe",
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def find_clang() -> str | None:
    return _find_tool("clang")


def find_opt() -> str | None:
    return _find_tool("opt")


def toolchain_available(name: str) -> bool:
    """判断 ``optimize`` / ``build`` 在当前机器上是否有可用实现。

    先查流水线内置的工具查找；若成员 C 的工具链封装已就位，再用它自己的
    ``find_tool`` 探测（覆盖 llvm-mingw 等非 PATH 安装，以及没有 ``opt.exe``
    时 ``clang -S -emit-llvm -O2`` 的回退路径）。这样 Web 与 CLI 的降级判断
    与成员 C 实际能力保持一致。
    """
    if name == "optimize":
        if find_opt() is not None:
            return True
    elif name == "build":
        if find_clang() is not None:
            return True
    else:
        return False

    entry = _toolchain_entry(name)
    if entry is None:
        return False
    module, _ = _import_module("src.codegen.toolchain")
    find_tool = getattr(module, "find_tool", None)
    if not callable(find_tool):
        return False
    if name == "optimize":
        return bool(find_tool("opt") or find_tool("clang"))
    return bool(find_tool("clang"))


def _run_command(
    command: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 120,
    input_text: str | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        input=input_text,
    )


def optimize_ir(ir_path: Path, out_path: Path) -> Path | None:
    """调用 ``opt -S -O2`` 生成优化后的 IR。

    优先调用成员 C 封装的 ``src.codegen.toolchain.optimize``；找不到再直接调用
    本机 ``opt``。返回优化文件路径；若本机没有 ``opt``，返回 None 并给出提示。
    """
    entry = _toolchain_entry("optimize")
    if entry is not None:
        try:
            result = entry(ir_path, out_path)
            if isinstance(result, (str, Path)) and Path(result).exists():
                return Path(result)
            if out_path.exists():
                return out_path
        except TypeError:
            pass

    opt_bin = find_opt()
    if opt_bin is None:
        return None

    completed = _run_command([opt_bin, "-S", "-O2", str(ir_path), "-o", str(out_path)])
    if completed.returncode != 0:
        raise CompileError(
            "代码优化",
            f"opt -S -O2 失败：{(completed.stderr or completed.stdout).strip()}",
            hint="可先用 --no-opt 跳过优化，检查原始 IR 是否合法。",
        )
    return out_path


def build_executable(ir_path: Path, exe_path: Path) -> Path:
    """调用 ``clang`` 把 IR 编译为本地可执行文件。"""
    entry = _toolchain_entry("build")
    if entry is not None:
        try:
            result = entry(ir_path, exe_path)
            if isinstance(result, (str, Path)) and Path(result).exists():
                return Path(result)
            if exe_path.exists():
                return exe_path
        except TypeError:
            pass

    clang_bin = find_clang()
    if clang_bin is None:
        raise ToolchainUnavailable(
            "机器码生成",
            "未找到 clang",
            hint="请安装 LLVM 并确保 clang 在 PATH 中；也可用 --no-build 只查看 LLVM IR。",
        )

    completed = _run_command([clang_bin, str(ir_path), "-o", str(exe_path)])
    if completed.returncode != 0:
        raise CompileError(
            "机器码生成",
            f"clang 编译失败：{(completed.stderr or completed.stdout).strip()}",
            hint="检查 IR 是否与目标平台匹配（Windows 建议使用 clang 默认的 x86_64-pc-windows-msvc 目标）。",
        )
    return exe_path


def run_executable(exe_path: Path, stdin_text: str = "", timeout: int = 15) -> dict[str, Any]:
    """运行生成的可执行文件，捕获标准输出与退出码。

    ``stdin_text`` 会原样喂给程序的 stdin，用来演示 ``read`` 语句；超时
    （例如演示程序里的死循环）返回 ``returncode=None``，不会卡死 Web 页面。
    """
    try:
        completed = _run_command(
            [str(exe_path)],
            cwd=exe_path.parent,
            timeout=timeout,
            input_text=stdin_text,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "ok": False,
            "stdout": (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
            "stderr": f"运行超时（>{timeout}s）",
            "returncode": None,
        }

    return {
        "ok": completed.returncode == 0,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "returncode": completed.returncode,
    }


# ---------------------------------------------------------------------------
# DFA 数据发现
# ---------------------------------------------------------------------------

def discover_dfa_file(out_dir: Path) -> Path | None:
    """在常见位置寻找成员 A 导出的 DFA 结构文件。"""
    candidates = [
        Path(out_dir) / "dfa.json",
        PROJECT_ROOT / "src" / "generated" / "mini_c_dfa.json",
        PROJECT_ROOT / "src" / "generated" / "dfa.json",
        PROJECT_ROOT / "output" / "dfa.json",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate

    generated_dir = PROJECT_ROOT / "src" / "generated"
    if generated_dir.exists():
        for candidate in sorted(generated_dir.glob("*dfa*.json")):
            return candidate
    return None


# ---------------------------------------------------------------------------
# 结果对象
# ---------------------------------------------------------------------------

@dataclass
class CompileResult:
    """一次完整编译的产物与状态。"""

    stem: str
    out_dir: Path
    tokens: list[dict[str, Any]] = field(default_factory=list)
    ast: Any = None
    ir: str = ""
    ir_opt: str | None = None
    exe_path: Path | None = None
    run_result: dict[str, Any] | None = None
    images: dict[str, Path] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)

    def paths(self) -> dict[str, str]:
        """返回相对输出目录的产物清单，供 CLI / Web 展示。"""
        mapping: dict[str, str] = {}
        for key, path in {
            "tokens": self.out_dir / "tokens.json",
            "ast": self.out_dir / "ast.json",
            "ir": self.out_dir / f"{self.stem}.ll",
            "ir_opt": self.out_dir / f"{self.stem}_opt.ll",
            "executable": self.exe_path,
        }.items():
            if path is not None and Path(path).exists():
                mapping[key] = str(path)
        for key, path in self.images.items():
            mapping[key] = str(path)
        return mapping


# ---------------------------------------------------------------------------
# 主流水线
# ---------------------------------------------------------------------------

def compile_source(
    source: str,
    out_dir: str | Path | None = None,
    stem: str = "program",
    *,
    do_opt: bool = True,
    do_build: bool = True,
    do_run: bool = False,
    stdin_text: str = "",
    render_formats: Iterable[str] = ("svg", "png"),
    dpi: int = 200,
) -> CompileResult:
    """编译一段 mini-C 源码并持久化全部中间产物。

    参数
    ----
    source:        mini-C 源码文本
    out_dir:       输出目录（默认 ``output/<stem>``）
    stem:          产物文件名前缀
    do_opt:        是否调用 ``opt -S -O2``
    do_build:      是否调用 ``clang`` 生成可执行文件
    do_run:        是否运行生成的可执行文件（需要 do_build）
    stdin_text:    ``do_run`` 时喂给程序的标准输入（对应 read 语句）
    render_formats: 可视化输出格式，缺省同时生成 SVG 与 PNG

    异常
    ----
    :class:`CompileError`（含 :class:`CompilerNotReady` / :class:`ToolchainUnavailable`）
    """
    started = time.perf_counter()
    out_dir = Path(out_dir) if out_dir else PROJECT_ROOT / "output" / stem
    out_dir.mkdir(parents=True, exist_ok=True)

    result = CompileResult(stem=stem, out_dir=out_dir)
    stages: dict[str, Any] = {}

    def mark(stage: str, started_at: float, **extra: Any) -> None:
        stages[stage] = {"ok": True, "ms": round((time.perf_counter() - started_at) * 1000, 1), **extra}

    (out_dir / "source.minic").write_text(source, encoding="utf-8")

    # ---- 1. 词法分析 -----------------------------------------------------
    began = time.perf_counter()
    try:
        raw_tokens = lex_source(source)
    except CompileError:
        raise
    except Exception as exc:  # 上游词法错误
        raise CompileError.from_exception("词法分析", exc) from exc

    result.tokens = normalize_tokens(raw_tokens)
    tokens_path = out_dir / "tokens.json"
    tokens_path.write_text(json.dumps(result.tokens, ensure_ascii=False, indent=2), encoding="utf-8")
    mark("lex", began, tokens=len(result.tokens))

    # ---- 2. 语法分析 -----------------------------------------------------
    began = time.perf_counter()
    try:
        ast = parse_tokens(raw_tokens)
    except CompileError:
        raise
    except Exception as exc:
        raise CompileError.from_exception("语法分析", exc) from exc

    result.ast = ast
    ast_json = to_jsonable(ast)
    ast_path = out_dir / "ast.json"
    ast_path.write_text(json.dumps(ast_json, ensure_ascii=False, indent=2), encoding="utf-8")
    mark("parse", began)

    # ---- 3. 语义分析 -----------------------------------------------------
    began = time.perf_counter()
    try:
        symbol_table = check_ast(ast)
        for warning in semantic_warnings(ast):
            if warning not in result.warnings:
                result.warnings.append(warning)
        if symbol_table is not None:
            (out_dir / "symbols.json").write_text(
                json.dumps(to_jsonable(symbol_table), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except CompileError:
        raise
    except Exception as exc:
        raise CompileError.from_exception("语义分析", exc) from exc
    mark("semantics", began)

    # ---- 4. LLVM IR 生成 -------------------------------------------------
    began = time.perf_counter()
    try:
        ir_text = generate_ir(ast)
    except CompileError:
        raise
    except Exception as exc:
        raise CompileError.from_exception("代码生成", exc) from exc

    result.ir = ir_text
    ir_path = out_dir / f"{stem}.ll"
    ir_path.write_text(ir_text, encoding="utf-8")
    mark("codegen", began, bytes=len(ir_text.encode("utf-8")))

    # ---- 5. 优化与机器码（可选，缺工具链时降级为警告） ---------------------
    if do_opt:
        began = time.perf_counter()
        if not toolchain_available("optimize"):
            result.warnings.append("未找到 opt/clang 工具链，已跳过 -O2 优化，仅保留原始 IR。")
            stages["opt"] = {"ok": False, "reason": "opt not found"}
        else:
            try:
                opt_path = optimize_ir(ir_path, out_dir / f"{stem}_opt.ll")
                if opt_path and opt_path.exists():
                    result.ir_opt = opt_path.read_text(encoding="utf-8")
                    mark("opt", began)
            except CompileError as exc:
                result.warnings.append(exc.format())
                stages["opt"] = {"ok": False, "reason": exc.message}

    if do_build and result.ir_opt is not None:
        began = time.perf_counter()
        exe_name = f"{stem}.exe" if sys.platform == "win32" else stem
        if not toolchain_available("build"):
            result.warnings.append("未找到 clang 工具链，已跳过机器码生成，仅保留 LLVM IR。")
            stages["build"] = {"ok": False, "reason": "clang not found"}
        else:
            try:
                result.exe_path = build_executable(out_dir / f"{stem}_opt.ll", out_dir / exe_name)
                mark("build", began, executable=result.exe_path.name)
            except CompileError as exc:
                result.warnings.append(exc.format())
                stages["build"] = {"ok": False, "reason": exc.message}

    if do_run and result.exe_path is not None:
        began = time.perf_counter()
        result.run_result = run_executable(result.exe_path, stdin_text)
        (out_dir / "run_stdout.txt").write_text(
            (result.run_result.get("stdout") or "") + (result.run_result.get("stderr") or ""),
            encoding="utf-8",
        )
        mark("run", began, returncode=result.run_result.get("returncode"))
    elif do_run:
        result.warnings.append("可执行文件未生成，跳过运行。")

    # ---- 6. 可视化 -------------------------------------------------------
    began = time.perf_counter()
    images: dict[str, Path] = {}
    try:
        ast_render = render_ast(
            ast,
            out_dir,
            "ast",
            options=AstDotOptions(title="mini-C AST", dpi=dpi),
            formats=render_formats,
            dpi=dpi,
        )
        if ast_render.outputs:
            images.update({f"ast_{fmt}": path for fmt, path in ast_render.outputs.items()})
        else:
            images["ast_dot"] = ast_render.dot_path
        if ast_render.fallback:
            result.warnings.append(
                "未找到 Graphviz（dot），已用内置简化渲染输出 AST SVG；"
                "安装 Graphviz 后会自动改用 dot 输出标准布局。"
            )
        elif ast_render.error:
            result.warnings.append(ast_render.error)
    except Exception as exc:  # 可视化失败不应影响编译结果
        result.warnings.append(f"AST 可视化失败：{exc}")
    mark("viz_ast", began)

    dfa_file = discover_dfa_file(out_dir)
    if dfa_file is not None:
        began = time.perf_counter()
        try:
            bundle = load_dfa_bundle(dfa_file)
            for name, dfa, title in (
                ("dfa_before", bundle.before, "DFA (subset construction)"),
                ("dfa_min", bundle.after, "DFA (minimized)"),
            ):
                if dfa is None:
                    continue
                rendered = render_dfa(
                    dfa,
                    out_dir,
                    name,
                    title=title,
                    formats=render_formats,
                    dpi=dpi,
                )
                if rendered.outputs:
                    images.update({f"{name}_{fmt}": path for fmt, path in rendered.outputs.items()})
                else:
                    images[f"{name}_dot"] = rendered.dot_path
                if rendered.fallback:
                    result.warnings.append(
                        f"{name}: 未找到 Graphviz，已用内置简化渲染输出 SVG。"
                    )
                elif rendered.error:
                    result.warnings.append(rendered.error)
            mark("viz_dfa", began, source=str(dfa_file))
        except Exception as exc:
            result.warnings.append(f"DFA 可视化失败：{exc}")

    result.images = images

    # ---- 7. 报告 ---------------------------------------------------------
    stages["total"] = {"ok": True, "ms": round((time.perf_counter() - started) * 1000, 1)}
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "stem": stem,
        "source_file": str(out_dir / "source.minic"),
        "python": sys.version.split()[0],
        "graphviz_dot": find_dot(),
        "clang": find_clang(),
        "opt": find_opt(),
        "stages": stages,
        "warnings": result.warnings,
        "artifacts": {key: Path(path).relative_to(out_dir).as_posix() for key, path in result.paths().items()},
        "run": result.run_result,
    }
    result.report = report
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


# ---------------------------------------------------------------------------
# 生成器入口（成员 A / B 的生成器）
# ---------------------------------------------------------------------------

def _generate(kind: str, rules_path: Path, output_path: Path) -> Path:
    modules, names = _GENERATOR_CANDIDATES[kind]
    for module_name in modules:
        module, _ = _import_module(module_name)
        if module is None:
            continue
        for name in names:
            entry = getattr(module, name, None)
            if not callable(entry):
                continue
            try:
                outcome = entry(rules_path, output_path)
            except TypeError:
                outcome = entry(rules_path=str(rules_path), output_path=str(output_path))
            if isinstance(outcome, (str, Path)) and Path(outcome).exists():
                return Path(outcome)
            if output_path.exists():
                return output_path

    raise CompilerNotReady(
        f"{kind} 生成器",
        f"src/{kind}_gen/ 的 generate({'rules_path, output_path'})",
        hint="该成员尚未提交生成器代码；可先运行 `python -m src.cli doctor` 查看模块状态。",
    )


def generate_lexer(rules_path: str | Path, output_path: str | Path) -> Path:
    """运行成员 A 的生成器，产出独立词法分析器。"""
    return _generate("lexer", Path(rules_path), Path(output_path))


def generate_parser(rules_path: str | Path, output_path: str | Path) -> Path:
    """运行成员 B 的生成器，产出独立语法分析器。"""
    return _generate("parser", Path(rules_path), Path(output_path))


# ---------------------------------------------------------------------------
# 环境自检
# ---------------------------------------------------------------------------

def probe_environment() -> list[dict[str, Any]]:
    """收集各组件状态，供 ``python -m src.cli doctor`` 与 Web 健康检查使用。"""
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, hint: str = "") -> None:
        checks.append({"name": name, "ok": ok, "detail": detail, "hint": hint})

    add("Python", sys.version_info >= (3, 10), sys.version.split()[0], "需要 Python 3.10+")
    add("词法规则", (PROJECT_ROOT / "rules" / "minic.lex").exists(), "rules/minic.lex")
    add("语法规则", (PROJECT_ROOT / "rules" / "minic.cfg").exists(), "rules/minic.cfg")
    add("词法生成器", has_generator("lexer"), "src/lexer_gen/", "等待成员 A 提交生成器")
    add("语法生成器", has_generator("parser"), "src/parser_gen/", "等待成员 B 提交生成器")
    add("词法分析器", has_stage("lexer"), "src/generated/mini_c_lexer.py", "等待成员 A 提交生成器与产物")
    add("语法分析器", has_stage("parser"), "src/generated/mini_c_parser.py", "等待成员 B 提交生成器与产物")
    add("语义分析", has_stage("semantics"), "src/semantics/", "等待成员 C 提交")
    add("LLVM IR 生成", has_stage("codegen"), "src/codegen/", "等待成员 C 提交")

    dot = find_dot()
    add("Graphviz dot", dot is not None, dot or "未安装", "安装 Graphviz 后可渲染 SVG/PNG")
    clang = find_clang()
    add("clang", clang is not None, clang or "未安装", "安装 LLVM 后可生成可执行文件")
    opt = find_opt()
    add("opt", opt is not None, opt or "未安装", "安装 LLVM 后可演示 O2 优化")

    return checks
