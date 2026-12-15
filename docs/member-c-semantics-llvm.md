# 成员 C：语义分析与 LLVM 后端

> 本文档整理成员 C 负责模块的设计、接口、算法、测试与答辩要点，供《程序设计文档》总装与组内串讲使用。

## 1. 模块定位与职责

成员 C 位于编译流水线的第三段：

```text
mini-C 源码 --(A 词法)--> Token --(B 语法)--> AST --(C 语义+后端)--> LLVM IR --> opt -O2 --> clang --> 可执行文件
```

负责目录：

| 目录 | 内容 |
| --- | --- |
| `src/common/` | 共享契约（由 C 先定稿，A/B/D 复用） |
| `src/semantics/` | 块级作用域符号表、语义检查、变量名解析标注 |
| `src/codegen/` | AST → 文本 LLVM IR、opt/clang 封装、全流程 pipeline |

## 2. 代码结构与接口

| 文件 | 作用 | 关键接口 |
| --- | --- | --- |
| `src/common/token.py` | Token 内部表达 | `Token(type, value, line, col)`、`to_dict()`、`from_dict()` |
| `src/common/ast_nodes.py` | 统一 AST 节点 | `ASTNode(node_type, line, col, fields)`、`child()`、`child_list()`、`to_dict()`、`from_dict()` |
| `src/common/errors.py` | 统一异常 | `CompilerError`、`LexicalError`、`ParserError`、`SemanticError`、`CodegenError` |
| `src/semantics/symbol_table.py` | 作用域栈 | `ScopeStack.push/pop/declare/lookup/lookup_current`、`SymbolInfo` |
| `src/semantics/analyzer.py` | 语义分析 | `SemanticAnalyzer.analyze(program)` |
| `src/codegen/ir_builder.py` | IR 行缓冲 | `IRBuilder.emit/new_temp/new_label` |
| `src/codegen/llvm_ir.py` | IR 生成 | `LLVMIRGenerator.generate(program)`、`compile_to_ir(program)` |
| `src/codegen/toolchain.py` | 工具链封装 | `run_opt()`、`build_executable()`、`run_executable()`、`find_tool()` |
| `src/codegen/pipeline.py` | 全流程 | `process_ast_file(ast_json, out_dir, optimize, build, run, stdin_text)` |
| `src/codegen/__main__.py` | C 侧开发入口 | `python -m src.codegen <ast.json> -o output --run --stdin "5"` |

## 3. 共享契约（B 的 AST 必须按此产出）

`ASTNode` 由 `node_type`、`line`、`col`、`fields` 组成，字段表如下：

| node_type | fields | 说明 |
| --- | --- | --- |
| `Program` | `statements` | 程序根节点，顶层作用域 |
| `CompoundStmt` | `statements` | `{ ... }`，进入新作用域 |
| `VarDecl` | `name`, `init` | `int x;` / `int x = e;`，`init` 可为 `null` |
| `AssignStmt` | `name`, `value` | `x = e;` |
| `IfStmt` | `cond`, `then_stmt`, `else_stmt` | `else_stmt` 可为 `null` |
| `WhileStmt` | `cond`, `body` | 循环 |
| `ReadStmt` | `name` | `read(x);` |
| `WriteStmt` | `value` | `write(e);` |
| `BinaryExpr` | `op`, `left`, `right` | `op ∈ {+ - * /}` |
| `RelExpr` | `op`, `left`, `right` | `op ∈ {< > == != <= >=}` |
| `Number` | `value` | 非负整型常量 |
| `Ident` | `name` | 变量引用 |

语义分析会向节点回填 `fields["llvm_name"]`：

- `VarDecl`：声明出的唯一 IR 名，如 `n_s1`；
- `Ident` / `AssignStmt` / `ReadStmt`：引用解析后的 IR 名。

代码生成只依赖这些标注，因此**必须先语义分析再生成 IR**（`compile_to_ir` 已封装该顺序）。

## 4. 语义分析设计

### 4.1 块级作用域

- 数据结构：`list[dict[str, SymbolInfo]]` 作用域栈；
- `Program` 压入全局作用域 `s1`；每进入一个 `CompoundStmt` 压栈，离开弹栈；
- 每个变量声明时按 `变量名_s作用域编号` 分配唯一 IR 名，例如：

