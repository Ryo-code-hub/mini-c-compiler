"""成员 A 词法分析器生成器单元测试（同时兼容 pytest 与标准库 unittest）。"""

from __future__ import annotations

import unittest
from pathlib import Path

from src.common import (
    CompilerError,
    EOF_TOKEN_TYPE,
    LexicalError,
    ParserError,
    SemanticError,
    Token,
    make_eof,
)
from src.lexer_gen import (
    CharSet,
    RegexTokenKind,
    insert_concat,
    parse_lex_file,
    parse_lex_rules,
    regex_to_postfix,
    tokenize_regex,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MINIC_LEX = PROJECT_ROOT / "rules" / "minic.lex"


class TestCommonModels(unittest.TestCase):
    def test_token_to_dict_and_eof(self) -> None:
        tok = Token(type="IDENT", value="count", line=3, col=5)
        self.assertEqual(
            tok.to_dict(),
            {"type": "IDENT", "value": "count", "line": 3, "col": 5},
        )
        eof = make_eof(line=10, col=1)
        self.assertEqual(eof.type, EOF_TOKEN_TYPE)
        self.assertEqual(eof.value, "$")
        self.assertEqual(eof.line, 10)
        self.assertEqual(eof.col, 1)

    def test_compiler_error_hierarchy_and_format(self) -> None:
        err = LexicalError("非法字符 '@'", line=3, col=7)
        self.assertIsInstance(err, CompilerError)
        self.assertEqual(err.message, "非法字符 '@'")
        self.assertEqual(err.line, 3)
        self.assertEqual(err.col, 7)
        self.assertIn("词法分析", str(err))
        self.assertIn("第 3 行第 7 列", str(err))

        p_err = ParserError("期望 ';'", line=2)
        self.assertIn("语法分析", str(p_err))
        self.assertIn("第 2 行", str(p_err))

        s_err = SemanticError("变量 x 未声明")
        self.assertIn("语义分析", str(s_err))
        self.assertNotIn("第", str(s_err))


class TestLexRulesParser(unittest.TestCase):
    def test_parse_minic_lex_file(self) -> None:
        rule_set = parse_lex_file(MINIC_LEX)

        # 块注释配置
        self.assertEqual(len(rule_set.block_comments), 1)
        self.assertEqual(rule_set.block_comments[0].start, "/*")
        self.assertEqual(rule_set.block_comments[0].end, "*/")

        # 跳过规则
        skip_names = {rule.name for rule in rule_set.skip_rules}
        self.assertEqual(skip_names, {"WHITESPACE", "LINE_COMMENT"})

        # 关键字必须排在 IDENT 之前（priority 更小表示优先级更高）
        priority_by_name = {rule.name: rule.priority for rule in rule_set.token_rules}
        for kw in ("int", "if", "else", "while", "read", "write"):
            self.assertIn(kw, priority_by_name)
            self.assertLess(priority_by_name[kw], priority_by_name["IDENT"])

        # 其余必选词素齐全
        expected_tokens = {
            "IDENT",
            "NUMBER",
            "==",
            "!=",
            "<=",
            ">=",
            "<",
            ">",
            "+",
            "-",
            "*",
            "/",
            "=",
            ";",
            ",",
            "(",
            ")",
            "{",
            "}",
        }
        self.assertTrue(expected_tokens <= set(priority_by_name))

        # 每条规则的正规式都能顺利解析成合法后缀表达式
        for rule in rule_set.rules:
            postfix = regex_to_postfix(rule.pattern)
            self.assertGreater(len(postfix), 0, f"规则 {rule.name} 后缀为空")

    def test_parse_lex_rules_rejects_invalid_input(self) -> None:
        with self.assertRaises(ValueError):
            parse_lex_rules("# only comments\n\n")
        with self.assertRaises(ValueError):
            parse_lex_rules("BAD_LINE_WITHOUT_COLON")
        with self.assertRaises(ValueError):
            parse_lex_rules("@block_comment /*")


class TestRegexParser(unittest.TestCase):
    def test_charset_and_unicode_negation(self) -> None:
        tokens = tokenize_regex(r"//[^\n]*")
        self.assertEqual(len(tokens), 4)
        not_nl = tokens[2].charset
        assert not_nl is not None
        self.assertTrue(not_nl.negated)
        self.assertFalse(not_nl.matches("\n"))
        self.assertTrue(not_nl.matches("a"))
        self.assertTrue(not_nl.matches("答"))  # 支持中文注释

    def test_char_class_ranges_and_escapes(self) -> None:
        ident_head = tokenize_regex("[a-zA-Z_]")[0].charset
        assert ident_head is not None
        self.assertTrue(ident_head.matches("a"))
        self.assertTrue(ident_head.matches("Z"))
        self.assertTrue(ident_head.matches("_"))
        self.assertFalse(ident_head.matches("0"))

        # 转义连字符 [a\-z] 只包含 'a', '-', 'z' 三个字符
        escaped_dash = tokenize_regex(r"[a\-z]")[0].charset
        assert escaped_dash is not None
        self.assertEqual(escaped_dash.chars, frozenset({"a", "-", "z"}))

        # 首尾连字符作为字面量
        leading_dash = tokenize_regex("[-a]")[0].charset
        assert leading_dash is not None
        self.assertEqual(leading_dash.chars, frozenset({"-", "a"}))

        # 特殊运算符转义
        plus_lit = tokenize_regex(r"\+")[0]
        self.assertEqual(plus_lit.kind, RegexTokenKind.CHARSET)
        self.assertEqual(plus_lit.charset, CharSet.single("+"))

    def test_insert_concat_positions(self) -> None:
        with_concat = insert_concat(tokenize_regex("a*(b|c)+d"))
        kinds = [tok.kind for tok in with_concat]
        self.assertEqual(
            kinds,
            [
                RegexTokenKind.CHARSET,   # a
                RegexTokenKind.STAR,      # *
                RegexTokenKind.CONCAT,    # ·
                RegexTokenKind.LPAREN,    # (
                RegexTokenKind.CHARSET,   # b
                RegexTokenKind.UNION,     # |
                RegexTokenKind.CHARSET,   # c
                RegexTokenKind.RPAREN,    # )
                RegexTokenKind.PLUS,      # +
                RegexTokenKind.CONCAT,    # ·
                RegexTokenKind.CHARSET,   # d
            ],
        )

    def test_postfix_operator_precedence(self) -> None:
        # a|bc*  ==>  a b c * · |
        postfix = regex_to_postfix("a|bc*")
        kinds = [tok.kind for tok in postfix]
        self.assertEqual(
            kinds,
            [
                RegexTokenKind.CHARSET,  # a
                RegexTokenKind.CHARSET,  # b
                RegexTokenKind.CHARSET,  # c
                RegexTokenKind.STAR,     # *
                RegexTokenKind.CONCAT,   # ·
                RegexTokenKind.UNION,    # |
            ],
        )

        # (a|b)+c  ==>  a b | + c ·
        postfix2 = regex_to_postfix("(a|b)+c")
        self.assertEqual(
            [tok.kind for tok in postfix2],
            [
                RegexTokenKind.CHARSET,
                RegexTokenKind.CHARSET,
                RegexTokenKind.UNION,
                RegexTokenKind.PLUS,
                RegexTokenKind.CHARSET,
                RegexTokenKind.CONCAT,
            ],
        )

    def test_invalid_regex_raises_value_error(self) -> None:
        bad_patterns = [
            "",
            "abc\\",
            "[a-z",
            "[]",
            "[^]",
            "[z-a]",
            "()",
            "(a|b",
            "a|b)",
            "|a",
            "a|",
            "a||b",
            "*a",
            "(+a)",
        ]
        for pattern in bad_patterns:
            with self.subTest(pattern=pattern):
                with self.assertRaises(ValueError):
                    regex_to_postfix(pattern)


if __name__ == "__main__":
    unittest.main()
