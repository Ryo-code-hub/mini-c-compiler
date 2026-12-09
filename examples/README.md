# examples/ —— 演示与测试样例

本目录由成员 D 维护，包含**正向演示程序**与**负向错误样例**，所有期望结果集中记录在
[`expected.json`](expected.json) 中，`tests/test_examples.py` 会校验清单与文件保持同步。

## 正向程序

| 文件 | 覆盖点 | 推荐输入 | 期望输出 |
| :--- | :--- | :--- | :--- |
| `demo.minic` | 五类语句全覆盖（声明/赋值/if-else/while/read-write） | `3` | `30`、`3` |
| `01_io.minic` | `read` / `write` | `41` | `41`、`42` |
| `02_arith.minic` | 运算符优先级与括号 | — | `7`、`9` |
| `03_branch.minic` | 嵌套 `if/else`、悬空 `else` 配对 | `15` | `2` |
| `04_loop.minic` | `while` 循环累加 | — | `15` |
| `05_scope.minic` | 块级作用域与同名变量遮蔽 | — | `2`、`1` |

运行方式（在仓库根目录）：

```bash
python -m src.cli run examples/demo.minic --stdin-text 3
```

所有产物（Token、AST、DFA 图、IR、可执行文件）会保存在 `output/demo/` 目录，可直接用于答辩展示。

## 负向样例

| 文件 | 失败阶段 | 设计意图 |
| :--- | :--- | :--- |
| `errors/lex_illegal_char.minic` | 词法分析 | 非法字符 `@`，应提示行列号 |
| `errors/lex_unclosed_comment.minic` | 词法分析 | `/*` 未闭合 |
| `errors/syntax_missing_semicolon.minic` | 语法分析 | `int x` 缺少 `;` |
| `errors/syntax_unbalanced_brace.minic` | 语法分析 | 块未闭合 |
| `errors/syntax_chained_compare.minic` | 语法分析 | 连续比较 `a < b < c` 应拒绝 |
| `errors/semantic_undeclared.minic` | 语义分析 | 未声明即赋值 |
| `errors/semantic_duplicate.minic` | 语义分析 | 同作用域重复声明 |
| `errors/semantic_divide_zero.minic` | 语义分析 | 除以常量 0 |

命令行会以非 0 退出码结束，并打印统一格式的错误信息：

```text
[语法分析] 期望 ';'，实际得到 IDENT（第 2 行 第 6 列）
```

> 说明：行号由各成员的实现负责给出；`expected.json` 中的行号仅为样例提示，
> 自动化测试只断言「错误阶段正确 + 行号为正数」，避免把不同实现细节写死。
