# 文档配图说明

本目录的 SVG 由 `scripts/gen_docs_figures.py` 使用**内置 SVG 渲染器**生成，示例
数据为一段覆盖五类语句的 AST 与一个简化的 mini-C 词法 DFA。

- `ast_example.svg`：AST 分层树布局示例；
- `dfa_example.svg`：DFA 圆周布局示例（含终态双圈与转移标签）。

安装了 Graphviz 的机器可改用真实 `dot` 渲染（`src.visualizer.render_ast` /
`render_dfa`），效果为标准 Graphviz 布局；两者都用于文档与答辩展示。

重新生成：

```powershell
python scripts/gen_docs_figures.py
```
