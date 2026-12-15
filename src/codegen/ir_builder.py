"""LLVM IR 文本拼接工具。

只负责三件小事：累积指令行、分配临时值名 ``%tN``、分配标签名。
真正的 IR 结构由 ``llvm_ir.LLVMIRGenerator`` 决定。
"""

from __future__ import annotations


class IRBuilder:
    """简单的 IR 行缓冲与名字分配器。"""

    def __init__(self) -> None:
        self._lines: list[str] = []
        self._temp_index = 0
        self._label_index = 0

    @property
    def lines(self) -> list[str]:
        return self._lines

    def emit(self, line: str) -> None:
        """追加一行 IR 指令。"""
        self._lines.append(line)

    def new_temp(self) -> str:
        """分配一个新的 SSA 临时值，例如 %t0、%t1。"""
        name = f"%t{self._temp_index}"
        self._temp_index += 1
        return name

    def new_label(self, prefix: str = "L") -> str:
        """分配一个新的基本块标签，例如 then0、while.cond1。"""
        name = f"{prefix}{self._label_index}"
        self._label_index += 1
        return name

    def render(self) -> str:
        """把所有行拼成文本。"""
        return "\n".join(self._lines)
