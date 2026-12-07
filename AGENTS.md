# AGENTS.md — mini-C 编译器与编译器生成器开发指南

本文件为 2026《编译原理》期末项目仓库的统一工程规范与 AI Agent 协作约定，适用于所有团队成员（4 人）及在本仓库中协助开发的 AI 编程助手。

---

## 1. 项目目标与核心定位

本项目面向 2026《编译原理》期末课程设计（占总评 30%，4 人团队），目标为实现一个 **mini-C 语言的编译器及编译器生成器（Compiler Generator）**。

> **核心定位（不可偏离）**：本项目**不是**手写写死的 mini-C 词法/语法分析器，而是先实现**语言无关的词法分析器生成器与语法分析器生成器**——输入某语言的词法规则（正规文法/正则表达式）和语法规则（上下文无关文法 CFG），自动生成该语言的词法分析器和语法分析器；再用生成的分析器编译 mini-C 源代码，输出 Token 内部表达、可视化 AST、LLVM IR，并调用 LLVM 完成代码优化与本地机器码生成及执行。

---

## 2. 技术栈与核心算法选型（已定稿）

### 2.1 开发语言与环境
- **开发语言**：**Python 3.10+**
- **依赖策略**：
  - 编译器核心算法（词法生成器、语法生成器、语义分析、IR 文本生成）**优先仅使用 Python 标准库**，保证代码清晰可读、易于 4 人互读与答辩讲解。
  - **严禁**使用现成词法/语法生成器库（如 `ply`、`lark`、`antlr4`、`pyparsing` 等）绕过经典编译算法实现。
  - 外部工具仅用于测试、可视化、演示与后端工具链：`pytest`、`graphviz`（Python 包 + 本机 `dot` 命令）、可选 `streamlit`（或轻量单页 HTML/FastAPI）、本机 **LLVM 工具链**（`opt`、`clang` / `llc`）。

### 2.2 “生成器”实现形态：表驱动 + 代码生成型
- **词法分析器生成器**：
  - 输入：词法规则文件（如 `rules/minic.lex`）。
  - 核心算法管线：**正则预处理与解析 → Thompson 算法（构造 NFA） → 子集法（NFA 确定化为 DFA） → 等价状态法（DFA 最小化）**。
  - 输出：将最小化 DFA 状态转移表与驱动模板真正生成为一个**可独立运行的 Python 词法分析器文件**（如 `src/generated/mini_c_lexer.py`），同时支持导出最小化前后的 DFA 结构（用于 Graphviz 绘图和答辩展示）。
- **语法分析器生成器**：
  - 输入：上下文无关文法规则文件（如 `rules/minic.cfg`）。
  - 核心算法管线：**文法解析与拓广 → 计算 `FIRST` / `FOLLOW` 集 → 构造规范 LR(1) 项目集规范族 → 生成 `ACTION` / `GOTO` 分析表**（保底兼容 SLR(1)）。
  - 冲突消解约定：遇到悬空 `else` 等移进-归约冲突时，默认**优先移进（Shift）**，确保 `else` 与最近的未配对 `if` 绑定；发现其他未预期冲突时需明确记录日志或告警。
  - 输出：将 `ACTION`/`GOTO` 表、产生式与驱动模板生成为一个**可独立运行的 Python 语法分析器文件**（如 `src/generated/mini_c_parser.py`）。

### 2.3 中间代码生成与后端优化：纯文本 LLVM IR + 命令行调 LLVM
- **路线选择**：采用任务书**路线二（LLVM IR）**，并完成可选任务（3）**代码优化与机器码生成**。
- **实现方式**：
  - **禁止**引入笨重的 LLVM C++ API 编译绑定；直接通过清晰的 Python IR Builder / 模板拼接**生成标准文本格式 LLVM IR（`.ll` 文件）**。
  - 涉及核心 LLVM IR 指令保持简洁明确：`alloca`、`load`、`store`、`add`、`sub`、`mul`、`sdiv`、`icmp`、`br`、`call`、`ret`。
  - 通过 `subprocess` 调用本机 LLVM 工具链：
    - **代码优化**：`opt -S -O2 out.ll -o out_opt.ll`（展示优化前后 IR 对比，如常量折叠、死代码消除）。
    - **机器码生成与执行**：`clang out_opt.ll -o program.exe`（Windows 下生成 `.exe`，macOS/Linux 生成可执行二进制），支持现场运行演示 `read`/`write` 交互效果。

