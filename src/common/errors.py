"""统一异常体系。

所有编译阶段错误都携带源码位置（行、列，均为 1-based），
CLI 与 Web 端可以用一致的方式格式化展示。
"""

from __future__ import annotations


class CompilerError(Exception):
    """所有编译阶段错误的基类。"""

    def __init__(self, message: str, line: int = 0, col: int = 0) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col

    def __str__(self) -> str:
        if self.line > 0 and self.col > 0:
            return f"第 {self.line} 行 第 {self.col} 列: {self.message}"
        return self.message


class LexicalError(CompilerError):
    """词法错误：非法字符、未闭合注释等。"""


class ParserError(CompilerError):
    """语法错误。

    使用 ParserError 而不是 SyntaxError，避免遮蔽 Python 内置异常；
    同时提供 SyntaxError 别名便于与 AGENTS 中的术语对应。
    """


# 语义等价别名：from src.common.errors import SyntaxError
SyntaxError = ParserError


class SemanticError(CompilerError):
    """语义错误：未声明变量、同作用域重复声明等。"""


class CodegenError(CompilerError):
    """代码生成错误：AST 未经语义标注、不支持的节点类型等。"""
