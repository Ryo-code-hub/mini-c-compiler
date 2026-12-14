"""团队共享基础数据模型（Token 与统一编译异常）。

本包由成员 A/B/C/D 共同依赖，遵循 ``docs/接口说明.md`` 中的共享契约：
- :class:`Token`：词法分析器输出的单词符号内部表达；
- :class:`CompilerError` 及其子类：词法、语法、语义、代码生成阶段的统一异常体系。
"""

from .errors import (
    CodegenError,
    CompilerError,
    LexicalError,
    ParserError,
    SemanticError,
    SyntaxError,
)
from .token import EOF_TOKEN_TYPE, Token, make_eof

__all__ = [
    "CodegenError",
    "CompilerError",
    "EOF_TOKEN_TYPE",
    "LexicalError",
    "ParserError",
    "SemanticError",
    "SyntaxError",
    "Token",
    "make_eof",
]
