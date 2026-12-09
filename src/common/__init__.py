"""共享数据契约：Token、AST 节点与统一异常。

四个模块（词法生成器、语法生成器、语义与后端、可视化集成）都依赖本包，
修改其中任何字段前请先与队友确认。
"""

from .ast_nodes import ASTNode
from .errors import (
    CodegenError,
    CompilerError,
    LexicalError,
    ParserError,
    SemanticError,
    SyntaxError,
)
from .token import Token

__all__ = [
    "ASTNode",
    "Token",
    "CompilerError",
    "LexicalError",
    "ParserError",
    "SyntaxError",
    "SemanticError",
    "CodegenError",
]