### 2.4 AST 建树、CLI 与可视化演示
- **AST 建树机制（告别冗余 CST）**：
  - 在 `rules/minic.cfg` 中允许为每条产生式附加轻量建树动作标注（例如 `AddExpr -> AddExpr + Term # BinOp($1, $2, $3)`），或通过产生式映射规则在 LR 归约时构造精简、语义清晰的 AST 节点，避免在最终树中残留大量 `StatementList`、`ε`、`RelExpr` 等无意义中间层，同时保持语法生成器本身的语言无关性。
- **核心 CLI 与可视化**：
  - **所有编译与生成能力必须先做成纯 CLI 模块**，便于单元测试和自动化回归。
  - **Graphviz 可视化**：将 AST（以及可选的最小化前后 DFA 状态图）导出为 `.dot` 并渲染为高清 `SVG` / `PNG`，同时把所有中间产物持久化保存到输出目录（如 `output/`）以备答辩展示。
  - **轻量本地 Web 演示页**：在 CLI 之上封装一层极简 Web 界面（推荐 `Streamlit` 或极简单页 HTML），分 Tab 一键展示：`词法/语法规则`、`Token 内部表达`、`DFA 状态图`、`AST 可视化`、`原始 LLVM IR`、`优化后 IR`、`机器码运行输出`。

---

## 3. mini-C 语言规范与语义约定

### 3.1 词法规则（附录参考）

| 词素类别（Token Name） | 正则表达式（Regular Expression） | 说明 |
| :--- | :--- | :--- |
| 关键字（Keywords） | `int \| if \| else \| while \| read \| write` | 严格区分大小写；匹配优先级高于标识符 |
| 标识符（Identifier） | `[a-zA-Z_][a-zA-Z0-9_]*` | 变量名（以字母或下划线开头），Token 类型记为 `IDENT` |
| 整型常数（Number） | `[0-9]+` | 非负十进制整数，Token 类型记为 `NUMBER` |
| 算术运算符 | `+ \| - \| * \| /` | 加、减、乘、除 |
| 关系运算符 | `== \| != \| <= \| >= \| < \| >` | 比较运算符（需遵循最长匹配原则，如 `<=` 优先于 `<`） |
| 赋值与界符 | `= \| ; \| , \| ( \| ) \| { \| }` | 赋值号、分号、逗号、圆括号、大括号 |

- 词法分析器需自动跳过空白字符（空格、制表符、换行符）及注释（推荐支持 `// ...` 单行注释与 `/* ... */` 多行注释，以便测试样例书写），同时精确维护当前 `line`（1-based）和 `col`（1-based）。
- 词法匹配遵循**最长匹配（Maximal Munch）** + **规则声明先后（关键字优先于 `IDENT`）**。

### 3.2 语法规则（共 37 条产生式，附录原版）

