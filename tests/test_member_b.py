"""Parser checkpoints independent of native LLVM and pytest installation."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import warnings

from src import pipeline
from src.common.errors import ParserError
from src.common.token import Token
from src.generated.mini_c_lexer import tokenize
from src.generated.mini_c_parser import parse
from src.parser_gen import generate_parser
from src.parser_gen.lr import grammar, tables

ROOT = Path(__file__).resolve().parents[1]


class ParserTests(unittest.TestCase):
    def test_canonical_lr1_not_slr(self):
        # Assignment grammar where LR(1) lookahead prevents a spurious SLR reduce.
        rules, shift = grammar("S -> L = R\nS -> R\nL -> * R\nL -> IDENT\nR -> L")
        _, _, _, first, _, follow, conflicts = tables(rules, shift)
        self.assertEqual(first["S"], {"*", "IDENT"})
        self.assertIn("=", follow["R"])
        self.assertFalse(conflicts)

    def test_reports_unexpected_conflict(self):
        rules, shift = grammar("E -> E + E\nE -> IDENT")
        with warnings.catch_warnings(record=True) as issues:
            warnings.simplefilter("always")
            *_, conflicts = tables(rules, shift)
        self.assertTrue(any(not c["expected"] for c in conflicts))
        self.assertTrue(issues)

    def test_precedence_and_left_associativity(self):
        a, b = parse(tokenize("write(1+2*3);write(9-3-2);")).statements
        self.assertEqual((a.value.op, a.value.right.op), ("+", "*"))
        self.assertEqual((b.value.op, b.value.left.op), ("-", "-"))

    def test_else_binds_to_inner_if(self):
        outer, = parse(tokenize("if (1) if (2) write(3); else write(4);")).statements
        self.assertIsNone(outer.else_stmt)
        self.assertEqual(outer.then_stmt.else_stmt.value.value, 4)

    def test_empty_and_epsilon_position(self):
        self.assertEqual(parse(tokenize("")).statements, [])
        block, decl = parse(tokenize("{} int x;")).statements
        self.assertEqual(block.statements, [])
        self.assertIsNone(decl.init)

    def test_error_line_column_and_expected(self):
        with self.assertRaises(ParserError) as caught:
            parse(tokenize("int x\nwrite(x);"))
        self.assertEqual((caught.exception.line, caught.exception.col), (2, 1))
        self.assertIn(";", caught.exception.message)
        with self.assertRaises(ParserError):
            parse(tokenize("write(1 < 2 < 3);"))

    def test_repeatable_generation_and_conflict_report(self):
        with TemporaryDirectory() as tmp:
            out = generate_parser(ROOT / "rules/minic.cfg", Path(tmp) / "mini_c_parser.py")
            # 用 read_text 统一换行符：Windows 下 core.autocrlf=true 时检出的
            # 生成器文件是 CRLF，而生成器按 newline="\n" 写出 LF，字节比对会误报。
            self.assertEqual(out.read_text(encoding="utf-8"),
                             (ROOT / "src/generated/mini_c_parser.py").read_text(encoding="utf-8"))
            meta = json.loads(out.with_name("mini_c_parser_tables.json").read_text(encoding="utf-8"))
            self.assertEqual(len(meta["rules"]), 38)  # 37 handout rules + augmentation
            self.assertTrue(meta["conflicts"])
            self.assertTrue(all(c["expected"] and c["terminal"]=="else"
                                for c in meta["conflicts"]))

    def test_changed_grammar_changes_accepted_language(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "one.cfg").write_text("Begin -> IDENT\n")
            out = generate_parser(path / "one.cfg", path / "one.py")
            spec = importlib.util.spec_from_file_location("other_grammar", out)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            eof = Token("EOF", "$", 1, 2)
            self.assertEqual(module.parse([Token("IDENT", "x", 1, 1), eof]).value, "x")
            with self.assertRaises(ParserError):
                module.parse([Token("NUMBER", "0", 1, 1), eof])

    def test_group_sources_to_ir(self):
        cases = json.loads((ROOT / "examples/expected.json").read_text(encoding="utf-8"))
        with TemporaryDirectory() as tmp:
            for item in cases["programs"]:
                with self.subTest(file=item["file"]):
                    source = (ROOT / "examples" / item["file"]).read_text(encoding="utf-8")
                    result = pipeline.compile_source(source, out_dir=Path(tmp) / Path(item["file"]).stem,
                                                     do_opt=False, do_build=False, render_formats=())
                    self.assertEqual(result.ast.node_type, "Program")
                    self.assertIn("define i32 @main", result.ir)
            for item in cases["errors"]:
                with self.subTest(file=item["file"]):
                    source = (ROOT / "examples" / item["file"]).read_text(encoding="utf-8")
                    dest = Path(tmp) / Path(item["file"]).stem
                    if item["file"].endswith("semantic_divide_zero.minic"):
                        # The C contract currently warns on division by zero.
                        from src.semantics import SemanticAnalyzer
                        semantic = SemanticAnalyzer()
                        semantic.analyze(parse(tokenize(source)))
                        self.assertTrue(any("除以常量 0" in m for m in semantic.warnings))
                        continue
                    with self.assertRaises(pipeline.CompileError) as caught:
                        pipeline.compile_source(source, out_dir=dest, do_opt=False,
                                                do_build=False, render_formats=())
                    self.assertEqual(caught.exception.stage, item["stage"])
                    self.assertGreater(caught.exception.line, 0)
                    if item["stage"] == "语法分析":
                        self.assertFalse((dest / "ast.json").exists())
                        self.assertFalse(list(dest.glob("*.ll")))
