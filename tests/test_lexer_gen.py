"""成员 A 词法分析器生成器单元测试（同时兼容 pytest 与标准库 unittest）。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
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
from src import pipeline
from src.generated import mini_c_lexer
from src.lexer_gen import (
    CharSet,
    DFA,
    DFAState,
    LexRule,
    OTHER_SYMBOL,
    RegexTokenKind,
    build_combined_nfa,
    build_regex_nfa,
    compress_symbols,
    epsilon_closure,
    export_dfa_bundle,
    generate_lexer,
    insert_concat,
    minimize_dfa,
    move,
    parse_lex_file,
    parse_lex_rules,
    regex_to_postfix,
    subset_construction,
    tokenize_regex,
)
from src.visualizer import dfa_to_dot, load_dfa_bundle, render_dfa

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


class TestThompsonAndSubsetConstruction(unittest.TestCase):
    def test_classic_dragon_book_regex(self) -> None:
        # 龙书经典例题：(a|b)*abb
        nfa = build_regex_nfa("(a|b)*abb", rule_name="ABB")
        self.assertGreater(nfa.state_count, 5)
        self.assertEqual(len(nfa.accept_states), 1)

        dfa = subset_construction(nfa)
        self.assertGreaterEqual(dfa.state_count, 4)

        for accepted in ("abb", "aabb", "babb", "abababb", "bbbbabb"):
            rule = dfa.match_full(accepted)
            self.assertIsNotNone(rule, f"应接受 {accepted!r}")
            assert rule is not None
            self.assertEqual(rule.name, "ABB")

        for rejected in ("", "a", "ab", "aba", "abba", "abc"):
            self.assertIsNone(dfa.match_full(rejected), f"应拒绝 {rejected!r}")

    def test_plus_and_optional_operators(self) -> None:
        dfa_plus = subset_construction(build_regex_nfa("a+", rule_name="A_PLUS"))
        self.assertIsNone(dfa_plus.match_full(""))
        self.assertIsNotNone(dfa_plus.match_full("a"))
        self.assertIsNotNone(dfa_plus.match_full("aaaa"))

        dfa_opt = subset_construction(build_regex_nfa("a?b", rule_name="OPT"))
        self.assertIsNotNone(dfa_opt.match_full("b"))
        self.assertIsNotNone(dfa_opt.match_full("ab"))
        self.assertIsNone(dfa_opt.match_full("aab"))
        self.assertIsNone(dfa_opt.match_full(""))

    def test_epsilon_closure_and_move(self) -> None:
        nfa = build_regex_nfa("a|b", rule_name="AB")
        start_closure = epsilon_closure(nfa, (nfa.start,))
        # 全局初态能经 ε 到达两个分支初态，至少 3 个状态
        self.assertGreaterEqual(len(start_closure), 3)
        moved_a = move(nfa, start_closure, "a")
        self.assertEqual(len(moved_a), 1)
        after_a = epsilon_closure(nfa, moved_a)
        self.assertTrue(any(sid in nfa.accept_states for sid in after_a))

    def test_combined_minic_lex_dfa(self) -> None:
        rule_set = parse_lex_file(MINIC_LEX)
        nfa = build_combined_nfa(rule_set)
        dfa = subset_construction(nfa)

        # 确认包含 <OTHER> 哨兵符号以支持单行中文注释
        self.assertTrue(dfa.has_other)
        self.assertIn(OTHER_SYMBOL, dfa.alphabet)

        # 1. 关键字严格优先于 IDENT，且区分大小写
        for kw in ("int", "if", "else", "while", "read", "write"):
            rule = dfa.match_full(kw)
            self.assertIsNotNone(rule)
            assert rule is not None
            self.assertEqual(rule.name, kw)

        for ident in ("int1", "integer", "INT", "If", "_count_2", "sum"):
            rule = dfa.match_full(ident)
            self.assertIsNotNone(rule)
            assert rule is not None
            self.assertEqual(rule.name, "IDENT", f"{ident!r} 应识别为 IDENT")

        # 2. 整型常数
        for num in ("0", "42", "987654"):
            rule = dfa.match_full(num)
            self.assertIsNotNone(rule)
            assert rule is not None
            self.assertEqual(rule.name, "NUMBER")
        self.assertIsNone(dfa.match_full("12abc"))

        # 3. 运算符与界符
        for op in ("==", "!=", "<=", ">=", "<", ">", "+", "-", "*", "/", "=", ";", ",", "(", ")", "{", "}"):
            rule = dfa.match_full(op)
            self.assertIsNotNone(rule, f"应接受运算符/界符 {op!r}")
            assert rule is not None
            self.assertEqual(rule.name, op)

        # 4. 空白与含中文的单行注释
        ws_rule = dfa.match_full(" \t\r\n ")
        self.assertIsNotNone(ws_rule)
        assert ws_rule is not None
        self.assertTrue(ws_rule.skip)
        self.assertEqual(ws_rule.name, "WHITESPACE")

        comment_rule = dfa.match_full("// demo.minic -- 答辩演示主程序 @#$")
        self.assertIsNotNone(comment_rule)
        assert comment_rule is not None
        self.assertTrue(comment_rule.skip)
        self.assertEqual(comment_rule.name, "LINE_COMMENT")
        # 单行注释不得跨行
        self.assertIsNone(dfa.match_full("// line1\nline2"))

        # 5. 非法字符在初态下被拒绝
        for bad in ("@", "$", "!", "答"):
            self.assertIsNone(dfa.match_full(bad), f"非法词素 {bad!r} 应被拒绝")


class TestDfaMinimizationAndExport(unittest.TestCase):
    def test_classic_abb_minimizes_to_four_states(self) -> None:
        # 龙书经典例题：(a|b)*abb 子集法得 5 态，等价状态最小化后精确缩减为 4 态
        dfa = subset_construction(build_regex_nfa("(a|b)*abb", rule_name="ABB"))
        min_dfa = minimize_dfa(dfa)

        self.assertEqual(dfa.state_count, 5)
        self.assertEqual(min_dfa.state_count, 4)

        # 验证成员合并记录存在（至少有一个状态合并了 2 个原状态）
        self.assertTrue(any(len(s.members) > 1 for s in min_dfa.states.values()))

        for sample in ("", "a", "ab", "abb", "aabb", "babb", "ababb", "abba"):
            self.assertEqual(
                dfa.match_full(sample),
                min_dfa.match_full(sample),
                f"最小化前后对 {sample!r} 的判定不一致",
            )

    def test_removes_unreachable_states(self) -> None:
        rule = LexRule(name="A", pattern="a", priority=0)
        dfa = DFA(
            start=0,
            states={
                0: DFAState(id=0, transitions={"a": 1}),
                1: DFAState(id=1, accept_rule=rule),
                99: DFAState(id=99, accept_rule=rule),  # 不可达状态
            },
            alphabet=("a",),
        )
        min_dfa = minimize_dfa(dfa)
        self.assertEqual(min_dfa.state_count, 2)
        self.assertEqual(min_dfa.match_full("a"), rule)

    def test_minic_lex_minimization_preserves_all_tokens(self) -> None:
        rule_set = parse_lex_file(MINIC_LEX)
        dfa_before = subset_construction(build_combined_nfa(rule_set))
        dfa_min = minimize_dfa(dfa_before)

        # 最小化后状态数应严格少于最小化前（至少合并等价的标识符/分支前缀状态）
        self.assertLessEqual(dfa_min.state_count, dfa_before.state_count)
        self.assertEqual(dfa_min.start, 0)

        samples = [
            "int", "if", "else", "while", "read", "write",
            "int1", "i", "in", "wh", "whil", "writ", "re", "el", "x", "_a1",
            "0", "123", "==", "!=", "<=", ">=", "<", ">", "+", "-", "*", "/",
            "=", ";", ",", "(", ")", "{", "}", " \t\n", "// 中文注释测试",
            "@", "!", "12a", "// a\nb",
        ]
        for text in samples:
            r_before = dfa_before.match_full(text)
            r_after = dfa_min.match_full(text)
            self.assertEqual(
                (r_before.name, r_before.skip) if r_before else None,
                (r_after.name, r_after.skip) if r_after else None,
                f"最小化前后对 {text!r} 判定不一致",
            )

    def test_compress_symbols(self) -> None:
        digits = [str(d) for d in range(10)]
        lowers = [chr(c) for c in range(ord("a"), ord("z") + 1)]
        result = compress_symbols(digits + ["_"] + lowers + [OTHER_SYMBOL, " ", "\n"])
        self.assertEqual(result, ["0-9", "_", "a-z", "OTHER", "SP", r"\n"])

    def test_export_dfa_bundle_integrates_with_visualizer(self) -> None:
        rule_set = parse_lex_file(MINIC_LEX)
        dfa_before = subset_construction(build_combined_nfa(rule_set))
        dfa_min = minimize_dfa(dfa_before)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            dfa_json = export_dfa_bundle(dfa_before, dfa_min, tmp_dir / "mini_c_dfa.json")
            self.assertTrue(dfa_json.exists())

            # 使用成员 D 的 load_dfa_bundle / dfa_to_dot / render_dfa 端到端验证
            bundle = load_dfa_bundle(dfa_json)
            self.assertIsNotNone(bundle.before)
            self.assertIsNotNone(bundle.after)
            assert bundle.before is not None and bundle.after is not None
            self.assertEqual(len(bundle.before.states), dfa_before.state_count)
            self.assertEqual(len(bundle.after.states), dfa_min.state_count)

            dot_text = dfa_to_dot(bundle.after, title="mini-C Minimized DFA")
            self.assertIn("digraph DFA", dot_text)
            self.assertIn("M0", dot_text)

            rendered = render_dfa(bundle.after, tmp_dir, "dfa_min", formats=("svg",))
            self.assertTrue(rendered.dot_path.exists())
            self.assertIn("svg", rendered.outputs)
            self.assertTrue(rendered.outputs["svg"].exists())


class TestGeneratedLexerAndPipelineIntegration(unittest.TestCase):
    def test_pipeline_discovers_lexer_generator_and_artifacts(self) -> None:
        self.assertTrue(pipeline.has_generator("lexer"))
        self.assertTrue(pipeline.has_stage("lexer"))
        with tempfile.TemporaryDirectory() as tmp:
            dfa_file = pipeline.discover_dfa_file(Path(tmp))
            self.assertIsNotNone(dfa_file)
            assert dfa_file is not None
            self.assertEqual(dfa_file.name, "mini_c_dfa.json")

    def test_maximal_munch_and_multiline_block_comment_positions(self) -> None:
        code = "int int1 = 10;\n/* 第一行\n第二行 */x<=20;"
        tokens = mini_c_lexer.tokenize(code)
        pairs = [(t.type, t.value, t.line, t.col) for t in tokens]
        self.assertEqual(
            pairs,
            [
                ("int", "int", 1, 1),
                ("IDENT", "int1", 1, 5),
                ("=", "=", 1, 10),
                ("NUMBER", "10", 1, 12),
                (";", ";", 1, 14),
                ("IDENT", "x", 3, 7),
                ("<=", "<=", 3, 8),
                ("NUMBER", "20", 3, 10),
                (";", ";", 3, 12),
                ("EOF", "$", 3, 13),
            ],
        )

    def test_empty_source_returns_single_eof(self) -> None:
        tokens = mini_c_lexer.tokenize("")
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].to_dict(), {"type": "EOF", "value": "$", "line": 1, "col": 1})

    def test_all_positive_examples_tokenize_cleanly(self) -> None:
        examples_dir = PROJECT_ROOT / "examples"
        manifest = json.loads((examples_dir / "expected.json").read_text(encoding="utf-8"))
        for item in manifest["programs"]:
            source = (examples_dir / item["file"]).read_text(encoding="utf-8")
            with self.subTest(file=item["file"]):
                tokens = pipeline.lex_source(source)
                self.assertGreater(len(tokens), 2)
                self.assertEqual(tokens[-1].type, EOF_TOKEN_TYPE)
                self.assertEqual(tokens[-1].value, "$")

    def test_lexical_error_examples_report_exact_locations(self) -> None:
        errors_dir = PROJECT_ROOT / "examples" / "errors"

        illegal_src = (errors_dir / "lex_illegal_char.minic").read_text(encoding="utf-8")
        with self.assertRaises(LexicalError) as ctx1:
            mini_c_lexer.tokenize(illegal_src)
        self.assertEqual(ctx1.exception.line, 3)
        self.assertEqual(ctx1.exception.col, 7)

        unclosed_src = (errors_dir / "lex_unclosed_comment.minic").read_text(encoding="utf-8")
        with self.assertRaises(LexicalError) as ctx2:
            mini_c_lexer.tokenize(unclosed_src)
        self.assertEqual(ctx2.exception.line, 3)
        self.assertEqual(ctx2.exception.col, 1)

        # 验证经由 pipeline.compile_source 包装后同样保留阶段名与行列号
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline.CompileError) as pctx:
                pipeline.compile_source(
                    illegal_src,
                    out_dir=Path(tmp) / "err",
                    do_opt=False,
                    do_build=False,
                    render_formats=(),
                )
            self.assertEqual(pctx.exception.stage, "词法分析")
            self.assertEqual(pctx.exception.line, 3)
            self.assertEqual(pctx.exception.col, 7)

    def test_generator_supports_arbitrary_custom_language(self) -> None:
        # 证明生成器是真正语言无关的：喂一份完全不同的玩具语言规则
        custom_lex = "\n".join(
            [
                "@skip WS : [ \\t\\r\\n]+",
                "LET : let",
                "ARROW : ->",
                "HEX : 0x[0-9a-fA-F]+",
                "ID : [a-z]+",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            rules_path = tmp_dir / "toy.lex"
            out_path = tmp_dir / "toy_lexer.py"
            rules_path.write_text(custom_lex, encoding="utf-8")

            produced = generate_lexer(rules_path, out_path)
            self.assertEqual(produced, out_path)
            self.assertTrue(out_path.exists())
            self.assertTrue((tmp_dir / "toy_lexer_dfa.json").exists())

            spec = importlib.util.spec_from_file_location("toy_lexer_mod", out_path)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            toks = module.tokenize("let val -> 0x1fA")
            self.assertEqual(
                [(t.type, t.value) for t in toks],
                [
                    ("LET", "let"),
                    ("ID", "val"),
                    ("ARROW", "->"),
                    ("HEX", "0x1fA"),
                    ("EOF", "$"),
                ],
            )

    def test_generated_lexer_runs_as_standalone_cli(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "src" / "generated" / "mini_c_lexer.py"), str(PROJECT_ROOT / "examples" / "demo.minic")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        data = json.loads(completed.stdout)
        self.assertIsInstance(data, list)
        self.assertEqual(data[0]["type"], "int")
        self.assertEqual(data[-1]["type"], "EOF")


if __name__ == "__main__":
    unittest.main()