```mini_c
int x;          // x_s1
{
    int x;      // x_s2，遮蔽外层
    write(x);   // 使用 x_s2
}
write(x);       // 使用 x_s1
```

`lookup` 从内向外查找，天然实现内层遮蔽外层。

### 4.2 语义检查

| 检查项 | 处理方式 |
| --- | --- |
| 变量未声明即使用（表达式、赋值目标、read 参数） | 抛 `SemanticError`，带行列号 |
| 同一作用域重复声明 | 抛 `SemanticError`，带行列号 |
| 除以常量 0 | 记录到 `SemanticAnalyzer.warnings`，不中断编译 |
| AST 根节点不是 Program / 未知节点或运算符 | 抛对应异常，便于发现 B 的 AST 契约偏差 |

错误统一格式：`第 3 行 第 5 列: 变量 'x' 未声明即使用`。

## 5. LLVM IR 生成设计

### 5.1 总体规则

- 所有变量 `alloca i32` 统一放在 `entry` 基本块开头；未初始化补 `store i32 0`；
- 所有表达式统一求值为 `i32`；
- 关系表达式：`icmp` 得 `i1`，再 `zext i1 ... to i32`；
- 条件判断：统一 `icmp ne i32 %v, 0`，同时兼容 `if (x)` 与 `if (x > 0)`；
- 采用 opaque pointer（`ptr`）写法，兼容 LLVM 15+；
- 头部声明 `printf` / `scanf` 与格式串：

```llvm
@.fmt_int = private unnamed_addr constant [3 x i8] c"%d\00"
@.fmt_int_nl = private unnamed_addr constant [4 x i8] c"%d\0A\00"
declare i32 @printf(ptr, ...)
declare i32 @scanf(ptr, ...)
```

### 5.2 语言结构映射

| mini-C | LLVM IR |
| --- | --- |
| `int x;` | `%x_s1 = alloca i32` + `store i32 0, ptr %x_s1` |
| `x = e;` | 计算 `e` 后 `store i32 %v, ptr %x_s1` |
| `a + b` | `%t = add i32 %a, %b` |
| `/` | `sdiv` |
| `a < b` | `%c = icmp slt i32 %a, %b` + `%t = zext i1 %c to i32` |
| `if` | `br i1 %cond, label %thenN, label %elseN`，两支汇合到 `endifN` |
| `while` | `br label %while.condN`，条件块回边到自身，结束块 `while.endN` |
| `read(x);` | `call i32 (ptr, ...) @scanf(ptr @.fmt_int, ptr %x_s1)` |
| `write(e);` | `call i32 (ptr, ...) @printf(ptr @.fmt_int_nl, i32 %v)` |

### 5.3 生成示例

源程序：

```mini_c
int n; int sum; int i;
read(n);
sum = 0;
i = 1;
while (i <= n) { sum = sum + i; i = i + 1; }
write(sum);
```

生成的 `output/ast_demo.ll`（节选）：

```llvm
define i32 @main() {
entry:
  %n_s1 = alloca i32
  %sum_s1 = alloca i32
  %i_s1 = alloca i32
  store i32 0, ptr %n_s1
  store i32 0, ptr %sum_s1
  store i32 0, ptr %i_s1
  %t0 = call i32 (ptr, ...) @scanf(ptr @.fmt_int, ptr %n_s1)
  store i32 0, ptr %sum_s1
  store i32 1, ptr %i_s1
  br label %while.cond0
while.cond0:
  %t1 = load i32, ptr %i_s1
  %t2 = load i32, ptr %n_s1
  %t3 = icmp sle i32 %t1, %t2
  %t4 = zext i1 %t3 to i32
  %t5 = icmp ne i32 %t4, 0
  br i1 %t5, label %while.body1, label %while.end2
while.body1:
  ...
  br label %while.cond0
while.end2:
  ...
  ret i32 0
}
```

输入 `5` 时程序输出 `15`。

## 6. 工具链封装与环境适配

### 6.1 命令与流程

```powershell
python -m pytest -q
python -m src.codegen tests/fixtures/ast_demo.json -o output --run --stdin "5"
```

