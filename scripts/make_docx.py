"""把 docs/程序设计文档.md 转成可提交的 Word 文档。

用法：
    python scripts/make_docx.py [markdown路径] [输出路径]

默认：docs/程序设计文档.md -> docs/程序设计文档.docx
转换覆盖标题、段落、行内代码/加粗、表格、代码块、引用、列表与图片；
不伪造内容，只做排版。
"""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SRC = ROOT / "docs" / "程序设计文档.md"
DEFAULT_OUT = ROOT / "docs" / "程序设计文档.docx"

NAVY = RGBColor(0x17, 0x3B, 0x5C)
TEAL = RGBColor(0x1F, 0x9D, 0x8B)
INK = RGBColor(0x1C, 0x2B, 0x39)
MUTED = RGBColor(0x5B, 0x6B, 0x7A)

CN_BODY = "宋体"
CN_HEAD = "黑体"
CODE_FONT = "Consolas"

INLINE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def _shade(cell_or_par, hex_color: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    if hasattr(cell_or_par, "_tc"):
        tcPr = cell_or_par._tc.get_or_add_tcPr()
        tcPr.insert_element_before(
            shd,
            "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText",
            "w:vAlign", "w:hideMark", "w:headers", "w:cellIns",
            "w:cellDel", "w:cellMerge", "w:tcPrChange",
        )
    else:
        pPr = cell_or_par._p.get_or_add_pPr()
        pPr.insert_element_before(
            shd,
            "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
            "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
            "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
            "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
            "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
            "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
            "w:pPrChange",
        )


def par_border(par, color="1F9D8B", size="12", side="left", space="6") -> None:
    pPr = par._p.get_or_add_pPr()
    pBdr = pPr.find(qn("w:pBdr"))
    if pBdr is None:
        pBdr = OxmlElement("w:pBdr")
        pPr.insert_element_before(
            pBdr,
            "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
            "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
            "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
            "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
            "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
            "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
            "w:pPrChange",
        )
    el = OxmlElement(f"w:{side}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), size)
    el.set(qn("w:space"), space)
    el.set(qn("w:color"), color)
    pBdr.append(el)


def _tbl_insert(tblPr, el) -> None:
    tblPr.insert_element_before(
        el, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
        "w:tblCaption", "w:tblDescription", "w:tblPrChange",
    )


def cell_margins(table, top=40, bottom=40, left=80, right=80) -> None:
    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for name, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{name}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        mar.append(node)
    tblPr.insert_element_before(mar, "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")


def table_borders(table, color="D9E3EA") -> None:
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        borders.append(el)
    _tbl_insert(tblPr, borders)


def repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trPr.insert_element_before(el, "w:tblCellSpacing", "w:jc", "w:hidden", "w:ins", "w:del", "w:trPrChange")


def add_page_field(par) -> None:
    def field_run(kind: str | None = None, text: str | None = None):
        run = par.add_run()
        if kind:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
            run._r.append(el)
        if text:
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = text
            run._r.append(instr)

    field_run("begin")
    field_run(text=" PAGE ")
    field_run("end")


def set_style_font(style, name: str, size: float, bold=False, color=None) -> None:
    style.font.name = name
    style.font.size = Pt(size)
    style.font.bold = bold
    if color is not None:
        style.font.color.rgb = color
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), name)


