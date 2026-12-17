# 成员 B：语法分析器生成器（联调候选）

基于 A/C 集成分支 `C-CP` 的 `9f8799b`（PR #13）。此分支新增 B 的模块；不要把 A/C 提交计作 B 的工作。需要队友评审后再决定合入顺序，不直接合 main。

## 复跑

```sh
python -m src.cli generate --parser-only
python -m unittest discover -s tests -p test_member_b.py -v
python -m src.cli compile examples/02_arith.minic -o output/b-arith --no-opt --no-build
python src/generated/mini_c_parser.py output/b-arith/tokens.json -o output/b-arith/ast-replay.json
```

生成器产出 Python 分析器及同目录的 `mini_c_parser_tables.json`（可复生的检查报告，不入本次提交）。独立分析器使用团队公共 Token、ASTNode 和 ParserError，调用时不需要生成器。A 的 EOF 保留行列，C 直接消费 AST。改变 CFG 可改变生成的分析器，换成只接受 IDENT 的微型文法已验过。

## 答辩串讲

1. 37 条原文法从 CFG 读入；另加增广开始式。FIRST/FOLLOW 均逐轮扩充到稳定。FIRST 跟着可空前缀向右查；FOLLOW 将后缀的 FIRST，以及后缀可空时产生式左部的 FOLLOW，传给当前非终结符。
2. 项目表示为「产生式号、点位置、单个向前看终结符」。闭包在点后是 B 时给 B 的初始项目传入 FIRST(βa)，其中 β 是点后 B 的余串，a 是原展望符。GOTO 先移动点，再取闭包。归约用每个项目自身的展望符，而不是 FOLLOW 的并集，所以这是规范 LR(1)，不是 SLR。
3. 当前生成 264 个状态、1267 个 ACTION 项、341 个 GOTO 项，只有两处预期的 else 移进/归约冲突；按规则优先移进，让 else 配最近的 if。其他冲突会有显式告警及报告，不能把有未知冲突的文法视为验收通过。
4. 移进才消费 Token。归约弹出产生式右部对应的值与状态，执行命名建树动作，再按 GOTO 压新状态；ε 不弹栈。语法失败从当前 ACTION 行取期望 Token，并沿用输入 Token 的行列。表达式层级保证乘除优先，左递归保证减法左结合。
5. 共享流水线测试：6 个仓库正向示例实际走到原始 LLVM IR；3 个语法、2 个词法、2 个语义负例按阶段失败；常量除零另读 C 分析器的警告。未运行 clang、opt、原生可执行文件或组库全量 pytest（当前环境不具备这些工具）。常量除零警告尚未由 C 的 check 接口传至统一流水线，上游端到端用例仍预期硬报错；请与 C/D 对齐，不在 B 分支擅改。

## GenAI 使用说明

本次 ChatGPT（bro）参与初版 CFG 接入、FIRST/FOLLOW、LR(1) 项目集与分析表、生成模板、回归用例和本文，并实际运行上述生成、独立解析和验证。以上为 AI 辅助产生的交接候选，成员 B 需审阅、复跑、确认核心实现并按课程要求说明使用范围；不把 AI 产出登记为成员已独立编写或已通过队友评审。
