# mini-C 编译器与编译器生成器

> 2026《编译原理》期末课程设计（4 人团队）
>
> **核心定位**：本项目不是手写一个写死的 mini-C 分析器，而是先实现**语言无关**的
> 词法分析器生成器与 LR(1) 语法分析器生成器：输入 `rules/minic.lex` 与
> `rules/minic.cfg`，自动生成词法/语法分析器；再用它们编译 mini-C 源码，产出
> Token、AST、LLVM IR，并调用 LLVM 工具链完成优化、机器码生成与运行。

## 当前进度

| 成员 | 模块 | 状态 |
| :--- | :--- | :--- |
| A | 词法分析器生成器、`rules/minic.lex`、`src/generated/mini_c_lexer.py` | ✅ 已合入（PR #9~#12） |
| B | 语法分析器生成器、`rules/minic.cfg`、`src/generated/mini_c_parser.py` | ✅ 已合入（PR #14） |
| C | 语义分析、LLVM IR 生成、`opt`/`clang` 封装 | ✅ 已合入（PR #13） |
| D | 可视化、统一 CLI、Web 演示、测试集、文档与 PPT | ✅ 已完成（真实链路联调通过） |

> 2026-12-22 联调状态：联调修复 PR #15 已通过队友评审并合入 main（合并提交
> `ae29b5a`）；`pytest` 153 通过、9 跳过（仅缺 LLVM 工具链的机器码执行/环境
> 检查用例）；`python -m src.cli doctor` 通过 9/12，缺 Graphviz `dot`、`clang`、
> `opt` 三个外部工具。`examples/demo.minic` 可编译出 Token、AST、DFA 图与 55 行
> LLVM IR。

## 环境要求

- Python **3.10+**（开发机为 3.14）
- 必需：无第三方运行时依赖（核心算法只用标准库）
- 可选：
  - **Graphviz**（`dot` 命令）：生成标准布局的 SVG/PNG；未安装时自动退回内置
    简化 SVG 渲染，演示与文档配图仍可用；
  - **LLVM**（`opt`、`clang`）：优化 IR、生成可执行文件并运行。

```powershell
python -m pip install -r requirements.txt   # 仅 pytest
```

安装 Graphviz（Windows，任选其一）：

```powershell
winget install Graphviz.Graphviz
# 或下载官方安装包/便携版后，把 ...\Graphviz\bin 加入 PATH
```

安装 LLVM（Windows）：

```powershell
winget install LLVM.LLVM
# 安装后确认 opt、clang 在 PATH 中
```

## 快速开始

```powershell
# 1. 检查环境（Python / 生成器模块 / Graphviz / LLVM 是否就绪）
python -m src.cli doctor

# 2. 运行生成器：读取 rules/ 下的规则，生成 src/generated/ 下的分析器
python -m src.cli generate --lexer --parser

# 3. 编译示例：生成 tokens.json、ast.json、LLVM IR、AST/DFA 图
python -m src.cli compile examples/demo.minic

# 4. 编译并优化、生成可执行文件、运行（需要 LLVM，且程序可能需要 stdin）
python -m src.cli compile examples/demo.minic --run

# 5. 启动本地 Web 演示
python -m src.cli web --port 8000
# 浏览器打开 http://127.0.0.1:8000/
```

> 第 2、3 步依赖成员 A/B/C 的模块；未就绪时 CLI 会给出明确提示，不会抛栈。

## CLI 子命令

| 命令 | 作用 |
| :--- | :--- |
| `python -m src.cli doctor` | 环境自检：Python 版本、分析器模块、Graphviz、LLVM |
| `python -m src.cli generate --lexer/--parser` | 调用生成器重新生成分析器文件 |
| `python -m src.cli compile <源文件>` | 词法 → 语法 → 语义 → IR，落盘中间产物 |
| `python -m src.cli compile <源文件> --run` | 追加 `opt -O2`、`clang` 生成可执行文件并运行 |
| `python -m src.cli run <源文件>` | 等价于 `compile --opt --build --run` |
| `python -m src.cli viz ast <ast.json>` | 仅把 AST JSON 渲染成 SVG/PNG |
| `python -m src.cli web` | 启动轻量 Web 演示（标准库 HTTP 服务，无需 Streamlit） |

常用参数：`-o/--out`、`--no-opt`、`--no-build`、`--format svg,png`、`--dpi 200`、
`--stdin-text "..."`（运行程序时的标准输入）。退出码：`0` 成功、`1` 编译/运行失败、
`2` 环境或用法错误。