```bnf
/* 1. 程序整体结构与语句序列 */
(1)  S -> Program
(2)  Program -> StatementList
(3)  StatementList -> Statement StatementList
(4)  StatementList -> ε

/* 2. 语句种类分类 */
(5)  Statement -> VarDecl
(6)  Statement -> AssignStmt
(7)  Statement -> IfStmt
(8)  Statement -> WhileStmt
(9)  Statement -> ReadStmt
(10) Statement -> WriteStmt
(11) Statement -> CompoundStmt

/* 3. 具体语句定义 */
(12) VarDecl -> int IDENT ;
(13) VarDecl -> int IDENT = Expr ;
(14) AssignStmt -> IDENT = Expr ;
(15) CompoundStmt -> { StatementList }
(16) IfStmt -> if ( Expr ) Statement
(17) IfStmt -> if ( Expr ) Statement else Statement
(18) WhileStmt -> while ( Expr ) Statement
(19) ReadStmt -> read ( IDENT ) ;
(20) WriteStmt -> write ( Expr ) ;

/* 4. 表达式与运算符优先级 */
(21) Expr -> RelExpr
(22) RelExpr -> AddExpr < AddExpr
(23) RelExpr -> AddExpr > AddExpr
(24) RelExpr -> AddExpr == AddExpr
(25) RelExpr -> AddExpr != AddExpr
(26) RelExpr -> AddExpr <= AddExpr
(27) RelExpr -> AddExpr >= AddExpr
(28) RelExpr -> AddExpr
(29) AddExpr -> AddExpr + Term
(30) AddExpr -> AddExpr - Term
(31) AddExpr -> Term
(32) Term -> Term * Factor
(33) Term -> Term / Factor
(34) Term -> Factor
(35) Factor -> IDENT
(36) Factor -> NUMBER
(37) Factor -> ( Expr )
```

**文法备注**：
1. `IDENT` 表示词法分析返回的标识符，`NUMBER` 表示整型常数。
2. 关系表达式**不支持连续比较**（例如 `a < b < c` 为语法错误，仅支持单次比较）。
3. `else` 与最近的、尚未匹配 `else` 的 `if` 配对（LR(1) 通过优先移进 `else` 解决）。

### 3.3 语义与运行时细节约定
- **块级作用域**：符号表使用作用域栈 `list[dict[str, SymbolInfo]]` 实现；进入 `CompoundStmt` 时压栈、退出时弹栈。生成 LLVM IR 时，为每个变量分配带唯一作用域编号的栈槽名（如 `%x_s1`、`%x_s2`），避免遮蔽重名冲突。
- **条件求值规则**：`if (Expr)` 与 `while (Expr)` 中，若 `Expr` 求值结果为 `i32` 算术值（非 `i1`），统一通过 `icmp ne i32 %val, 0` 转换为 `i1` 布尔值，同时兼容 `if (x > 0)` 和 `if (x)`；关系表达式作为普通值使用时可 `zext i1 ... to i32` 统一为 `i32` 表示。
- **输入输出绑定**：生成的 `.ll` 文件顶部声明标准 C I/O 函数与格式串：
  - `declare i32 @printf(i8*, ...)`
  - `declare i32 @scanf(i8*, ...)`
  - `read(x);` 生成调用 `scanf("%d", &x)`；`write(expr);` 生成调用 `printf("%d\n", expr)`。
- **必做错误检测（需带明确行号、列号与可读提示）**：
  1. **词法错误**：无法识别的非法字符（如 `@`、`$` 等）或未闭合注释；
  2. **语法错误**：非法 Token 序列、缺少分号 `;`、括号/花括号不匹配、非法连续比较等（尽量给出“期望的 Token 集合”提示）；
  3. **语义错误**：变量未声明即使用、同一作用域重复声明变量、明显除以常量 `0` 的告警/报错。

---

## 4. 推荐目录结构与接口契约

