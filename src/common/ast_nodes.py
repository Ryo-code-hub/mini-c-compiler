"""统一的 AST 节点结构。

设计原则（与 AGENTS.md 4.2 节一致）：

- 每个节点只有 ``node_type``、业务字段 ``fields`` 和源码位置 ``line``/``col``；
- 业务字段统一放在 ``fields`` 字典里（如 ``op``、``name``、``value``、``statements``）；
- ``to_dict()`` / ``from_dict()`` 负责与 output/ast.json 互转；
- 语义分析会把解析出的变量名回填到 ``fields["llvm_name"]``，代码生成直接读取。

mini-C 使用的节点类型与字段：

================================  ==========================================
node_type                          fields
================================  ==========================================
Program                            statements: list[ASTNode]
CompoundStmt                       statements: list[ASTNode]
VarDecl                            name: str, init: ASTNode | None
AssignStmt                         name: str, value: ASTNode
IfStmt                             cond, then_stmt, else_stmt: ASTNode | None
WhileStmt                          cond, body
ReadStmt                           name: str
WriteStmt                          value: ASTNode
BinaryExpr                         op: + - * /, left, right
RelExpr                            op: < > == != <= >=, left, right
Number                             value: int
Ident                              name: str
================================  ==========================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: 字段别名：可视化等外部模块可能使用更短的字段名。
#: 只做只读代理，不改变真实存储的字段名。
_FIELD_ALIASES = {
    "then": "then_stmt",
    "else": "else_stmt",
}


def _encode_value(value: Any) -> Any:
    """递归地把 fields 中的 ASTNode/list 转成 JSON 可序列化结构。"""
    if isinstance(value, ASTNode):
        return value.to_dict()
    if isinstance(value, list):
        return [_encode_value(item) for item in value]
    return value


def _decode_value(value: Any) -> Any:
    """递归地把 JSON 字典还原为 ASTNode（识别带 node_type 的字典）。"""
    if isinstance(value, dict) and "node_type" in value:
        return ASTNode.from_dict(value)
    if isinstance(value, list):
        return [_decode_value(item) for item in value]
    return value


@dataclass
class ASTNode:
    """语言无关的抽象语法树节点。"""

    node_type: str
    line: int = 0
    col: int = 0
    fields: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # 序列化 / 反序列化
    # ------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """输出扁平字典：node_type、line、col 加上业务字段。"""
        data: dict[str, Any] = {
            "node_type": self.node_type,
            "line": self.line,
            "col": self.col,
        }
        for key, value in self.fields.items():
            data[key] = _encode_value(value)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ASTNode":
        """从 JSON 字典还原节点（递归处理子节点）。"""
        fields = {
            key: _decode_value(value)
            for key, value in data.items()
            if key not in ("node_type", "line", "col")
        }
        return cls(
            node_type=str(data["node_type"]),
            line=int(data.get("line", 0)),
            col=int(data.get("col", 0)),
            fields=fields,
        )

    # ------------------------------------------------------------------
    # 便捷访问
    # ------------------------------------------------------------------
    def __getattr__(self, name: str) -> Any:
        """把 ``fields`` 中的业务字段代理成属性访问。

        这样既支持 ``node.fields["name"]``，也支持 ``node.name``；
        可视化模块（成员 D）按属性遍历子节点时无需了解 ``fields`` 的嵌套。
        只对缺失属性生效，不会覆盖 dataclass 自身的 ``node_type``/``line``/``col``。
        """
        fields = self.__dict__.get("fields")
        if isinstance(fields, dict):
            key = _FIELD_ALIASES.get(name, name)
            if key in fields:
                return fields[key]
        raise AttributeError(f"{type(self).__name__!s} 没有字段 '{name}'")

    def child(self, name: str) -> "ASTNode | None":
        """按字段名取单个子节点；字段缺省或为 None 时返回 None。"""
        value = self.fields.get(name)
        return value if isinstance(value, ASTNode) else None

    def child_list(self, name: str) -> list["ASTNode"]:
        """按字段名取子节点列表；字段缺省时返回空列表。"""
        value = self.fields.get(name)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, ASTNode)]
        return []
