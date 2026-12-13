"""示例与期望清单的一致性测试（不依赖 A/B/C 是否已接入）。

这些测试保证“测试集本身”是完整的：五类语句都有样例、错误样例齐全、
``expected.json`` 与实际文件一一对应。真正的端到端运行见
``test_examples_e2e.py``（模块未接入时自动跳过）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MANIFEST = json.loads((EXAMPLES / "expected.json").read_text(encoding="utf-8"))

PROGRAMS = MANIFEST["programs"]
ERRORS = MANIFEST["errors"]
KINDS = set(MANIFEST["statement_kinds"])


def test_every_manifest_file_exists() -> None:
    for item in PROGRAMS + ERRORS:
        assert (EXAMPLES / item["file"]).is_file(), item["file"]


def test_all_statement_kinds_are_covered() -> None:
    covered = set()
    for item in PROGRAMS:
        covered.update(item["covers"])
    assert KINDS <= covered


def test_demo_covers_all_five_statement_kinds() -> None:
    demo = next(item for item in PROGRAMS if item["file"] == "demo.minic")
    assert KINDS <= set(demo["covers"])
    source = (EXAMPLES / "demo.minic").read_text(encoding="utf-8")
    assert re.search(r"\bint\s+\w+\s*;", source)      # 变量声明
    assert re.search(r"\b\w+\s*=\s*[^=]", source)    # 赋值
    assert "if (" in source                          # 条件分支
    assert "} else {" in source                      # if-else 嵌套
    assert "while (" in source                       # 循环
    assert "read(" in source and "write(" in source  # 输入输出


def test_error_cases_cover_three_stages() -> None:
    stages = {item["stage"] for item in ERRORS}
    assert {"词法分析", "语法分析", "语义分析"} <= stages
    assert len(ERRORS) >= 8


def test_error_examples_are_intentionally_broken() -> None:
    for item in ERRORS:
        source = (EXAMPLES / item["file"]).read_text(encoding="utf-8")
        assert source.strip(), f"{item['file']} 不应为空"
        assert item["reason"], f"{item['file']} 缺少失败原因说明"
        assert isinstance(item["line"], int) and item["line"] > 0


@pytest.mark.parametrize("item", PROGRAMS, ids=[item["file"] for item in PROGRAMS])
def test_program_files_compile_shape(item) -> None:
    source = (EXAMPLES / item["file"]).read_text(encoding="utf-8")
    assert source.strip()
    # 每个正向样例都必须以 write(...) 产生可断言的标准输出
    assert "write(" in source
    assert isinstance(item["stdin"], str)
    assert item["stdout"].strip()