### 4.1 目录规划
```text
mini-c-compiler/
├── AGENTS.md                   # 本规范文档
├── README.md                   # 项目简介、环境安装、快速运行命令
├── .gitignore
├── requirements.txt            # pytest, graphviz, streamlit 等
├── rules/                      # 编译器生成器的语言规则输入
│   ├── minic.lex               # mini-C 词法规则定义
│   └── minic.cfg               # mini-C 语法规则与 AST 动作定义
├── src/
│   ├── common/                 # 共享数据模型（Token, ASTNode, CompilerError）
│   ├── lexer_gen/              # [成员 A] 词法分析器生成器（正则/Thompson/子集法/最小化/代码生成）
│   ├── parser_gen/             # [成员 B] 语法分析器生成器（FIRST/FOLLOW/LR(1)/冲突消解/代码生成）
│   ├── generated/              # 生成器自动产出的 mini_c_lexer.py 与 mini_c_parser.py
│   ├── semantics/              # [成员 C] 块级符号表与语义检查
│   ├── codegen/                # [成员 C] AST -> LLVM IR (.ll) 生成与 opt/clang 封装
│   ├── visualizer/             # [成员 D] Graphviz 导出器（AST / DFA -> .dot/.svg/.png）
│   ├── cli.py                  # [成员 D] 统一命令行入口（生成分析器 / 编译源码 / 运行）
│   └── web_app.py              # [成员 D] 轻量本地 Web 演示界面（Streamlit 或单页 HTML）
├── examples/                   # mini-C 示例程序（含覆盖 5 类必测语句的综合演示程序与错误用例）
├── tests/                      # pytest 单元测试与端到端测试
├── output/                     # 编译产物保存目录（tokens.json, ast.json, *.svg, *.ll 等，git 忽略）
└── docs/                       # 接口设计文档、过程管理截图、GenAI 使用记录、答辩材料
```

### 4.2 模块间核心数据契约
1. **Token 内部表达**（`src/common/token.py` & `output/tokens.json`）：
   ```json
   {
     "type": "IDENT",
     "value": "count",
     "line": 3,
     "col": 5
   }
   ```
   文件末尾统一追加 `{ "type": "EOF", "value": "$", "line": ..., "col": ... }` 供 LR(1) 分析器使用。
2. **AST 统一节点结构**（`src/common/ast_nodes.py` & `output/ast.json`）：
   - 每个 AST 节点包含 `node_type`、业务字段（如 `op`、`name`、`value`、`children`）以及源码位置 `line`/`col`，提供统一的 `to_dict()` 方法，同时服务于语义分析、LLVM IR 生成与 Graphviz 可视化。
3. **统一异常体系**（`src/common/errors.py`）：
   - 定义 `LexicalError`、`SyntaxError`（自定义 `ParserError` 避免遮蔽内置）、`SemanticError`，均携带 `line`、`col`、`message` 并在 CLI/Web 端统一格式化展示。

---

## 5. 团队分工与 GitHub 协作规范（对应 15% 过程管理分）

### 5.1 4 人职责切分（确保全员均有独立代码模块与持续提交）
- **成员 A（词法生成器）**：正则预处理与解析、Thompson NFA、子集法 DFA、等价状态最小化、代码生成 `mini_c_lexer.py`、词法错误检测与 DFA 结构导出。
- **成员 B（语法生成器）**：CFG 解析、`FIRST`/`FOLLOW`、LR(1) 项目集族与 `ACTION`/`GOTO` 表、冲突消解、代码生成 `mini_c_parser.py`、AST 归约建树与语法错误定位。
- **成员 C（语义与 LLVM 后端）**：块级符号表与语义检查、AST → LLVM IR（`.ll`）代码生成、`read`/`write` 绑定、封装 `opt`/`clang` 优化与本地执行。
- **成员 D（可视化、集成、测试与演示）**：Graphviz AST/DFA 可视化、统一 CLI 总控、轻量 Web 演示界面、完整测试集（5 类语句 + 报错用例）、文档与 PPT 总装。

### 5.2 GitHub 过程管理铁律
文档必须以图文形式提供 **Contributors 统计、Commit 历史、Issues/看板、PR 评审** 四类佐证材料，因此仓库必须从第一天起执行以下规范：
1. **账号与统计一致**：每位成员提交前先确认 `git config user.name` 与 `git config user.email` 对应自己的 GitHub 账号，避免 Contributors 图表漏统计；在 `docs/` 中维护“GitHub 账号 ↔ 真实姓名”对照表。
2. **保护 `main` 分支，强制 PR + Code Review**：
   - 严禁直接向 `main` 推送业务代码；统一基于 `main` 拉取功能分支（如 `feat/lexer-gen`、`feat/parser-gen`、`feat/llvm-ir`、`feat/viz-ui`、`fix/issue-12`）。
   - 每位成员整个项目周期至少发起 **3~5 次 Pull Request**；每次 PR 合并前必须由**至少 1 位队友留下有实质内容的 Code Review 意见**并记录修改反馈。
