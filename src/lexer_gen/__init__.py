"""词法分析器生成器（成员 A）。

本包按编译原理经典算法实现从词法规则到独立词法分析器的完整构造流程：
1. ``rules_parser``：解析 ``rules/minic.lex`` 词法规则文件；
2. ``regex_parser``：正则表达式预处理（字符类展开、转义、显式连接）与中缀转后缀；
3. ``nfa``：Thompson 算法构造单规则及多规则合并 ε-NFA；
4. ``dfa``：子集法（ε-closure / move）将 NFA 确定化为 DFA；
5. ``minimize``：等价状态法（分区细化）实现多 Token DFA 最小化；
6. ``export_dfa``：导出最小化前后 DFA 为 JSON，对接可视化模块；
7. ``generator``：代码生成独立可运行的表驱动词法分析器。
"""

from .dfa import (
    DFA,
    DFAState,
    OTHER_SYMBOL,
    collect_alphabet,
    epsilon_closure,
    move,
    subset_construction,
)
from .export_dfa import build_dfa_bundle_dict, compress_symbols, dfa_to_dict, export_dfa_bundle
from .generator import LexerBuildResult, build_lexer, generate, generate_lexer, render_lexer_source
from .minimize import minimize_dfa
from .nfa import (
    NFA,
    NFAFragment,
    NFAState,
    build_combined_nfa,
    build_regex_nfa,
    build_rule_nfa,
)
from .regex_parser import (
    CharSet,
    RegexToken,
    RegexTokenKind,
    insert_concat,
    regex_to_postfix,
    to_postfix,
    tokenize_regex,
)
from .rules_parser import BlockCommentSpec, LexRule, LexRuleSet, parse_lex_file, parse_lex_rules

__all__ = [
    "BlockCommentSpec",
    "CharSet",
    "DFA",
    "DFAState",
    "LexRule",
    "LexRuleSet",
    "LexerBuildResult",
    "NFA",
    "NFAFragment",
    "NFAState",
    "OTHER_SYMBOL",
    "RegexToken",
    "RegexTokenKind",
    "build_combined_nfa",
    "build_dfa_bundle_dict",
    "build_lexer",
    "build_regex_nfa",
    "build_rule_nfa",
    "collect_alphabet",
    "compress_symbols",
    "dfa_to_dict",
    "epsilon_closure",
    "export_dfa_bundle",
    "generate",
    "generate_lexer",
    "insert_concat",
    "minimize_dfa",
    "move",
    "parse_lex_file",
    "parse_lex_rules",
    "regex_to_postfix",
    "render_lexer_source",
    "subset_construction",
    "to_postfix",
    "tokenize_regex",
]
