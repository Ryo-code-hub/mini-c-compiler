"""pytest 共享夹具与测试替身。

为什么要“测试替身”？
-------------------
成员 D 负责集成与测试，但不能替成员 A/B/C 提交实现，也不能在测试里伪造他们的
代码。这里的 :func:`install_fake_compiler` 只在**测试进程内**向 ``sys.modules``
注入符合 AGENTS.md 契约的最小实现，用来验证：

1. D 的流水线是否按契约调用各阶段；
2. Token / AST / 报告是否按约定落盘；
3. 上游异常是否被正确转换成带行列号的统一错误。

真实联调时不需要这些替身，直接跑 ``python -m src.cli doctor`` 即可。
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # 支持直接 `pytest tests/` 而不安装包
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------

@dataclass
class FakeToken:
    """符合 Token 契约的最小对象（type/value/line/col）。"""

    type: str
    value: str
    line: int
    col: int


class FakeCompileError(Exception):
    """模拟成员 A/B/C 抛出的带位置错误。"""

    def __init__(self, message: str, line: int | None = None, col: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col


SAMPLE_IR = """\
; ModuleID = 'mini-c'
source_filename = "mini-c"

declare i32 @printf(i8*, ...)
declare i32 @scanf(i8*, ...)

define i32 @main() {
entry:
  %n = alloca i32
  store i32 3, i32* %n
  %0 = load i32, i32* %n
  ret i32 0
}
"""


def sample_tokens() -> list[FakeToken]:
    return [
        FakeToken("INT", "int", 1, 1),
        FakeToken("IDENT", "n", 1, 5),
        FakeToken("SEMI", ";", 1, 6),
        FakeToken("IDENT", "n", 2, 1),
        FakeToken("ASSIGN", "=", 2, 3),
        FakeToken("NUMBER", "3", 2, 5),
        FakeToken("SEMI", ";", 2, 6),
    ]


def sample_ast() -> dict[str, Any]:
    """返回一棵新树（每次调用都重新构造，避免测试之间互相污染）。"""
    return {
        "node_type": "Program",
        "line": 1,
        "col": 1,
        "children": [
            {"node_type": "VarDecl", "name": "n", "line": 1, "col": 1},
            {
                "node_type": "AssignStmt",
                "name": "n",
                "line": 2,
                "col": 1,
                "value": {"node_type": "Number", "value": 3, "line": 2, "col": 5},
            },
        ],
    }


# ---------------------------------------------------------------------------
# 注入替身模块
# ---------------------------------------------------------------------------

def _module(name: str, **attributes: Any) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    return module


def install_fake_compiler(
    monkeypatch: pytest.MonkeyPatch,
    *,
    lexer: Callable[[str], Any] | None = None,
    parser: Callable[[Any], Any] | None = None,
    semantics: Callable[[Any], Any] | None = None,
    codegen: Callable[[Any], str] | None = None,
) -> dict[str, types.ModuleType]:
    """把符合契约的假词法/语法/语义/代码生成模块挂到 ``sys.modules`` 上。

    返回注入的模块字典，方便单个测试再改其中的函数。
    """
    lexer_module = _module("src.generated.mini_c_lexer")
    lexer_module.tokenize = lexer or (lambda source: sample_tokens())

    parser_module = _module("src.generated.mini_c_parser")
    parser_module.parse = parser or (lambda tokens: sample_ast())

    semantics_module = _module("src.semantics")
    semantics_module.check = semantics or (lambda ast: {"scopes": [{"n": "int"}]})

    codegen_module = _module("src.codegen")
    codegen_module.generate = codegen or (lambda ast: SAMPLE_IR)

    modules = {
        "lexer": lexer_module,
        "parser": parser_module,
        "semantics": semantics_module,
        "codegen": codegen_module,
    }
    for module in modules.values():
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return modules


@pytest.fixture
def fake_compiler(monkeypatch: pytest.MonkeyPatch) -> dict[str, types.ModuleType]:
    """默认替身：词法返回 7 个 Token、语法返回小 AST、语义通过、代码生成返回 IR。"""
    return install_fake_compiler(monkeypatch)
