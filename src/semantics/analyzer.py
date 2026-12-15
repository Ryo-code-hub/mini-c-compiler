"""语义分析：块级作用域检查与变量名解析。

分析阶段会遍历整棵 AST，并把解析结果回填到节点的 ``fields["llvm_name"]``：

- VarDecl    -> 声明出的唯一 IR 名
- Ident      -> 该引用指向的变量 IR 名（遵循内层遮蔽外层）
- AssignStmt -> 赋值目标的 IR 名
- ReadStmt   -> read 目标的 IR 名

代码生成器依赖这些标注；如果直接把未标注的 AST 交给 IR 生成器，
会抛出 CodegenError 提示先执行语义分析。

错误策略：遇到第一个语义错误立即抛出 SemanticError（带行列号），
便于 CLI 精准定位；除零只记录到 ``warnings``，不中断编译。
"""

from __future__ import annotations

from ..common.ast_nodes import ASTNode
from ..common.errors import SemanticError
from .symbol_table import ScopeStack, SymbolInfo

_ARITH_OPS = {"+", "-", "*", "/"}
_REL_OPS = {"<", ">", "==", "!=", "<=", ">="}


class SemanticAnalyzer:
    """深度优先遍历 AST 的语义检查器。"""

    def __init__(self) -> None:
        self.scopes = ScopeStack()
        self.warnings: list[str] = []
        #: 按声明顺序记录所有变量，供 symbols.json 导出。
        self.symbols: list[SymbolInfo] = []

    # ------------------------------------------------------------------
    # 对外入口
    # ------------------------------------------------------------------
    def analyze(self, program: ASTNode) -> ASTNode:
        """检查整个程序并回填 llvm_name 标注，返回同一个 AST。"""
        if program.node_type != "Program":
            raise SemanticError(
                f"AST 根节点必须是 Program，实际为 {program.node_type}",
                program.line,
                program.col,
            )

        self.symbols = []
        self.scopes.push()  # 全局作用域 s1
        for statement in program.child_list("statements"):
            self.visit_statement(statement)
        self.scopes.pop()
        return program

    def symbol_table(self) -> list[dict[str, object]]:
        """导出所有已声明变量，供 output/symbols.json 使用。"""
        return [
            {
                "name": info.name,
                "type": info.type,
                "scope_id": info.scope_id,
                "llvm_name": info.llvm_name,
                "line": info.line,
                "col": info.col,
            }
            for info in self.symbols
        ]

    # ------------------------------------------------------------------
    # 语句
    # ------------------------------------------------------------------
    def visit_statement(self, node: ASTNode) -> None:
        handler = {
            "CompoundStmt": self._visit_compound,
            "VarDecl": self._visit_var_decl,
            "AssignStmt": self._visit_assign,
            "IfStmt": self._visit_if,
            "WhileStmt": self._visit_while,
            "ReadStmt": self._visit_read,
            "WriteStmt": self._visit_write,
        }.get(node.node_type)

        if handler is None:
            raise SemanticError(
                f"语义分析遇到不支持的语句节点 '{node.node_type}'",
                node.line,
                node.col,
            )
        handler(node)

    def _visit_compound(self, node: ASTNode) -> None:
        """复合语句：压入新作用域，处理完再弹出。"""
        self.scopes.push()
        for statement in node.child_list("statements"):
            self.visit_statement(statement)
        self.scopes.pop()

    def _visit_var_decl(self, node: ASTNode) -> None:
        name = str(node.fields.get("name", ""))
        if self.scopes.lookup_current(name) is not None:
            raise SemanticError(
                f"同一作用域内重复声明变量 '{name}'", node.line, node.col
            )

        info = self.scopes.declare(name, node.line, node.col)
        node.fields["llvm_name"] = info.llvm_name
        self.symbols.append(info)

        initializer = node.child("init")
        if initializer is not None:
            self.visit_expression(initializer)

    def _visit_assign(self, node: ASTNode) -> None:
        info = self._resolve_variable(str(node.fields.get("name", "")), node)
        node.fields["llvm_name"] = info.llvm_name

        value = node.child("value")
        if value is None:
            raise SemanticError("赋值语句缺少右值表达式", node.line, node.col)
        self.visit_expression(value)

    def _visit_if(self, node: ASTNode) -> None:
        cond = node.child("cond")
        then_stmt = node.child("then_stmt")
        if cond is None or then_stmt is None:
            raise SemanticError("if 语句缺少条件或分支体", node.line, node.col)

        self.visit_expression(cond)
        self.visit_statement(then_stmt)

        else_stmt = node.child("else_stmt")
        if else_stmt is not None:
            self.visit_statement(else_stmt)

    def _visit_while(self, node: ASTNode) -> None:
        cond = node.child("cond")
        body = node.child("body")
        if cond is None or body is None:
            raise SemanticError("while 语句缺少条件或循环体", node.line, node.col)

        self.visit_expression(cond)
        self.visit_statement(body)

    def _visit_read(self, node: ASTNode) -> None:
        info = self._resolve_variable(str(node.fields.get("name", "")), node)
        node.fields["llvm_name"] = info.llvm_name

    def _visit_write(self, node: ASTNode) -> None:
        value = node.child("value")
        if value is None:
            raise SemanticError("write 语句缺少输出表达式", node.line, node.col)
        self.visit_expression(value)

    # ------------------------------------------------------------------
    # 表达式
    # ------------------------------------------------------------------
    def visit_expression(self, node: ASTNode) -> None:
        if node.node_type == "Number":
            value = node.fields.get("value")
            if not isinstance(value, int):
                raise SemanticError("整型常量节点的 value 必须是整数", node.line, node.col)
            return

        if node.node_type == "Ident":
            info = self._resolve_variable(str(node.fields.get("name", "")), node)
            node.fields["llvm_name"] = info.llvm_name
            return

        if node.node_type == "BinaryExpr":
            op = str(node.fields.get("op", ""))
            if op not in _ARITH_OPS:
                raise SemanticError(f"未知的算术运算符 '{op}'", node.line, node.col)
            left = node.child("left")
            right = node.child("right")
            if left is None or right is None:
                raise SemanticError("二元表达式缺少操作数", node.line, node.col)
            self.visit_expression(left)
            self.visit_expression(right)
            if op == "/" and right.node_type == "Number" and right.fields.get("value") == 0:
                self.warnings.append(
                    f"第 {node.line} 行 第 {node.col} 列: "
                    "检测到除以常量 0，运行时可能报错"
                )
            return

        if node.node_type == "RelExpr":
            op = str(node.fields.get("op", ""))
            if op not in _REL_OPS:
                raise SemanticError(f"未知的关系运算符 '{op}'", node.line, node.col)
            left = node.child("left")
            right = node.child("right")
            if left is None or right is None:
                raise SemanticError("关系表达式缺少操作数", node.line, node.col)
            self.visit_expression(left)
            self.visit_expression(right)
            return

        raise SemanticError(
            f"语义分析遇到不支持的表达式节点 '{node.node_type}'",
            node.line,
            node.col,
        )

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    def _resolve_variable(self, name: str, node: ASTNode) -> SymbolInfo:
        """从内向外查找变量，找不到则报告“未声明即使用”。"""
        if not name:
            raise SemanticError("变量名不能为空", node.line, node.col)
        info = self.scopes.lookup(name)
        if info is None:
            raise SemanticError(f"变量 '{name}' 未声明即使用", node.line, node.col)
        return info
