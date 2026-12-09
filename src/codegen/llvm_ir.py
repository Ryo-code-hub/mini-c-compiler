"""AST -> 文本格式 LLVM IR。

设计要点（对应 AGENTS.md 第 3.3 节）：

- 所有变量 ``alloca i32`` 统一放在 ``entry`` 基本块开头，初值缺失时补 0；
- 变量名使用语义分析回填的 ``llvm_name``（如 ``%x_s1``），实现遮蔽隔离；
- 所有表达式统一为 i32；关系表达式先 ``icmp`` 再 ``zext`` 成 i32；
- ``if``/``while`` 的条件统一用 ``icmp ne i32 %v, 0`` 转成 i1；
- ``read`` -> ``scanf("%d", &x)``，``write`` -> ``printf("%d\\n", e)``；
- 采用 opaque pointer（``ptr``）写法，兼容 LLVM 15 及以上的 clang/opt。

函数 ``compile_to_ir`` 是给集成方（成员 D 的 CLI）用的一步到位接口：
先做语义分析，再生成 IR。
"""

from __future__ import annotations

from ..common.ast_nodes import ASTNode
from ..common.errors import CodegenError
from ..semantics.analyzer import SemanticAnalyzer
from .ir_builder import IRBuilder

_BINARY_OPCODES = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "/": "sdiv",
}

_REL_PREDICATES = {
    "<": "slt",
    ">": "sgt",
    "==": "eq",
    "!=": "ne",
    "<=": "sle",
    ">=": "sge",
}

_HEADER = """; 由 mini-C 编译器（成员 C）生成的 LLVM IR
source_filename = "mini-c"

@.fmt_int = private unnamed_addr constant [3 x i8] c"%d\\00"
@.fmt_int_nl = private unnamed_addr constant [4 x i8] c"%d\\0A\\00"

declare i32 @printf(ptr, ...)
declare i32 @scanf(ptr, ...)
"""


