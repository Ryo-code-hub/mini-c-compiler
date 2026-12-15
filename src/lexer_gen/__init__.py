"""词法分析器生成器（成员 A）。

本包按编译原理经典算法实现从词法规则到独立词法分析器的完整构造流程：
1. ``rules_parser``：解析 ``rules/minic.lex`` 词法规则文件；
2. ``regex_parser``：正则表达式预处理（字符类展开、转义、显式连接）与中缀转后缀；
3. （后续 PR）``nfa``（Thompson 算法）、``dfa``（子集法）、``minimize``（等价状态最小化）、
   ``export_dfa``（DFA 导出）与 ``generator``（代码生成）。
"""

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
    "LexRule",
    "LexRuleSet",
    "RegexToken",
    "RegexTokenKind",
    "insert_concat",
    "parse_lex_file",
    "parse_lex_rules",
    "regex_to_postfix",
    "to_postfix",
    "tokenize_regex",
]
