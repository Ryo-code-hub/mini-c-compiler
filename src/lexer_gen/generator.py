"""词法分析器代码生成器（成员 A）。

完整编译生成管线
----------------
``rules/minic.lex``
  ──► :func:`parse_lex_file`（解析词法规则与优先级）
  ──► :func:`build_combined_nfa`（Thompson 算法构造合并 ε-NFA）
  ──► :func:`subset_construction`（子集法确定化为 DFA）
  ──► :func:`minimize_dfa`（等价状态法最小化 DFA）
  ──► 写出两份产物：
      1. 独立可运行的表驱动词法分析器源码（如 ``src/generated/mini_c_lexer.py``）；
      2. 最小化前后双份 DFA 结构 JSON（如 ``src/generated/mini_c_dfa.json``），
         供成员 D 的 Graphviz 可视化模块自动渲染状态图。

生成出的词法分析器遵循最长匹配（Maximal Munch）与规则声明先后优先级，
精确跟踪 1-based 行列号，末尾自动追加 ``EOF``，遇到非法字符或未闭合块注释时
抛出 :class:`src.common.LexicalError`。
"""

from __future__ import annotations

import argparse
import pprint
import sys
from dataclasses import dataclass
from pathlib import Path

from .dfa import DFA, OTHER_SYMBOL, subset_construction
from .export_dfa import export_dfa_bundle
from .minimize import minimize_dfa
from .nfa import NFA, build_combined_nfa
from .rules_parser import BlockCommentSpec, LexRuleSet, parse_lex_file


@dataclass(frozen=True)
class LexerBuildResult:
    """一次词法分析器生成的完整统计与产物路径。"""

    rules_path: Path
    output_path: Path
    dfa_json_path: Path
    rule_set: LexRuleSet
    nfa: NFA
    dfa_before: DFA
    dfa_min: DFA


def _default_dfa_json_path(output_path: Path) -> Path:
    """根据词法分析器输出路径推导配套的 DFA JSON 保存路径。"""
    if output_path.stem == "mini_c_lexer":
        return output_path.with_name("mini_c_dfa.json")
    return output_path.with_name(f"{output_path.stem}_dfa.json")


def _format_literal(obj: object) -> str:
    return pprint.pformat(obj, width=100, sort_dicts=True)


def render_lexer_source(
    dfa_min: DFA,
    block_comments: tuple[BlockCommentSpec, ...],
    *,
    rules_label: str,
    nfa_states: int,
    dfa_before_states: int,
) -> str:
    """将最小化 DFA 状态转移表与表驱动扫描模板渲染为完整 Python 源码。"""
    transitions_table: dict[int, dict[str, int]] = {
        state_id: dict(sorted(dfa_min.states[state_id].transitions.items()))
        for state_id in sorted(dfa_min.states)
        if dfa_min.states[state_id].transitions
    }
    accept_table: dict[int, tuple[str, bool]] = {
        state_id: (state.accept_rule.name, state.accept_rule.skip)
        for state_id, state in sorted(dfa_min.states.items())
        if state.accept_rule is not None
    }
    explicit_chars = sorted(
        (sym for sym in dfa_min.alphabet if sym != OTHER_SYMBOL),
        key=ord,
    )
    block_comment_pairs = tuple((bc.start, bc.end) for bc in block_comments)

    return f'''"""由词法分析器生成器自动生成的独立词法分析器（请勿手工修改）。

规则来源：{rules_label}
自动机统计：
- Thompson NFA 状态数：{nfa_states}
- 子集法 DFA 状态数：{dfa_before_states}
- 最小化 DFA 状态数：{dfa_min.state_count}

用法：
- 作为模块导入：``from src.generated.mini_c_lexer import tokenize``
- 独立命令行运行：``python src/generated/mini_c_lexer.py examples/demo.minic``
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 支持把本文件作为独立脚本运行（自动补齐仓库根目录到 sys.path）
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if (_PROJECT_ROOT / "src" / "common").is_dir() and str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.common import LexicalError, Token, make_eof

# ---------------------------------------------------------------------------
# 自动生成的最小化 DFA 转移表与接受态配置
# ---------------------------------------------------------------------------

START_STATE: int = {dfa_min.start}
HAS_OTHER: bool = {dfa_min.has_other!r}
OTHER_SYMBOL: str = {OTHER_SYMBOL!r}
EXPLICIT_CHARS: frozenset[str] = frozenset({_format_literal(explicit_chars)})
BLOCK_COMMENTS: tuple[tuple[str, str], ...] = {_format_literal(block_comment_pairs)}

# 状态转移表：state_id -> {{input_symbol -> next_state_id}}
TRANSITIONS: dict[int, dict[str, int]] = {_format_literal(transitions_table)}

# 接受态映射：state_id -> (token_type, is_skip)
ACCEPT_STATES: dict[int, tuple[str, bool]] = {_format_literal(accept_table)}


# ---------------------------------------------------------------------------
# 表驱动最长匹配扫描引擎（Maximal Munch）
# ---------------------------------------------------------------------------

def _advance_position(text: str, line: int, col: int) -> tuple[int, int]:
    """根据已消费的词素更新 1-based 行号与列号。"""
    for ch in text:
        if ch == "\\n":
            line += 1
            col = 1
        else:
            col += 1
    return line, col


def tokenize(source: str) -> list[Token]:
    """将源程序文本扫描为 Token 内部表达列表（末尾自动追加 EOF）。"""
    tokens: list[Token] = []
    pos = 0
    length = len(source)
    line = 1
    col = 1

    while pos < length:
        # 1. 优先检查成对块注释（如 /* ... */），未闭合时精准报出起始行列号
        matched_block = False
        for start_delim, end_delim in BLOCK_COMMENTS:
            if source.startswith(start_delim, pos):
                end_index = source.find(end_delim, pos + len(start_delim))
                if end_index == -1:
                    raise LexicalError(
                        f"未闭合的块注释 {{start_delim!r}}",
                        line=line,
                        col=col,
                    )
                comment_end = end_index + len(end_delim)
                line, col = _advance_position(source[pos:comment_end], line, col)
                pos = comment_end
                matched_block = True
                break
        if matched_block:
            continue

        # 2. 在最小化 DFA 上执行最长匹配（记录最后一次经过的接受态）
        state = START_STATE
        scan = pos
        last_accept_pos = -1
        last_accept_info: tuple[str, bool] | None = None

        while scan < length:
            ch = source[scan]
            symbol = ch if ch in EXPLICIT_CHARS else (OTHER_SYMBOL if HAS_OTHER else None)
            if symbol is None:
                break
            next_state = TRANSITIONS.get(state, {{}}).get(symbol)
            if next_state is None:
                break
            state = next_state
            scan += 1
            accept_info = ACCEPT_STATES.get(state)
            if accept_info is not None:
                last_accept_pos = scan
                last_accept_info = accept_info

        if last_accept_pos == -1 or last_accept_info is None:
            bad_ch = source[pos]
            raise LexicalError(f"非法字符 {{bad_ch!r}}", line=line, col=col)

        lexeme = source[pos:last_accept_pos]
        token_type, is_skip = last_accept_info
        if not is_skip:
            tokens.append(Token(type=token_type, value=lexeme, line=line, col=col))

        line, col = _advance_position(lexeme, line, col)
        pos = last_accept_pos

    tokens.append(make_eof(line=line, col=col))
    return tokens


class Lexer:
    """面向对象封装，兼容 ``Lexer(source).tokenize()`` 调用方式。"""

    def __init__(self, source: str) -> None:
        self.source = source

    def tokenize(self) -> list[Token]:
        return tokenize(self.source)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="独立运行的词法分析器（由 lexer_gen 自动生成）")
    parser.add_argument("source", help="源程序文件路径")
    parser.add_argument("-o", "--out", help="可选：将 Token JSON 保存到指定路径")
    args = parser.parse_args(argv)

    source_text = Path(args.source).read_text(encoding="utf-8")
    try:
        token_list = tokenize(source_text)
    except LexicalError as exc:
        print(exc.format(), file=sys.stderr)
        return 1

    payload = json.dumps([tok.to_dict() for tok in token_list], ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    else:
        print(payload)
    return 0


__all__ = [
    "ACCEPT_STATES",
    "BLOCK_COMMENTS",
    "EXPLICIT_CHARS",
    "HAS_OTHER",
    "Lexer",
    "OTHER_SYMBOL",
    "START_STATE",
    "TRANSITIONS",
    "tokenize",
]


if __name__ == "__main__":
    raise SystemExit(main())
'''


