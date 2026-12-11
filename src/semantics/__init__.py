"""语义分析模块入口。"""

from __future__ import annotations

from ..common.ast_nodes import ASTNode
from .analyzer import SemanticAnalyzer
from .symbol_table import ScopeStack, SymbolInfo


def check(program: ASTNode) -> list[dict[str, object]]:
    """成员 D 的流水线约定入口：语义检查并返回符号表。

    检查过程会把 ``llvm_name`` 回填到 AST 节点上，因此返回值只是
    给 ``output/symbols.json`` 展示用的符号摘要，代码生成仍然使用 AST。
    """
    analyzer = SemanticAnalyzer()
    analyzer.analyze(program)
    return analyzer.symbol_table()


__all__ = ["SemanticAnalyzer", "ScopeStack", "SymbolInfo", "check"]