class LLVMIRGenerator:
    """把已完成语义标注的 AST 转成 LLVM IR 文本。"""

    def __init__(self) -> None:
        self.builder = IRBuilder()
        self._allocas: list[str] = []

    # ------------------------------------------------------------------
    # 对外入口
    # ------------------------------------------------------------------
    def generate(self, program: ASTNode) -> str:
        if program.node_type != "Program":
            raise CodegenError(
                f"IR 生成的 AST 根节点必须是 Program，实际为 {program.node_type}",
                program.line,
                program.col,
            )

        for statement in program.child_list("statements"):
            self._gen_statement(statement)

        lines: list[str] = [_HEADER, "define i32 @main() {", "entry:"]
        lines.extend(f"  {line}" for line in self._allocas)
        lines.extend(f"  {line}" for line in self.builder.lines)
        lines.append("  ret i32 0")
        lines.append("}")
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------
    # 语句
    # ------------------------------------------------------------------
    def _gen_statement(self, node: ASTNode) -> None:
        handler = {
            "CompoundStmt": self._gen_compound,
            "VarDecl": self._gen_var_decl,
            "AssignStmt": self._gen_assign,
            "IfStmt": self._gen_if,
            "WhileStmt": self._gen_while,
            "ReadStmt": self._gen_read,
            "WriteStmt": self._gen_write,
        }.get(node.node_type)

        if handler is None:
            raise CodegenError(
                f"IR 生成遇到不支持的语句节点 '{node.node_type}'",
                node.line,
                node.col,
            )
        handler(node)

    def _gen_compound(self, node: ASTNode) -> None:
        for statement in node.child_list("statements"):
            self._gen_statement(statement)

    def _gen_var_decl(self, node: ASTNode) -> None:
        name = self._llvm_name(node)
        self._allocas.append(f"%{name} = alloca i32")

        initializer = node.child("init")
        if initializer is None:
            # 未显式初始化时补 0，避免读到未定义值。
            self.builder.emit(f"store i32 0, ptr %{name}")
            return

        value = self._gen_expression(initializer)
        self.builder.emit(f"store i32 {value}, ptr %{name}")

    def _gen_assign(self, node: ASTNode) -> None:
        name = self._llvm_name(node)
        value_node = self._require_child(node, "value")
        value = self._gen_expression(value_node)
        self.builder.emit(f"store i32 {value}, ptr %{name}")

    def _gen_read(self, node: ASTNode) -> None:
        name = self._llvm_name(node)
        result = self.builder.new_temp()
        self.builder.emit(
            f"{result} = call i32 (ptr, ...) @scanf(ptr @.fmt_int, ptr %{name})"
        )

    def _gen_write(self, node: ASTNode) -> None:
        value = self._gen_expression(self._require_child(node, "value"))
        result = self.builder.new_temp()
        self.builder.emit(
            f"{result} = call i32 (ptr, ...) @printf(ptr @.fmt_int_nl, i32 {value})"
        )

    def _gen_if(self, node: ASTNode) -> None:
        cond = self._gen_condition(self._require_child(node, "cond"))
        then_label = self.builder.new_label("then")
        else_label = self.builder.new_label("else")
        end_label = self.builder.new_label("endif")

        self.builder.emit(
            f"br i1 {cond}, label %{then_label}, label %{else_label}"
        )

        self.builder.emit(f"{then_label}:")
        self._gen_statement(self._require_child(node, "then_stmt"))
        self.builder.emit(f"br label %{end_label}")

        self.builder.emit(f"{else_label}:")
        else_stmt = node.child("else_stmt")
        if else_stmt is not None:
            self._gen_statement(else_stmt)
        self.builder.emit(f"br label %{end_label}")

        self.builder.emit(f"{end_label}:")

    def _gen_while(self, node: ASTNode) -> None:
        cond_label = self.builder.new_label("while.cond")
        body_label = self.builder.new_label("while.body")
        end_label = self.builder.new_label("while.end")

        self.builder.emit(f"br label %{cond_label}")

        self.builder.emit(f"{cond_label}:")
        cond = self._gen_condition(self._require_child(node, "cond"))
        self.builder.emit(
            f"br i1 {cond}, label %{body_label}, label %{end_label}"
        )

        self.builder.emit(f"{body_label}:")
        self._gen_statement(self._require_child(node, "body"))
        self.builder.emit(f"br label %{cond_label}")

        self.builder.emit(f"{end_label}:")

    # ------------------------------------------------------------------
    # 表达式
    # ------------------------------------------------------------------
    def _gen_expression(self, node: ASTNode) -> str:
        """返回一个 i32 值：要么是常量文本，要么是 SSA 临时值名。"""
        if node.node_type == "Number":
            value = node.fields.get("value")
            if not isinstance(value, int):
                raise CodegenError("整型常量节点缺少整数 value", node.line, node.col)
            return str(value)

        if node.node_type == "Ident":
            name = self._llvm_name(node)
            result = self.builder.new_temp()
            self.builder.emit(f"{result} = load i32, ptr %{name}")
            return result

        if node.node_type == "BinaryExpr":
            op = str(node.fields.get("op", ""))
            opcode = _BINARY_OPCODES.get(op)
            if opcode is None:
                raise CodegenError(f"未知的算术运算符 '{op}'", node.line, node.col)
            left = self._gen_expression(self._require_child(node, "left"))
            right = self._gen_expression(self._require_child(node, "right"))
            result = self.builder.new_temp()
            self.builder.emit(f"{result} = {opcode} i32 {left}, {right}")
            return result

        if node.node_type == "RelExpr":
            op = str(node.fields.get("op", ""))
            predicate = _REL_PREDICATES.get(op)
            if predicate is None:
                raise CodegenError(f"未知的关系运算符 '{op}'", node.line, node.col)
            left = self._gen_expression(self._require_child(node, "left"))
            right = self._gen_expression(self._require_child(node, "right"))
            cmp_result = self.builder.new_temp()
            self.builder.emit(f"{cmp_result} = icmp {predicate} i32 {left}, {right}")
            # 关系结果统一扩展为 i32，方便参与算术和赋值。
            result = self.builder.new_temp()
            self.builder.emit(f"{result} = zext i1 {cmp_result} to i32")
            return result

        raise CodegenError(
            f"IR 生成遇到不支持的表达式节点 '{node.node_type}'",
            node.line,
            node.col,
        )

    def _gen_condition(self, node: ASTNode) -> str:
        """把任意 i32 表达式转成 i1 条件（与 0 比较）。"""
        value = self._gen_expression(node)
        result = self.builder.new_temp()
        self.builder.emit(f"{result} = icmp ne i32 {value}, 0")
        return result

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    def _llvm_name(self, node: ASTNode) -> str:
        name = node.fields.get("llvm_name")
        if not isinstance(name, str) or not name:
            raise CodegenError(
                "节点缺少 llvm_name 标注，请先执行语义分析",
                node.line,
                node.col,
            )
        return name

    def _require_child(self, node: ASTNode, name: str) -> ASTNode:
        child = node.child(name)
        if child is None:
            raise CodegenError(
                f"{node.node_type} 节点缺少字段 '{name}'",
                node.line,
                node.col,
            )
        return child


def compile_to_ir(program: ASTNode) -> tuple[str, list[str]]:
    """先语义分析再生成 IR，返回 (IR 文本, 语义告警列表)。"""
    analyzer = SemanticAnalyzer()
    analyzer.analyze(program)
    ir = LLVMIRGenerator().generate(program)
    return ir, analyzer.warnings