def add_inline(par, text: str, size: float = 10.5, color=INK) -> None:
    """处理 **加粗**、`代码` 与 [文本](链接)。"""
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = par.add_run(part[2:-2])
            run.bold = True
            run.font.size = Pt(size)
            run.font.color.rgb = color
        elif part.startswith("`") and part.endswith("`"):
            run = par.add_run(part[1:-1])
            run.font.name = CODE_FONT
            run.font.size = Pt(size - 1)
            run.font.color.rgb = RGBColor(0x1F, 0x3B, 0x5C)
            rPr = run._r.get_or_add_rPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), "EEF3F6")
            rPr.append(shd)
        elif part.startswith("[") and "](" in part:
            m = re.match(r"\[([^\]]+)\]\(([^)]+)\)", part)
            label, url = m.group(1), m.group(2)
            label = label.replace("**", "").replace("`", "")
            run = par.add_run(label)
            run.font.size = Pt(size)
            run.font.color.rgb = NAVY
            run.underline = True
            if url.startswith("http"):
                tail = par.add_run(f"（{url}）")
                tail.font.size = Pt(size - 2)
                tail.font.color.rgb = MUTED
        else:
            run = par.add_run(part)
            run.font.size = Pt(size)
            run.font.color.rgb = color


class Converter:
    def __init__(self, md_text: str):
        self.lines = md_text.splitlines()
        self.doc = Document()
        self._setup_page()
        self._setup_styles()
        self.headings: list[tuple[int, str]] = []
        in_fence = False
        for line in self.lines:
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            m = re.match(r"^(#{1,3})\s+(.*)$", line)
            if m:
                self.headings.append((len(m.group(1)), m.group(2).strip()))

    # ---------- 页面与样式 ----------
    def _setup_page(self) -> None:
        sec = self.doc.sections[0]
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(2.4)
        sec.bottom_margin = Cm(2.2)
        sec.left_margin = Cm(2.5)
        sec.right_margin = Cm(2.2)

    def _setup_styles(self) -> None:
        normal = self.doc.styles["Normal"]
        set_style_font(normal, CN_BODY, 10.5, False, INK)
        pf = normal.paragraph_format
        pf.line_spacing = 1.4
        pf.space_after = Pt(4)

        sizes = {1: 18, 2: 15, 3: 13, 4: 12}
        for level, size in sizes.items():
            style = self.doc.styles[f"Heading {level}"]
            set_style_font(style, CN_HEAD, size, True, NAVY)
            style.paragraph_format.space_before = Pt(16 if level <= 2 else 10)
            style.paragraph_format.space_after = Pt(8 if level <= 2 else 4)
            style.paragraph_format.keep_with_next = True
            style.paragraph_format.line_spacing = 1.2

        title = self.doc.styles["Title"]
        set_style_font(title, CN_HEAD, 26, True, NAVY)

    def _setup_header_footer(self, sec=None) -> None:
        sec = sec or self.doc.sections[0]
        if sec is not self.doc.sections[0]:
            sec.header.is_linked_to_previous = False
            sec.footer.is_linked_to_previous = False
        hp = sec.header.paragraphs[0]
        hp.text = ""
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = hp.add_run("mini-C 编译器与编译器生成器 · 程序设计文档")
        r.font.size = Pt(8.5)
        r.font.color.rgb = MUTED
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = fp.add_run("第 ")
        r.font.size = Pt(9)
        r.font.color.rgb = MUTED
        add_page_field(fp)
        r = fp.add_run(" 页")
        r.font.size = Pt(9)
        r.font.color.rgb = MUTED

    # ---------- 封面与目录 ----------
    def cover(self) -> None:
        doc = self.doc
        for _ in range(4):
            doc.add_paragraph()
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("mini-C 编译器")
        r.font.name = CN_HEAD
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CN_HEAD)
        r.font.size = Pt(30)
        r.font.bold = True
        r.font.color.rgb = NAVY

        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("与编译器生成器")
        r.font.name = CN_HEAD
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CN_HEAD)
        r.font.size = Pt(30)
        r.font.bold = True
        r.font.color.rgb = NAVY

        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(18)
        r = p.add_run("《程序设计文档》")
        r.font.size = Pt(18)
        r.font.bold = True
        r.font.color.rgb = TEAL

        # 分隔线
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(10)
        par_border(p, color="1F9D8B", size="18", side="bottom", space="1")

        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        r = p.add_run("2026《编译原理》期末课程设计 · 4 人团队")
        r.font.size = Pt(12)
        r.font.color.rgb = MUTED

        for _ in range(4):
            doc.add_paragraph()

        info = [
            ("课程名称", "编译原理"),
            ("项目名称", "mini-C 编译器与编译器生成器"),
            ("团队分工", "A 词法生成 · B 语法生成 · C 语义与后端 · D 可视化/集成/测试/文档"),
            ("代码仓库", "https://github.com/Ryo-code-hub/mini-c-compiler"),
            ("文档版本", "v1.1（成员 D 总装 · A/B/C/D 联调实测完成，2026-12-18）"),
            ("完成日期", date.today().strftime("%Y-%m-%d")),
        ]
        table = doc.add_table(rows=len(info), cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        table_borders(table, "FFFFFF")
        for row, (k, v) in zip(table.rows, info):
            row.cells[0].width = Cm(3.4)
            row.cells[1].width = Cm(12.0)
            p0 = row.cells[0].paragraphs[0]
            r = p0.add_run(k)
            r.font.size = Pt(10.5)
            r.font.bold = True
            r.font.color.rgb = NAVY
            p1 = row.cells[1].paragraphs[0]
            r = p1.add_run(v)
            r.font.size = Pt(10.5)
            r.font.color.rgb = INK

        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(26)
        r = p.add_run("提交前请补全成员姓名、学号，并补齐过程材料截图。")
        r.font.size = Pt(9.5)
        r.font.color.rgb = MUTED

        doc.add_page_break()

    def toc(self) -> None:
        doc = self.doc
        p = doc.add_paragraph()
        r = p.add_run("目  录")
        r.font.name = CN_HEAD
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CN_HEAD)
        r.font.size = Pt(18)
        r.font.bold = True
        r.font.color.rgb = NAVY
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(14)

        for level, text in self.headings:
            if level == 1 and text.startswith("《程序设计文档》"):
                continue
            if level > 2:
                continue
            entry = doc.add_paragraph()
            entry.paragraph_format.left_indent = Cm(0.0 if level == 1 else 0.8)
            entry.paragraph_format.space_after = Pt(3)
            r = entry.add_run(text)
            r.font.size = Pt(11 if level == 1 else 10)
            r.font.bold = level == 1
            r.font.color.rgb = INK if level == 1 else MUTED
        doc.add_page_break()

    # ---------- 块级渲染 ----------
    def heading(self, level: int, text: str) -> None:
        if level == 1 and text.startswith("《程序设计文档》"):
            return
        h = self.doc.add_heading(level=min(level, 4))
        add_inline(h, text, size={1: 18, 2: 15, 3: 13, 4: 12}[min(level, 4)], color=NAVY)
        for run in h.runs:
            run.font.name = CN_HEAD
            run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CN_HEAD)
            run.bold = True

    def paragraph(self, text: str) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0)
        add_inline(p, text)

    def quote(self, lines: list[str]) -> None:
        text = " ".join(line[1:].strip() if line.startswith(">") else line for line in lines)
        text = text.strip()
        if not text:
            return
        p = self.doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.5)
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(6)
        add_inline(p, text, size=10, color=MUTED)
        for run in p.runs:
            run.font.size = Pt(10)
            if run.font.color.rgb == INK:
                run.font.color.rgb = MUTED
        par_border(p)

    def code(self, lines: list[str]) -> None:
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.left_indent = Cm(0.3)
        pf.right_indent = Cm(0.2)
        pf.space_before = Pt(4)
        pf.space_after = Pt(8)
        pf.line_spacing = 1.0
        _shade(p, "F4F7F9")
        par_border(p, color="D9E3EA", size="6", side="left", space="6")
        for i, line in enumerate(lines):
            run = p.add_run(line if line else " ")
            run.font.name = CODE_FONT
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0x1E, 0x2B, 0x36)
            if i < len(lines) - 1:
                run.add_break()

    def table(self, rows: list[list[str]]) -> None:
        if not rows:
            return
        ncols = len(rows[0])
        table = self.doc.add_table(rows=len(rows), cols=ncols)
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = True
        table_borders(table)
        cell_margins(table)
        for r_idx, row in enumerate(rows):
            for c_idx in range(ncols):
                cell = table.cell(r_idx, c_idx)
                cell.text = ""
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(1)
                p.paragraph_format.line_spacing = 1.1
                value = row[c_idx] if c_idx < len(row) else ""
                if r_idx == 0:
                    _shade(cell, "173B5C")
                    add_inline(p, value, size=9.5, color=RGBColor(0xFF, 0xFF, 0xFF))
                    for run in p.runs:
                        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                        run.bold = True
                else:
                    add_inline(p, value, size=9.5)
        repeat_header(table.rows[0])
        for row in table.rows:
            trPr = row._tr.get_or_add_trPr()
            cant = OxmlElement("w:cantSplit")
            trPr.insert_element_before(cant, "w:tblHeader", "w:tblCellSpacing", "w:jc", "w:hidden", "w:ins", "w:del", "w:trPrChange")
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def bullets(self, items: list[tuple[int, bool, str]]) -> None:
        counters: dict[int, int] = {}
        for indent, ordered, text in items:
            p = self.doc.add_paragraph()
            pf = p.paragraph_format
            pf.left_indent = Cm(0.75 + indent * 0.6)
            pf.first_line_indent = Cm(-0.45)
            pf.space_after = Pt(2)
            pf.line_spacing = 1.35
            if ordered:
                counters[indent] = counters.get(indent, 0) + 1
                prefix = f"{counters[indent]}. "
            else:
                counters[indent] = 0
                prefix = "• "
            r = p.add_run(prefix)
            r.font.size = Pt(10.5)
            r.font.color.rgb = TEAL
            add_inline(p, text)

    # ---------- 主流程 ----------
    def convert(self) -> None:
        self.cover()
        self.toc()
        first = self.doc.sections[0]
        first.header.is_linked_to_previous = False
        first.footer.is_linked_to_previous = False
        for p in first.header.paragraphs:
            p.text = ""
        for p in first.footer.paragraphs:
            p.text = ""
        body = self.doc.add_section(WD_SECTION.NEW_PAGE)
        self._setup_header_footer(body)

        i, n = 0, len(self.lines)
        pending_bullets: list[tuple[int, bool, str]] = []

        def flush_bullets():
            nonlocal pending_bullets
            if pending_bullets:
                self.bullets(pending_bullets)
                pending_bullets = []

        while i < n:
            line = self.lines[i]
            stripped = line.strip()

            if not stripped:
                flush_bullets()
                i += 1
                continue

            if stripped.startswith("```"):
                flush_bullets()
                fence = stripped[3:].strip()
                block: list[str] = []
                i += 1
                while i < n and not self.lines[i].strip().startswith("```"):
                    block.append(self.lines[i])
                    i += 1
                i += 1
                self.code(block)
                continue

            m = re.match(r"^(#{1,4})\s+(.*)$", line)
            if m:
                flush_bullets()
                self.heading(len(m.group(1)), m.group(2).strip())
                i += 1
                continue

            if stripped.startswith("|"):
                flush_bullets()
                rows: list[list[str]] = []
                while i < n and self.lines[i].strip().startswith("|"):
                    raw = self.lines[i].strip()
                    cells = [c.strip() for c in raw.strip("|").split("|")]
                    if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                        rows.append(cells)
                    i += 1
                self.table(rows)
                continue

            if stripped.startswith(">"):
                flush_bullets()
                block = []
                while i < n and self.lines[i].strip().startswith(">"):
                    block.append(self.lines[i].strip())
                    i += 1
                self.quote(block)
                continue

            if re.fullmatch(r"-{3,}|\*{3,}", stripped):
                flush_bullets()
                i += 1
                continue

            m = re.match(r"^(\s*)([-*+])\s+(.*)$", line)
            if m:
                indent = len(m.group(1)) // 2
                text = m.group(3)
                i += 1
                while i < n:
                    nxt = self.lines[i]
                    if not nxt.strip():
                        break
                    if re.match(r"^(\s*)([-*+]|\d+\.)\s+", nxt) or nxt.strip().startswith(("```", "|", ">", "#")):
                        break
                    text += " " + nxt.strip()
                    i += 1
                pending_bullets.append((indent, False, text))
                continue

            m = re.match(r"^(\s*)(\d+)\.\s+(.*)$", line)
            if m:
                indent = len(m.group(1)) // 2
                text = m.group(3)
                i += 1
                while i < n:
                    nxt = self.lines[i]
                    if not nxt.strip():
                        break
                    if re.match(r"^(\s*)([-*+]|\d+\.)\s+", nxt) or nxt.strip().startswith(("```", "|", ">", "#")):
                        break
                    text += " " + nxt.strip()
                    i += 1
                pending_bullets.append((indent, True, text))
                continue

            m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", stripped)
            if m:
                flush_bullets()
                self.image(m.group(1), m.group(2))
                i += 1
                continue

            flush_bullets()
            para: list[str] = []
            while i < n:
                cur = self.lines[i]
                if not cur.strip():
                    break
                if re.match(r"^(#{1,4})\s+", cur) or cur.strip().startswith(("```", "|", ">")):
                    break
                if re.match(r"^(\s*)([-*+]|\d+\.)\s+", cur):
                    break
                para.append(cur.strip())
                i += 1
            self.paragraph(" ".join(para))

        flush_bullets()

    def image(self, alt: str, src: str) -> None:
        path = Path(src)
        if not path.is_absolute():
            path = (ROOT / "docs" / src).resolve()
        if path.suffix.lower() == ".svg":
            candidate = path.with_suffix(".png")
            if candidate.exists():
                path = candidate
        if path.suffix.lower() in {".png", ".jpg", ".jpeg"} and path.exists():
            from PIL import Image

            with Image.open(path) as im:
                w, h = im.size
            width_cm = 16.2
            height_cm = width_cm * h / w
            if height_cm > 10.5:
                width_cm = 10.5 * w / h
                height_cm = 10.5
            if w / h > 1.6 and height_cm > 8.5:
                width_cm = 8.5 * w / h
            pic = self.doc.add_picture(str(path), width=Cm(width_cm))
            pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
            self.doc.paragraphs[-1].paragraph_format.keep_with_next = True
            cap = self.doc.add_paragraph(alt)
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap.paragraph_format.keep_together = True
            for run in cap.runs:
                run.font.size = Pt(9)
                run.font.color.rgb = MUTED
        else:
            p = self.doc.add_paragraph()
            r = p.add_run(f"[图：{alt}（{src}）]")
            r.font.size = Pt(9)
            r.font.color.rgb = MUTED
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def save(self, out: Path) -> None:
        self.doc.core_properties.title = "mini-C 编译器与编译器生成器 · 程序设计文档"
        self.doc.core_properties.subject = "2026 编译原理期末课程设计"
        self.doc.core_properties.author = "mini-C 团队"
        out.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(out)
        # 重新打开，验证文件可读
        check = Document(out)
        headings = sum(1 for p in check.paragraphs if p.style.name.startswith("Heading"))
        tables = len(check.tables)
        print(f"saved: {out} paragraphs={len(check.paragraphs)} headings={headings} tables={tables}")


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SRC
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT
    if not src.exists():
        raise SystemExit(f"找不到 Markdown：{src}")
    converter = Converter(src.read_text(encoding="utf-8"))
    converter.convert()
    converter.save(out)


if __name__ == "__main__":
    main()