def build_lexer(
    rules_path: str | Path,
    output_path: str | Path,
    *,
    dfa_output_path: str | Path | None = None,
) -> LexerBuildResult:
    """运行完整的词法分析器生成管线并返回构建统计与产物路径。"""
    rules_file = Path(rules_path)
    out_file = Path(output_path)
    dfa_file = Path(dfa_output_path) if dfa_output_path is not None else _default_dfa_json_path(out_file)

    rule_set = parse_lex_file(rules_file)
    nfa = build_combined_nfa(rule_set)
    dfa_before = subset_construction(nfa)
    dfa_min = minimize_dfa(dfa_before)

    source_code = render_lexer_source(
        dfa_min,
        rule_set.block_comments,
        rules_label=rules_file.as_posix(),
        nfa_states=nfa.state_count,
        dfa_before_states=dfa_before.state_count,
    )

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(source_code, encoding="utf-8")
    export_dfa_bundle(dfa_before, dfa_min, dfa_file)

    return LexerBuildResult(
        rules_path=rules_file,
        output_path=out_file,
        dfa_json_path=dfa_file,
        rule_set=rule_set,
        nfa=nfa,
        dfa_before=dfa_before,
        dfa_min=dfa_min,
    )


def generate_lexer(
    rules_path: str | Path,
    output_path: str | Path,
    *,
    dfa_output_path: str | Path | None = None,
) -> Path:
    """对外契约入口（见 ``docs/接口说明.md`` §4）：生成独立词法分析器并返回其路径。"""
    return build_lexer(rules_path, output_path, dfa_output_path=dfa_output_path).output_path


# 兼容 pipeline 的候选命名 ``generate``
generate = generate_lexer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="词法分析器生成器（Thompson + 子集法 + 等价状态最小化）")
    parser.add_argument("rules", nargs="?", default="rules/minic.lex", help="词法规则文件路径")
    parser.add_argument(
        "output",
        nargs="?",
        default="src/generated/mini_c_lexer.py",
        help="生成的词法分析器输出路径",
    )
    parser.add_argument("--dfa-out", help="最小化前后 DFA JSON 的保存路径")
    args = parser.parse_args(argv)

    result = build_lexer(args.rules, args.output, dfa_output_path=args.dfa_out)
    print(f"规则文件：{result.rules_path}（{len(result.rule_set.rules)} 条规则）")
    print(
        f"自动机统计：NFA {result.nfa.state_count} 态 -> "
        f"DFA {result.dfa_before.state_count} 态 -> "
        f"最小化 DFA {result.dfa_min.state_count} 态"
    )
    print(f"已生成词法分析器：{result.output_path}")
    print(f"已导出 DFA 数据：{result.dfa_json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