3. **Issues 与任务看板（GitHub Projects）**：
   - 将开发、测试、文档任务拆分为细粒度 GitHub Issues，明确指派 Assignee，并在 Kanban 看板按 `Todo → In Progress → Done` 实时流转。
4. **Commit 规范与连续性**：
   - 采用 Conventional Commits 前缀：`feat:`、`fix:`、`refactor:`、`test:`、`docs:`、`chore:`。
   - 保持**小步、持续、有连续性的提交节奏**，严禁临近截止日一次性提交数千行代码。
5. **仓库访问权限**：若使用 Private 私有仓库，提交前务必将课程教师与助教添加为 Collaborator。

---

## 6. 编码、测试与答辩交付要求

- **代码风格**：使用 Python 3.10+ 类型注解（Type Hints）与清晰的模块/函数 docstring；所有经典编译算法（Thompson、子集法、Hopcroft/等价状态最小化、FIRST/FOLLOW、LR(1) 闭包与转移、IR 生成）须包含清晰步骤注释，变量命名与教材术语保持一致。
- **测试要求**：
  - 使用 `pytest` 覆盖各模块单元测试（正则→最小化 DFA 正确性、LR(1) 表无非预期冲突、AST 结构断言、语义报错断言、LLVM IR 编译运行结果比对）。
  - 答辩演示源程序必须完整涵盖以下 **5 类语句**：**变量声明语句、赋值语句、条件分支语句（含 `if-else` 嵌套）、循环语句（`while`）、输入输出语句（`read`/`write`）**，并准备词法/语法/语义错误演示用例。
- **提交物清单**（答辩周周三 23:59 前上传 CANVAS「期末项目」作业）：
  1. 源代码 + 可访问的 GitHub 仓库链接；
  2. 《程序设计文档》（Word/PDF，包含：整体方案、概要与详细设计、实现细节、测试用例与结果、团队协作与过程管理图文佐证、GenAI 使用情况说明）；
  3. 答辩 PPT（15 分钟答辩：演讲 10 分钟 + 问答 5 分钟）。

---

## 7. AI Agent 协作规范与课程 GenAI 红线

> **课程硬性红线**：禁止直接复制粘贴由大模型生成而团队不理解的代码，核心算法逻辑必须由团队成员理解并自主掌握。**答辩环节会针对代码关键逻辑提问，若无法正确解释代码逻辑，项目直接按不及格评分。**

所有协助本仓库开发的 AI Agent 必须严格遵循以下原则：
1. **可读性与教学性优先**：编写或重构代码时，优先选用结构直观、与编译原理课本算法一一对应的实现，避免过度抽象、黑盒技巧或难以口头解释的写法。
2. **解释先行**：在协助实现、修改或审查核心编译算法（词法生成器、语法生成器、语义分析、IR 生成）时，同步说明数据结构、状态转换逻辑与关键边界条件，帮助成员透彻掌握代码以便通过答辩串讲与提问。
3. **尊重模块边界与接口契约**：修改共享结构（`Token`、`ASTNode`、`rules/` 格式）前，须先检查对其他成员模块及 `tests/` 的影响，避免破坏联调接口。
4. **合规记录支持**：提醒团队在 `docs/` 中持续记录 GenAI 使用情况（使用的工具名称、具体辅助场景，如资料检索、测试用例编写、界面样式调试、文档润色等），以便完整整理至《程序设计文档》末尾的《GenAI 使用情况说明》。
5. **严禁伪造过程材料**：不得代写虚假 Commit 历史、伪造评审记录或批量生成无意义的提交刷贡献量。
