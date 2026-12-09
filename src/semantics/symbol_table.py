"""块级作用域符号表。

核心数据结构：

- ``list[dict[str, SymbolInfo]]`` 作为作用域栈：进入 CompoundStmt 时压栈，
  离开时弹栈，因此内外层可以出现同名变量；
- 每个变量在声明时分配唯一 LLVM 名字，形如 ``x_s1``、``x_s2``，
  ``s`` 后面的数字是作用域编号，避免遮蔽变量在 IR 中互相覆盖。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SymbolInfo:
    """一个已声明变量的符号信息。"""

    name: str
    type: str = "int"
    scope_id: int = 0
    llvm_name: str = ""
    line: int = 0
    col: int = 0


class ScopeStack:
    """按栈组织的块级作用域表。"""

    def __init__(self) -> None:
        self._scopes: list[dict[str, SymbolInfo]] = []
        self._next_scope_id = 1

    # ------------------------------------------------------------------
    # 作用域进出
    # ------------------------------------------------------------------
    def push(self) -> int:
        """进入新作用域，返回该作用域编号（全局作用域从 1 开始）。"""
        scope_id = self._next_scope_id
        self._next_scope_id += 1
        self._scopes.append({})
        return scope_id

    def pop(self) -> None:
        """退出当前作用域。"""
        if not self._scopes:
            raise RuntimeError("作用域栈为空，不能继续弹出")
        self._scopes.pop()

    @property
    def depth(self) -> int:
        return len(self._scopes)

    @property
    def current_scope_id(self) -> int:
        """当前作用域编号（栈顶作用域）。"""
        # push 顺序与编号一致：第一个压栈的作用域编号是 1。
        return len(self._scopes)

    # ------------------------------------------------------------------
    # 声明与查找
    # ------------------------------------------------------------------
    def declare(self, name: str, line: int = 0, col: int = 0) -> SymbolInfo:
        """在当前作用域声明变量并返回符号信息（重复声明由调用方检查）。"""
        if not self._scopes:
            raise RuntimeError("尚未进入任何作用域，无法声明变量")
        scope_id = self.current_scope_id
        info = SymbolInfo(
            name=name,
            type="int",
            scope_id=scope_id,
            llvm_name=f"{name}_s{scope_id}",
            line=line,
            col=col,
        )
        self._scopes[-1][name] = info
        return info

    def lookup_current(self, name: str) -> SymbolInfo | None:
        """只在当前作用域查找，用于检测同一作用域重复声明。"""
        if not self._scopes:
            return None
        return self._scopes[-1].get(name)

    def lookup(self, name: str) -> SymbolInfo | None:
        """从内向外逐层查找，实现内层遮蔽外层。"""
        for scope in reversed(self._scopes):
            if name in scope:
                return scope[name]
        return None