`process_ast_file` 的落盘产物：

| 产物 | 说明 |
| --- | --- |
| `output/<name>_ast.json` | 语义标注后的 AST |
| `output/<name>.ll` | 原始 IR |
| `output/<name>_opt.ll` | O2 优化后 IR |
| `output/program.exe` | 本机可执行文件 |

### 6.2 两个 Windows 环境适配

1. **opt 缺失回退**：本机安装的是 LLVM 23.1.7，官方 Windows 发行包不含 `opt.exe`/`llc.exe`。
   `run_opt` 先探测 `opt`，找不到时改用 `clang -S -emit-llvm -O2`，优化管线相同。
   若答辩要求原样展示 `opt` 命令，可另装 LLVM 18 的 zip 版本。
2. **链接环境自动适配**：直接链接手写 IR 时，clang 不会自动带上 C 运行库。
   `toolchain.py` 按以下顺序选择：
   - 若本机有 Visual Studio：自动定位 `vcvars64.bat`、加载 LIB/INCLUDE，并追加
     `-llegacy_stdio_definitions`，解决 `undefined symbol: scanf/printf`；
   - 若没有 Visual Studio：回退到 winget 安装的 llvm-mingw（自带 mingw-w64 CRT），
     无需额外配置即可链接。

## 7. 测试与验证

测试文件：

- `tests/test_semantics.py`：遮蔽命名、重复声明、未声明使用、除零告警、AST 序列化往返；
- `tests/test_codegen.py`：IR 结构、运算符映射、if/while 标签、未标注 AST 报错、LLVM 接受性；
- `tests/test_toolchain.py`：真实优化、编译、运行，断言输入 `5` 输出 `15`。

实际结果：

```text
15 passed in 3.04s
```

演示程序的优化前后 IR、AST JSON 与可执行文件均保存在 `output/`。

## 8. 给 B 与 D 的对接说明

- **给 B**：AST 根节点必须是 `Program`；字段严格按第 3 节命名；每个节点尽量填写真实 `line`/`col`，语义报错直接复用。
- **给 D**：
  - 语义阶段：`src.semantics.check(ast)` 返回符号表摘要（写入 `symbols.json`），同时把 `llvm_name` 回填到 AST；
  - IR 阶段：`src.codegen.generate(ast)` 返回 LLVM IR 文本，内部已保证先做语义分析；
  - 工具链：`src.codegen.toolchain.run_opt` / `build_executable` 可直接调用；
  - 可视化：`ASTNode` 支持 `node.name`、`node.value`、`node.body` 等属性访问，并为 `IfStmt` 提供 `then`/`else` 别名，可直接把 AST 对象交给 `ast_to_dot`；
  - 全流程：`from src.codegen.pipeline import process_ast_file`，返回所有产物路径与运行结果，可直接用于 CLI/Web 展示。

## 9. 答辩讲解要点

1. **为什么需要 `x_s1`/`x_s2`**：LLVM 的 `alloca` 名字必须唯一，块级作用域用编号编码遮蔽关系，语义阶段解析一次，代码生成直接读取。
2. **为什么先 `icmp` 再 `zext`**：让关系表达式也能像普通整数一样参与赋值与算术，保持“所有表达式都是 i32”的简单模型。
3. **if/while 的标签与回边**：讲清条件块、body 块、结束块，以及 while 的 `br label %while.cond` 回边。
4. **错误定位**：语义错误使用 AST 节点上的行列号，格式统一，便于 CLI/Web 展示。
5. **环境适配**：opt 回退与 MSVC 链接修复属于工具链差异，不影响生成的 IR 本身。

## 10. GenAI 使用记录（成员 C）

| 日期 | 工具 | 辅助场景 |
| --- | --- | --- |
| 2026-12-09 | Trae IDE AI 助手 | 共享 AST 契约与异常类初稿、符号表与语义分析实现、LLVM IR 生成模板、pytest 用例编写、工具链环境问题排查（opt 缺失、MSVC 链接）、本文档整理 |

说明：所有核心算法（作用域栈、变量遮蔽、IR 控制流）均在 `docs/` 与代码注释中逐步说明，提交前需由成员 C 自行复核并理解，避免违反课程 GenAI 红线。