## 编译产物（`output/`）

```
output/<时间戳>-<文件名>/
├── source.minic        # 源代码快照
├── tokens.json         # Token 序列（含末尾 EOF）
├── ast.json            # AST（to_dict 序列化）
├── <stem>.ll           # 原始 LLVM IR
├── <stem>_opt.ll       # opt -O2 优化后 IR
├── <stem>.exe          # 本机可执行文件（Windows）
├── ast.svg / ast.png   # AST 可视化
├── dfa_before.svg      # 未最小化 DFA（若词法生成器导出）
├── dfa_min.svg         # 最小化 DFA
└── report.json         # 各阶段耗时、产物路径、告警
```

## 测试

```powershell
python -m pytest -q
```

- 单元测试覆盖可视化、渲染、流水线、CLI、Web API、示例清单；
- 端到端测试（`tests/test_examples_e2e.py`）按依赖分两层：只依赖 A/B/C 的
  「前端到 IR」与错误阶段/除零告警测试始终执行；需要 `opt`/`clang` 的机器码
  执行测试在缺工具链时自动跳过。

详见 [`docs/测试说明.md`](docs/测试说明.md)。

## 目录结构

```
mini-c-compiler/
├── AGENTS.md                 # 工程规范与接口契约（全组共享）
├── rules/                    # 词法/语法规则（A、B）
├── src/
│   ├── common/               # 共享数据模型（Token / AST / 错误）
│   ├── lexer_gen/            # 词法分析器生成器（A）
│   ├── parser_gen/           # 语法分析器生成器（B）
│   ├── generated/            # 生成的分析器（A、B）
│   ├── semantics/            # 语义分析（C）
│   ├── codegen/              # LLVM IR 生成与工具链封装（C）
│   ├── visualizer/           # AST/DFA → DOT/SVG/PNG（D）
│   ├── cli.py                # 统一命令行入口（D）
│   ├── web_app.py            # 本地 Web 演示服务（D）
│   ├── web/                  # 单页前端（D）
│   └── pipeline.py           # 编译流水线与产物持久化（D）
├── examples/                 # 正向示例、负向错误样例、期望输出清单
├── tests/                    # pytest 单元/集成/端到端测试
├── docs/                     # 设计文档、测试说明、过程管理、答辩材料
├── scripts/                  # 文档配图生成等辅助脚本
└── output/                   # 编译产物（git 忽略）
```

## 文档索引

- [接口说明](docs/接口说明.md)：Token / AST / 错误 / DFA 导出 / 流水线 API / Web API
- [测试说明](docs/测试说明.md)：测试矩阵、示例清单、联调检查表
- [程序设计文档](docs/程序设计文档.md)：总体与详细设计（答辩提交版骨架）
- [程序设计文档 Word 版](docs/程序设计文档.docx)：封面、目录、图表与页眉页脚已排版，提交前补姓名/学号
- [答辩 PPT](docs/答辩PPT.pptx)：14 页成品（演讲 10 分钟 + 问答 5 分钟）
- [答辩 PPT 大纲](docs/答辩PPT大纲.md)：15 分钟答辩逐页提纲与演示脚本
- [文档配图](docs/figures/)：AST 与简化 DFA 示例（由 `scripts/gen_docs_figures.py` 生成）
- [过程管理指南](docs/过程管理指南.md)：分支/PR/评审/看板与截图清单
- [GenAI 使用情况](docs/程序设计文档.md#8-genai-使用情况)：统一维护于《程序设计文档》第 8 节

## 团队分工

| 成员 | 职责 |
| :--- | :--- |
| A | 词法分析器生成器：正则 → Thompson NFA → 子集法 DFA → 最小化 → 代码生成、DFA 导出 |
| B | 语法分析器生成器：CFG 解析 → FIRST/FOLLOW → LR(1) 表 → 冲突消解 → AST 建树 |
| C | 语义分析（块级符号表）与 LLVM IR 生成、`opt`/`clang` 封装 |
| D | Graphviz 可视化、统一 CLI、Web 演示、测试集、文档与 PPT 总装 |

> 课程红线：禁止直接复制粘贴团队不理解的 AI 生成代码；核心算法须能现场讲解。
> 本仓库的 AI 协作记录统一见 [`docs/程序设计文档.md`](docs/程序设计文档.md#8-genai-使用情况) 第 8 节。
