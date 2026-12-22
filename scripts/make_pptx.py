"""生成《mini-C 编译器与编译器生成器》答辩 PPT。

用法：
    python scripts/make_pptx.py [输出路径]

默认输出 ``docs/答辩PPT.pptx``。内容与 ``docs/答辩PPT大纲.md`` 对齐，
A/B/C 尚未合入的细节以「示意」标注，避免把未实测数据写成结论。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "答辩PPT.pptx"

# ---- 配色 ----
NAVY = RGBColor(0x0E, 0x27, 0x3F)
NAVY_2 = RGBColor(0x17, 0x3B, 0x5C)
TEAL = RGBColor(0x1F, 0x9D, 0x8B)
AMBER = RGBColor(0xE8, 0xA8, 0x3C)
INK = RGBColor(0x1C, 0x2B, 0x39)
MUTED = RGBColor(0x5B, 0x6B, 0x7A)
LIGHT = RGBColor(0xF3, 0xF6, 0xF9)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
CODE_BG = RGBColor(0xEE, 0xF3, 0xF6)
RED = RGBColor(0xB4, 0x3B, 0x3B)

CN_FONT = "微软雅黑"
CODE_FONT = "Consolas"

W, H = 13.333, 7.5


def set_run(run, size=16, bold=False, color=INK, font=CN_FONT, italic=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    run.font.name = font
    # 中文字体需要单独写 eastAsia，否则 PowerPoint 可能回退到宋体
    rpr = run._r.get_or_add_rPr()
    ea = rpr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}ea")
    if ea is None:
        from lxml import etree

        ea = etree.SubElement(rpr, "{http://schemas.openxmlformats.org/drawingml/2006/main}ea")
    ea.set("typeface", font)


def add_runs(p, text, size=16, bold=False, color=INK):
    """把 **强调** 与 `代码` 拆成不同 run，避免把 Markdown 记号带上台。"""
    for part in re.split(r"(\*\*.*?\*\*|`[^`]*`)", text):
        if not part:
            continue
        r = p.add_run()
        if part.startswith("**") and part.endswith("**"):
            r.text = part[2:-2]
            set_run(r, size, True, color)
        elif part.startswith("`") and part.endswith("`"):
            r.text = part[1:-1]
            set_run(r, max(size - 0.5, 8), False, NAVY_2, CODE_FONT)
        else:
            r.text = part
            set_run(r, size, bold, color)


def textbox(slide, x, y, w, h, text="", size=16, bold=False, color=INK,
            align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, font=CN_FONT, wrap=True):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(0.02)
    tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = align
    add_runs(p, text, size, bold, color)
    return box


def bullets(slide, x, y, w, h, items, size=17, gap=8, color=INK):
    """items: [(level, text)] 或 ["text"]；level 0/1 控制缩进与字号。"""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    first = True
    for item in items:
        level, text = item if isinstance(item, tuple) else (0, item)
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_after = Pt(gap)
        p.line_spacing = 1.18
        p.level = level
        # 悬挂缩进：换行后对齐正文，而不是顶到项目符号左侧
        pPr = p._p.get_or_add_pPr()
        if level == 0:
            pPr.set("marL", str(int(Inches(0.28))))
            pPr.set("indent", str(int(-Inches(0.28))))
        else:
            pPr.set("marL", str(int(Inches(0.66))))
            pPr.set("indent", str(int(-Inches(0.24))))
        if level == 0:
            prefix = "▍ "
            sz = size
            cl = color
            bold = False
        else:
            prefix = "· "
            sz = size - 2
            cl = MUTED
            bold = False
        r = p.add_run()
        r.text = prefix
        set_run(r, sz, True, TEAL if level == 0 else MUTED)
        # 支持 **强调** 与 `代码` 两种行内片段
        for part in re.split(r"(\*\*.*?\*\*|`[^`]*`)", text):
            if not part:
                continue
            r = p.add_run()
            if part.startswith("**") and part.endswith("**"):
                r.text = part[2:-2]
                set_run(r, sz, True, cl)
            elif part.startswith("`") and part.endswith("`"):
                r.text = part[1:-1]
                set_run(r, sz - 0.5, False, NAVY_2, CODE_FONT)
            else:
                r.text = part
                set_run(r, sz, bold, cl)
    return box


def codebox(slide, x, y, w, h, code, size=12.5, color=INK):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.adjustments[0] = 0.06
    shape.fill.solid()
    shape.fill.fore_color.rgb = CODE_BG
    shape.line.color.rgb = RGBColor(0xD6, 0xE0, 0xE6)
    shape.line.width = Pt(0.75)
    tf = shape.text_frame
    tf.word_wrap = False
    tf.margin_left = Inches(0.18)
    tf.margin_right = Inches(0.12)
    tf.margin_top = Inches(0.12)
    tf.margin_bottom = Inches(0.08)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    first = True
    for line in code.split("\n"):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = PP_ALIGN.LEFT
        p.space_after = Pt(0)
        p.line_spacing = 1.15
        r = p.add_run()
        r.text = line or " "
        set_run(r, size, False, color, CODE_FONT)
    return shape


def add_slide(prs, title, kicker, page):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = WHITE
    # 顶部深色标题带
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(W), Inches(1.05))
    bar.fill.solid()
    bar.fill.fore_color.rgb = NAVY
    bar.line.fill.background()
    # 左侧强调条
    acc = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.14), Inches(1.05))
    acc.fill.solid()
    acc.fill.fore_color.rgb = TEAL
    acc.line.fill.background()
    textbox(slide, 0.5, 0.13, 9.6, 0.34, kicker.upper(), 11.5, True, RGBColor(0x8E, 0xC9, 0xC0))
    textbox(slide, 0.5, 0.42, 11.4, 0.55, title, 27, True, WHITE)
    # 页脚
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(7.12), Inches(W - 1.0), Pt(0.75))
    line.fill.solid()
    line.fill.fore_color.rgb = RGBColor(0xDD, 0xE4, 0xEA)
    line.line.fill.background()
    textbox(slide, 0.5, 7.18, 9.5, 0.26,
            "mini-C 编译器与编译器生成器  ·  2026 编译原理课程设计", 9.5, False, MUTED)
    textbox(slide, W - 1.35, 7.18, 0.85, 0.26, f"{page:02d} / 14", 9.5, False, MUTED, PP_ALIGN.RIGHT)
    return slide


def add_table(slide, x, y, w, h, rows, widths=None, header=True, size=12):
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(h))
    table = shape.table
    if widths:
        for i, cw in enumerate(widths):
            table.columns[i].width = Inches(cw)
    for r, row in enumerate(rows):
        table.rows[r].height = Inches(h / len(rows))
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            cell.margin_left = cell.margin_right = Inches(0.07)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if header and r == 0:
                cell.fill.fore_color.rgb = NAVY_2
            else:
                cell.fill.fore_color.rgb = LIGHT
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if c == 0 and len(rows[0]) > 3 else PP_ALIGN.LEFT
            r0 = p.add_run()
            r0.text = str(value)
            set_run(r0, size, header and r == 0, WHITE if (header and r == 0) else INK)
    return table


def chip(slide, x, y, w, h, text, fill=TEAL, color=WHITE, size=12):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.adjustments[0] = 0.25
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    shp.line.fill.background()
    tf = shp.text_frame
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    set_run(r, size, True, color)
    return shp


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def build() -> Path:
    prs = Presentation()
    prs.slide_width = Inches(W)
    prs.slide_height = Inches(H)

    # ---------- 1 封面 ----------
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg = s.background.fill
    bg.solid()
    bg.fore_color.rgb = NAVY
    band = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(4.62), Inches(W), Inches(0.06))
    band.fill.solid()
    band.fill.fore_color.rgb = TEAL
    band.line.fill.background()
    textbox(s, 0.9, 1.55, 11.6, 0.4, "2026《编译原理》期末课程设计", 15, True, RGBColor(0x8E, 0xC9, 0xC0))
    textbox(s, 0.9, 2.0, 11.6, 1.0, "mini-C 编译器", 46, True, WHITE)
    textbox(s, 0.9, 2.95, 11.6, 1.0, "与编译器生成器", 46, True, WHITE)
    textbox(s, 0.9, 4.85, 11.6, 0.45,
            "先生成分析器，再编译程序 —— 一条可复现的编译流水线", 18, False, RGBColor(0xC9, 0xD6, 0xE0))
    textbox(s, 0.9, 5.55, 7.4, 0.34, "成员 A · B · C · D（答辩前填写真实姓名与学号）", 13, False, RGBColor(0xA9, 0xB8, 0xC6))
    textbox(s, 0.9, 5.95, 7.4, 0.34, "GitHub：github.com/Ryo-code-hub/mini-c-compiler", 12, False, RGBColor(0x8E, 0xC9, 0xC0))
    textbox(s, 0.9, 6.55, 11.5, 0.3, "15 分钟：演讲 10 分钟 + 问答 5 分钟", 11.5, False, RGBColor(0x7F, 0x93, 0xA6))
    notes(s, "开场一句话：我们做的不是手写分析器，而是先实现语言无关的词法/语法分析器生成器，"
             "再用生成出来的分析器编译 mini-C，最后走 LLVM 得到可执行文件。"
             "整套流程有 CLI、Web、可视化和测试支撑。")

    # ---------- 2 目标与架构 ----------
    s = add_slide(prs, "项目目标与总体架构", "Overview", 2)
    for i, (t, sub) in enumerate([
        ("生成器", "规则 → 自动产出分析器"),
        ("完整前端", "词法 / 语法 / 语义 / AST"),
        ("可运行后端", "LLVM IR → opt → 机器码"),
    ]):
        x = 0.55 + i * 4.22
        card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(1.35), Inches(3.95), Inches(0.98))
        card.adjustments[0] = 0.12
        card.fill.solid()
        card.fill.fore_color.rgb = LIGHT if i != 1 else RGBColor(0xE6, 0xF4, 0xF1)
        card.line.color.rgb = RGBColor(0xD9, 0xE3, 0xEA)
        tf = card.text_frame
        tf.margin_left = Inches(0.18)
        p = tf.paragraphs[0]
        r = p.add_run(); r.text = t
        set_run(r, 16, True, NAVY)
        p2 = tf.add_paragraph()
        r2 = p2.add_run(); r2.text = sub
        set_run(r2, 11.5, False, MUTED)

    def box(x, y, w, h, text, fill=WHITE, edge=NAVY_2, color=INK, size=11.5, bold=True):
        shp = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        shp.adjustments[0] = 0.12
        shp.fill.solid(); shp.fill.fore_color.rgb = fill
        shp.line.color.rgb = edge; shp.line.width = Pt(1)
        tf = shp.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Inches(0.04)
        tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
        r = p.add_run(); r.text = text
        set_run(r, size, bold, color)
        return shp

    def arrow(x, y, w=0.34):
        shp = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x), Inches(y), Inches(w), Inches(0.18))
        shp.fill.solid(); shp.fill.fore_color.rgb = TEAL
        shp.line.fill.background()

    # 第一行：规则 → 生成器 → 分析器
    box(0.55, 2.65, 3.55, 0.78, "语言规则\nrules/minic.lex · rules/minic.cfg")
    arrow(4.14, 2.95)
    box(4.52, 2.65, 3.55, 0.78, "编译器生成器\n正则→NFA→DFA / CFG→LR(1)")
    arrow(8.11, 2.95)
    box(8.49, 2.65, 4.2, 0.78, "生成的独立分析器\nmini_c_lexer.py · mini_c_parser.py")

    # 第二行：编译流水线
    flow = ["Token", "AST", "语义检查", "LLVM IR", "opt / clang", "运行"]
    x = 0.55
    for i, t in enumerate(flow):
        box(x, 4.0, 1.78, 0.74, t, fill=RGBColor(0xF7, 0xFB, 0xFA) if i % 2 == 0 else WHITE)
        if i < len(flow) - 1:
            arrow(x + 1.82, 4.27, 0.24)
        x += 2.06

    down = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(1.35), Inches(3.52), Inches(0.22), Inches(0.38))
    down.fill.solid(); down.fill.fore_color.rgb = TEAL
    down.line.fill.background()

    textbox(s, 0.55, 4.92, 11.9, 0.32, "横切能力：Graphviz 可视化  ·  统一 CLI  ·  Web 演示  ·  pytest 测试集", 12.5, True, NAVY_2)
    textbox(s, 0.55, 5.35, 12.2, 1.35,
            "四个模块只依赖共享数据契约（Token / AST / 错误），因此可以并行开发；"
            "D 负责的可视化、CLI、Web 和测试都建立在契约之上，不反向依赖任何人的内部实现。",
            13.5, False, MUTED)
    notes(s, "架构分两层：上层是生成器（语言无关），下层是 mini-C 编译流水线。"
             "关键点是接口契约：Token 四字段、AST 的 node_type/line/col、统一错误三件套。"
             "契约稳定，四个人才能并行；D 的模块只依赖契约，通过动态入口发现 A/B/C。")

    # ---------- 3 生成器 ----------
    s = add_slide(prs, "编译器生成器：从规则到分析器", "Generator", 3)
    textbox(s, 0.55, 1.35, 5.6, 0.3, "输入：两份语言规则", 15, True, TEAL)
    codebox(s, 0.55, 1.72, 5.85, 2.25,
            "# rules/minic.lex（词法）\n"
            "KEYWORD  int|if|else|while|read|write\n"
            "IDENT    [a-zA-Z_][a-zA-Z0-9_]*\n"
            "NUMBER   [0-9]+\n"
            "OP       ==|!=|<=|>=|<|>|\\+|-|\\*|/", size=12)
    codebox(s, 0.55, 4.15, 5.85, 1.55,
            "# rules/minic.cfg（语法，节选）\n"
            "IfStmt -> if ( Expr ) Stmt\n"
            "IfStmt -> if ( Expr ) Stmt else Stmt\n"
            "AddExpr -> AddExpr + Term # BinOp(+)\n"
            "Factor  -> ( Expr )", size=12)
    textbox(s, 6.75, 1.35, 5.9, 0.3, "输出：真正可运行的分析器", 15, True, TEAL)
    bullets(s, 6.75, 1.75, 5.95, 3.9, [
        "**generate** 一条命令产出 `src/generated/*.py`",
        "生成文件自带 DFA 转移表 / ACTION·GOTO 表与驱动循环",
        "不依赖生成时的进程，可单独 import 调用",
        "分析器只认规则，换一门语言只需换规则文件",
        (1, "词法：Thompson NFA → 子集法 → 最小化"),
        (1, "语法：FIRST/FOLLOW → LR(1) 项目集 → 分析表"),
    ], size=14.5)
    add_table(s, 6.75, 5.05, 5.95, 1.35, [
        ["对比项", "手写分析器", "生成器方案"],
        ["新增语法", "改代码 + 回归", "改规则 + 重新生成"],
        ["实现复用", "每门语言重写", "生成器与语言无关"],
    ], widths=[1.9, 1.95, 2.1], size=10.5)
    notes(s, "强调生成器是语言无关的：输入是规则，输出是标准 Python 分析器。"
             "生成的 lexer/parser 不是伪代码，main 里直接 import 就能跑。"
             "对比手写：新增语法只改规则，生成器本身不动。")

    # ---------- 4 词法 ----------
    s = add_slide(prs, "词法：正则 → NFA → DFA → 最小化", "Lexer · 成员 A", 4)
    steps = [("正则", "解析 + 预处理"), ("NFA", "Thompson 构造"), ("DFA", "子集法确定化"), ("最小 DFA", "等价状态合并")]
    x = 0.55
    for i, (t, sub) in enumerate(steps):
        shp = s.shapes.add_shape(MSO_SHAPE.CHEVRON, Inches(x), Inches(1.4), Inches(2.95), Inches(0.95))
        shp.fill.solid(); shp.fill.fore_color.rgb = NAVY if i < 3 else TEAL
        shp.line.fill.background()
        tf = shp.text_frame
        tf.margin_left = Inches(0.12); tf.margin_right = Inches(0.02)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
        r = p.add_run(); r.text = t
        set_run(r, 15, True, WHITE)
        p2 = tf.add_paragraph(); p2.alignment = PP_ALIGN.CENTER
        r2 = p2.add_run(); r2.text = sub
        set_run(r2, 9.5, False, RGBColor(0xD5, 0xE3, 0xEE) if i < 3 else RGBColor(0xE4, 0xF6, 0xF2))
        x += 3.12
    bullets(s, 0.55, 2.75, 6.1, 3.9, [
        "**Thompson**：每个正则片段一个 ε-NFA，拼接/分支/闭包三类组合",
        "**子集法**：ε-closure + move，DFA 的一个状态 = NFA 状态集合",
        "**最小化**：终态/非终态初始划分，按转移目标细化到不动点",
        "**最长匹配**：能继续走就继续走，走不动时回退到最后一个接受态",
        "**关键字优先**：关键字规则排在 IDENT 前，接受动作先查关键字表",
    ], size=14.5)
    codebox(s, 7.0, 2.75, 5.7, 2.55,
            "// 最长匹配伪代码\n"
            "state = start\n"
            "for ch in source:\n"
            "    if no transition: break\n"
            "    state = move(state, ch)\n"
            "    if state in accept: last = pos\n"
            "rollback(last)  // 回退多读的字符", size=11.5)
    textbox(s, 7.0, 5.55, 5.7, 1.0,
            "main 实测：`minic.lex` 生成 DFA 46 个状态，最小化后 44 个"
            "（合并 2 个等价状态）；规则见 `rules/minic.lex`。", 11.5, False, MUTED)
    notes(s, "这一页讲词法生成器。核心是四个经典算法串起来：Thompson、子集法、最小化。"
             "最长匹配和关键字优先是 DFA 驱动器里的两个策略，不是另写规则。"
             "实测 main 的规则生成 46 个 DFA 状态，最小化后 44 个。")

    # ---------- 5 LR(1) ----------
    s = add_slide(prs, "语法：LR(1) 项目集与 ACTION / GOTO", "Parser · 成员 B", 5)
    bullets(s, 0.55, 1.35, 6.05, 3.1, [
        "**拓广文法** S' → S，接受项目 `[S' → S·, $]`",
        "**项目** `[A → α·β, a]`：点位置 + 向前看符号 a",
        "**closure / goto** 求项目集规范族，直到不动点",
        "**FIRST/FOLLOW** 参与闭包与归约项目的展望符计算",
        "**LR(1)** 用具体向前看符号，区分能力优于 SLR(1)",
    ], size=14.5)
    codebox(s, 0.55, 4.55, 6.05, 2.1,
            "closure(I):\n"
            "  for [A -> α·Bβ, a] in I:\n"
            "    for b in FIRST(βa):\n"
            "      add [B -> ·γ, b]\n"
            "goto(I, X):\n"
            "  J = { [A -> αX·β, a] }\n"
            "  return closure(J)", size=11.5)
    add_table(s, 7.0, 1.35, 5.75, 2.35, [
        ["状态", "if", "else", "int", "IDENT", "$"],
        ["I0", "s13", "", "s14", "s3", "r4"],
        ["I7", "", "", "", "", "acc"],
        ["I244", "r16", "s255", "r16", "r16", "r16"],
        ["I256", "r16", "s262", "r16", "r16", ""],
    ], widths=[0.95, 0.85, 0.9, 0.85, 0.95, 0.9], size=10.5)
    textbox(s, 7.0, 3.85, 5.8, 0.3, "ACTION 表真实节选（main 生成：264 状态 / 1267 格）", 10.5, False, MUTED)
    bullets(s, 7.0, 4.25, 5.8, 2.4, [
        "移进填 `sN`，归约填 `rN`，接受填 `acc`",
        "GOTO 表处理非终结符转移",
        "冲突按约定消解并记录日志，不静默覆盖",
    ], size=13)
    notes(s, "语法生成器：文法拓广、项目、闭包、goto、分析表。"
             "强调 LR(1) 的向前看符号是具体终结符，而不是 FOLLOW 集合，所以冲突更少。"
             "表格是 main 上真实生成的 ACTION 表节选：38 条产生式、264 个状态；"
             "I244 与 I256 在 else 上出现移进/归约冲突，按约定优先移进。")

    # ---------- 6 悬空 else ----------
    s = add_slide(prs, "悬空 else 与错误定位", "Parser", 6)
    codebox(s, 0.55, 1.35, 5.9, 2.05,
            "if (e1)\n"
            "    if (e2)\n"
            "        s1\n"
            "    else\n"
            "        s2      // else 属于哪个 if？", size=13)
    bullets(s, 0.55, 3.65, 6.0, 2.1, [
        "到达 `if (e) Stmt · else` 时同时存在移进与归约",
        "**移进优先** ⇒ else 绑定最近的未配对 if，符合语言直觉",
        "归约会绑定外层 if，语义完全不同，必须避免",
    ], size=14)
    textbox(s, 6.95, 1.35, 5.85, 0.3, "语法错误如何给提示", 15, True, TEAL)
    bullets(s, 6.95, 1.75, 5.9, 2.2, [
        "错误 token 来自词法阶段的 line / col",
        "期望集合 = 当前状态 ACTION 行里所有移进终结符",
        "报错后停止，避免错误级联掩盖首个问题",
    ], size=13.5)
    codebox(s, 6.95, 4.35, 5.85, 1.5,
            "编译失败：[语法分析] 第 2 行 第 1 列\n"
            "  期望: ;  或  =\n"
            "  实际: IDENT 'x'\n"
            "  源码: x = 1;", size=11.5)
    textbox(s, 6.95, 6.0, 5.85, 0.6,
            "格式示意：真实行列号与期望集合由 B 的 parser 输出。", 10.5, False, MUTED)
    textbox(s, 0.55, 5.95, 6.0, 0.9, "错误样例：`examples/errors/syntax_missing_semicolon.minic`", 11.5, False, MUTED)
    notes(s, "悬空 else 是最经典的移进-归约冲突。我们的约定是移进，让 else 绑定最近未配对 if。"
             "错误提示除了行号列号，还给期望 token 集合，这个集合直接来自 ACTION 表当前状态。")

    # ---------- 7 语义 ----------
    s = add_slide(prs, "语义分析：块级作用域符号表", "Semantics · 成员 C", 7)
    bullets(s, 0.55, 1.35, 6.1, 3.7, [
        "符号表 = `list[dict[str, SymbolInfo]]` 作用域栈",
        "进入 `CompoundStmt` 压栈，退出弹栈；查找从栈顶向下",
        "三类必检：未声明使用、同作用域重复声明、除零",
        "IR 变量名带作用域编号：`%x_s1`、`%x_s2`，避免遮蔽冲突",
        "报错统一携带 line / col / message，CLI 与 Web 共用格式",
    ], size=14.5)
    codebox(s, 7.05, 1.35, 5.65, 2.55,
            "// 遮蔽示例\n"
            "int x = 1;      // %x_s1\n"
            "{\n"
            "    int x = 2;  // %x_s2\n"
            "    write(x);   // 读 %x_s2\n"
            "}\n"
            "write(x);       // 读 %x_s1", size=11.5)
    add_table(s, 7.05, 4.15, 5.65, 1.6, [
        ["检查", "触发条件", "错误阶段"],
        ["未声明", "标识符查栈失败", "semantics"],
        ["重复声明", "当前栈帧已存在", "semantics"],
        ["除零", "除数为常量 0", "semantics"],
    ], widths=[1.3, 2.55, 1.8], size=10.5)
    textbox(s, 0.55, 5.55, 6.1, 1.0, "示例：`examples/05_scope.minic`、`examples/errors/semantic_*.minic`", 11.5, False, MUTED)
    notes(s, "语义分析是块级作用域栈。遮蔽不是改名，而是查找从栈顶开始；"
             "生成 IR 时给变量带作用域编号，保证两个 x 是两个栈槽。"
             "三类错误都有负向样例。")

    # ---------- 8 IR ----------
    s = add_slide(prs, "LLVM IR 生成、优化与执行", "Backend · 成员 C", 8)
    codebox(s, 0.55, 1.35, 6.15, 3.35,
            "define i32 @main() {\n"
            "entry:\n"
            "  %n_s1 = alloca i32\n"
            "  %i_s1 = alloca i32\n"
            "  %sum_s1 = alloca i32\n"
            "  %t1 = load i32, ptr %i_s1\n"
            "  %t2 = load i32, ptr %n_s1\n"
            "  %t3 = icmp sle i32 %t1, %t2\n"
            "  %t4 = zext i1 %t3 to i32\n"
            "  %t5 = icmp ne i32 %t4, 0\n"
            "  br i1 %t5, label %while.body1, label %while.end2\n"
            "while.body1:\n"
            "  ...", size=10.5)
    bullets(s, 7.1, 1.35, 5.7, 3.4, [
        "指令集最小：`alloca / load / store / add / sub / mul / sdiv / icmp / br / call / ret`",
        "`if` / `while` 编译为基本块 + `br`，标签由生成器统一编号",
        "算术值作条件：`icmp ne i32 %v, 0` 转 `i1`",
        "关系值作普通值：`zext i1 to i32` 统一为 `i32`",
        "`read`/`write` 绑定 `scanf`/`printf`",
    ], size=13.5)
    codebox(s, 7.1, 4.95, 5.7, 1.55,
            "opt -S -O2 out.ll -o out_opt.ll\n"
            "clang out_opt.ll -o program.exe\n"
            "program.exe   # 现场输入输出", size=11.5)
    textbox(s, 0.55, 5.08, 6.15, 1.3,
            "节选自 `examples/demo.minic` 的真实 IR（共 55 行、3 个 alloca）。"
            "选择文本 IR + 命令行：可读、可 diff，便于展示 O2 前后对比。", 12, False, MUTED)
    notes(s, "后端选择文本 LLVM IR，用 opt 和 clang 命令行完成优化与机器码。"
             "两条类型规则要讲清楚：条件统一 i1，关系值统一 i32。"
             "代码框是 main 上 demo.minic 编译出的真实节选；本机缺 LLVM，"
             "O2 前后差异与机器码执行在装有 opt/clang 的机器上补测。")

    # ---------- 9 可视化 ----------
    s = add_slide(prs, "可视化：DOT / SVG / 无 Graphviz 降级", "Visualizer · 成员 D", 9)
    steps = [("AST / DFA", "Python 对象"), (".dot", "稳定节点 ID"), ("SVG / PNG", "dot -Gdpi=200")]
    x = 0.55
    for t, sub in steps:
        box = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(1.4), Inches(3.2), Inches(0.9))
        box.adjustments[0] = 0.12
        box.fill.solid(); box.fill.fore_color.rgb = NAVY
        box.line.fill.background()
        tf = box.text_frame; tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
        r = p.add_run(); r.text = t
        set_run(r, 15, True, WHITE)
        p2 = tf.add_paragraph(); p2.alignment = PP_ALIGN.CENTER
        r2 = p2.add_run(); r2.text = sub
        set_run(r2, 9.5, False, RGBColor(0xC9, 0xD8, 0xE4))
        if x < 8:
            ar = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x + 3.3), Inches(1.75), Inches(0.35), Inches(0.2))
            ar.fill.solid(); ar.fill.fore_color.rgb = TEAL; ar.line.fill.background()
        x += 3.75
    bullets(s, 0.55, 2.75, 6.15, 3.5, [
        "同一输入 DOT 节点 ID 稳定（n0、n1…），方便版本对比",
        "AST 按语句/表达式/容器着色，tooltip 带行号列号",
        "DFA 初态小黑点、终态双圈，最小化前后并排导出",
        "渲染失败只告警，不阻断编译主流程",
        "有 dot 用标准布局；无 dot 时用内置 SVG 兜底",
    ], size=14)
    codebox(s, 7.0, 2.75, 5.75, 2.05,
            "# 有 Graphviz\n"
            "dot -Tsvg -Gdpi=200 ast.dot -o ast.svg\n\n"
            "# 无 Graphviz：纯标准库\n"
            "render_ast(ast, out_dir, formats=['svg'])\n"
            "# -> fallback=True, 仍输出 ast.svg\n"
            "// 降级原因写入 warnings", size=11)
    textbox(s, 7.0, 5.05, 5.75, 0.9,
            "内置渲染：AST 分层树 + 贝塞尔边；DFA 圆周布局 + 自环/弯曲边。"
            "答辩机器没装 Graphviz 也能出图。", 12, False, MUTED)
    notes(s, "可视化不是装饰：AST 图用来讲语法树形状，DFA 图用来讲最小化前后差异。"
             "本机 Graphviz 被应用控制策略拦截，所以做了纯 Python SVG 兜底，"
             "这也是我们演示不中断的保障；有 dot 时仍走标准布局。")

    # ---------- 10 CLI / Web ----------
    s = add_slide(prs, "统一 CLI 与 Web 演示", "Tooling · 成员 D", 10)
    add_table(s, 0.55, 1.35, 6.15, 3.6, [
        ["命令", "作用"],
        ["doctor", "自检 12 项依赖与模块"],
        ["generate", "运行生成器产出分析器"],
        ["compile", "编译并持久化全部产物"],
        ["run", "编译并运行，喂 stdin"],
        ["viz", "只导出 AST / DFA 图"],
        ["web", "启动本地演示页"],
    ], widths=[1.55, 4.6], size=11.5)
    bullets(s, 7.0, 1.35, 5.8, 3.3, [
        "一次 compile 落盘：`tokens.json`、`ast.json`、`.ll`、`_opt.ll`、可执行文件、图、`report.json`",
        "退出码约定：0 成功 / 1 编译错误 / 2 参数或环境错误",
        "`--json` 报告便于脚本化与 CI",
        "CLI 与 Web 共用同一条 `compile_source` 流水线",
    ], size=13)
    cards = [("Token", "表格"), ("AST", "SVG + JSON"), ("DFA", "最小化前后"), ("IR", "原始 / 优化")]
    cards2 = [("运行", "stdout/stderr"), ("报告", "阶段耗时"), ("规则", "lex/cfg"), ("错误", "行列号")]
    for i, (t, sub) in enumerate(cards + cards2):
        col = i % 4
        row = i // 4
        x = 0.55 + col * 3.12
        y = 5.25 + row * 0.72
        c = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(2.9), Inches(0.6))
        c.adjustments[0] = 0.2
        c.fill.solid(); c.fill.fore_color.rgb = LIGHT
        c.line.color.rgb = RGBColor(0xD9, 0xE3, 0xEA)
        tf = c.text_frame; tf.margin_left = Inches(0.14)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        r = p.add_run(); r.text = t + "  "
        set_run(r, 11.5, True, NAVY)
        r2 = p.add_run(); r2.text = sub
        set_run(r2, 10.5, False, MUTED)
    notes(s, "CLI 六个子命令，重点是 compile：一条命令把 Token、AST、IR、图、可执行文件和报告全部落盘。"
             "Web 是同一流水线上的演示壳，8 个 Tab 对应答辩要看的东西。零第三方依赖，离线可用。")

    # ---------- 11 测试 ----------
    s = add_slide(prs, "测试集与五类语句覆盖", "Testing · 成员 D", 11)
    add_table(s, 0.55, 1.35, 6.2, 3.55, [
        ["类别", "数量", "代表样例"],
        ["正向（五类语句）", "6", "demo / 01_io … 05_scope"],
        ["词法错误", "2", "非法字符、未闭合注释"],
        ["语法错误", "3", "缺分号、括号不匹配、连续比较"],
        ["语义错误", "3", "未声明、重复声明、除零"],
        ["pytest 用例", "153/9", "通过 / 跳过（跳过均为缺 LLVM）"],
    ], widths=[2.1, 0.95, 3.15], size=11)
    bullets(s, 7.0, 1.35, 5.85, 3.5, [
        "`expected.json` 是示例与测试的唯一真源",
        "正向：编译后比对 stdout；负向：断言阶段 + 行号",
        "A/B/C 已合入：前端到 IR 与错误断言在真实模块上全通过",
        "缺 `opt`/`clang` 时仅 9 个机器码执行/环境用例 skip",
        "当前：153 passed / 9 skipped / 34 subtests passed",
    ], size=13)
    codebox(s, 0.55, 5.15, 6.2, 1.3,
            "python -m pytest -q\n"
            "# 153 passed, 9 skipped, 34 subtests passed\n"
            "python -m src.cli compile examples/demo.minic --run", size=11.5)
    textbox(s, 7.0, 5.2, 5.85, 1.4,
            "负向样例精确到行列号；演示时切一个缺分号样例，"
            "就能看到「阶段 + 行号 + 期望 Token」的完整报错。", 12, False, MUTED)
    notes(s, "测试分两层：单元测试覆盖可视化、流水线、CLI、Web；端到端测试覆盖五类语句和三类错误。"
             "A/B/C 已合入，pytest 实测 153 通过、9 跳过，跳过全是本机缺 LLVM 的机器码执行与环境用例。")

    # ---------- 12 演示 ----------
    s = add_slide(prs, "现场演示：一键编译 + Web 八 Tab", "Demo", 12)
    codebox(s, 0.55, 1.35, 6.3, 2.2,
            "python -m src.cli doctor\n"
            "python -m src.cli compile examples/demo.minic\n"
            "python -m src.cli compile examples/demo.minic --run\n"
            "python -m src.cli viz examples/demo.minic --format svg\n"
            "python -m src.cli web --port 8000", size=11.5)
    bullets(s, 0.55, 4.3, 6.3, 2.4, [
        "先看目录：Token / AST / IR / 图 / 可执行文件 / report.json",
        "再切错误样例，展示行列号与期望 Token",
        "最后开 Web，按 Tab 讲 AST、DFA、IR、运行输出",
    ], size=13.5)
    textbox(s, 7.15, 1.35, 5.7, 0.3, "演示纪律", 15, True, TEAL)
    bullets(s, 7.15, 1.75, 5.7, 4.6, [
        "提前在答辩机跑 `doctor`，清空 `output/` 防旧产物",
        "准备 2 分钟录屏兜底，防现场环境故障",
        "每个 Tab 只讲一句「它验证了什么」",
        "出错不掩饰：直接展示错误信息与定位能力",
        "时间不够时优先演示 compile --run 与 Web 的 AST / 运行输出",
    ], size=13)
    notes(s, "演示流程固定成五步，提前排练。重点是让评委看到一条命令的产物，"
             "以及错误样例的定位能力。Web 只点三个 Tab：AST、DFA、运行输出，避免超时。")

    # ---------- 13 协作 ----------
    s = add_slide(prs, "团队协作与过程管理", "Process", 13)
    bullets(s, 0.55, 1.35, 6.2, 4.5, [
        "共享契约先行：Token / AST / 错误 / 目录结构",
        "main 受保护，业务代码只走 feature 分支 + PR",
        "Conventional Commits；每人 3~5 次 PR",
        "每 PR 至少 1 名队友实质评审后再合并",
        "Issues 拆分任务并指派，看板 Todo / In Progress / Done",
        "联调顺序 A → B → C → D，按阶段验收",
    ], size=13.5)
    textbox(s, 7.0, 1.35, 5.8, 0.3, "D 的 PR（均已合并）", 15, True, TEAL)
    pr_items = [
        ("#1", "feat/viz", "可视化与 SVG 兜底", "→ main"),
        ("#2", "feat/pipeline-cli", "流水线与 CLI", "→ feat/viz"),
        ("#3", "feat/web", "Web 演示页", "→ feat/pipeline-cli"),
        ("#4", "feat/examples-docs", "示例、测试与文档", "→ feat/web"),
    ]
    y = 1.8
    for num, branch, what, base in pr_items:
        chip(s, 7.0, y, 0.62, 0.5, num, NAVY)
        textbox(s, 7.75, y + 0.03, 5.0, 0.24, f"{branch}  {base}", 11.5, True, INK, font=CODE_FONT)
        textbox(s, 7.75, y + 0.26, 5.0, 0.24, what, 10.5, False, MUTED)
        y += 0.72
    textbox(s, 7.0, 4.75, 5.8, 1.35,
            "PR #1~#15 已合并（含 A/B/C 的实现与联调修复 PR #15）；"
            "过程材料（Contributors / Commit / Issues / 看板 / PR 评审截图）"
            "从真实页面截取，见 `docs/过程管理指南.md`。", 11.5, False, MUTED)
    notes(s, "过程管理不是形式：契约先行让四个人能并行；PR 评审保证代码被第二个人读过；"
             "看板让进度可见。D 的改动拆成 4 个可独立评审的 PR，按依赖顺序合并；"
             "联调修复另走 PR #15，评审意见修改后复核通过并合并。"
             "截图必须来自真实操作，不伪造。")

    # ---------- 14 总结 ----------
    s = add_slide(prs, "总结与展望", "Summary", 14)
    quads = [
        ("完成度", "生成器 + 前端 + 后端 + 可视化 + CLI/Web + 测试"),
        ("难点", "LR(1) 项目集、DFA 最小化、IR 类型统一"),
        ("不足", "本机缺 Graphviz/LLVM，真实渲染与机器码执行待补测"),
        ("展望", "更多语法特性、错误恢复、优化 Pass 可视化"),
    ]
    for i, (t, body) in enumerate(quads):
        col, row = i % 2, i // 2
        x = 0.55 + col * 6.2
        y = 1.45 + row * 2.35
        card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(5.85), Inches(1.95))
        card.adjustments[0] = 0.08
        card.fill.solid(); card.fill.fore_color.rgb = LIGHT
        card.line.color.rgb = RGBColor(0xD9, 0xE3, 0xEA)
        tf = card.text_frame
        tf.vertical_anchor = MSO_ANCHOR.TOP
        tf.margin_left = Inches(0.28); tf.margin_right = Inches(0.2)
        tf.margin_top = Inches(0.22); tf.margin_bottom = Inches(0.12)
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        r = p.add_run(); r.text = t
        set_run(r, 15, True, TEAL)
        p2 = tf.add_paragraph()
        p2.alignment = PP_ALIGN.LEFT
        p2.space_before = Pt(4)
        r2 = p2.add_run(); r2.text = body
        set_run(r2, 13, False, INK)
        p2.line_spacing = 1.3
    band = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.55), Inches(6.2), Inches(12.2), Inches(0.62))
    band.adjustments[0] = 0.25
    band.fill.solid(); band.fill.fore_color.rgb = NAVY
    band.line.fill.background()
    tf = band.text_frame
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = "我们交付的不只是一个编译器，而是一条可复现的编译流水线。"
    set_run(r, 15, True, WHITE)
    notes(s, "收尾：完成度、难点、不足、展望各一句。"
             "最后落到那句话：交付的是可复现流水线 —— 规则可换、产物可查、错误可定位、演示可离线。")

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    return out


if __name__ == "__main__":
    path = build()
    print(f"saved: {path} ({path.stat().st_size} bytes)")
