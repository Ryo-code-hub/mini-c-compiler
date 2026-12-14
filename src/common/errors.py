"""编译全流程统一异常体系（词法 / 语法 / 语义 / 代码生成）。

契约约定（见 ``docs/接口说明.md`` §3）：
- ``message`` 保存纯错误描述，``line`` / ``col`` 保存 1-based 出错位置；
- ``str(exc)`` 带位置格式化，便于单独运行分析器时直接阅读；
- 成员 D 的 ``src/pipeline.py`` 会读取 ``exc.message``、``exc.line``、``exc.col``
  并统一包装为 ``CompileError``。
"""

from __future__ import annotations


class CompilerError(Exception):
    """所有编译阶段错误的基类。"""

    stage: str = "编译错误"

    def __init__(
        self,
        message: str,
        line: int | None = None,
        col: int | None = None,
    ) -> None:
        self.message = message
        self.line = line
        self.col = col
        super().__init__(self.format())

    def format(self) -> str:
        """格式化为可读的单行错误提示。"""
        if self.line is not None and self.col is not None and self.line > 0:
            return f"[{self.stage}] 第 {self.line} 行第 {self.col} 列：{self.message}"
        if self.line is not None and self.line > 0:
            return f"[{self.stage}] 第 {self.line} 行：{self.message}"
        return f"[{self.stage}] {self.message}"

    def __str__(self) -> str:
        return self.format()


class LexicalError(CompilerError):
    """词法分析错误（如非法字符、未闭合多行注释）。"""

    stage = "词法分析"


class ParserError(CompilerError):
    """语法分析错误（避免遮蔽 Python 内置 SyntaxError）。"""

    stage = "语法分析"


# 语义等价别名：from src.common.errors import SyntaxError
SyntaxError = ParserError


class SemanticError(CompilerError):
    """语义分析错误（如变量未声明、重复声明、除零错误）。"""

    stage = "语义分析"


class CodegenError(CompilerError):
    """代码生成错误（如 AST 未经语义标注、不支持的节点类型）。"""

    stage = "代码生成"
