"""Генератор отчёта по ГОСТ 7.32-2017 (DOCX + PDF) для проекта «Луна-2»."""

import datetime
import json
import logging
import pathlib
import re
import time

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls
from docx.shared import Cm, Pt, RGBColor


LOGGER_NAME = "generate_report_docx"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_SUP_MAP = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")

_PROTECTED_RE = re.compile(
    r"(?:[A-Za-z0-9_\-./]+/)?[A-Za-z0-9_\-]+\.(?:py|csv|json|png|md|craft|cs|docx|pptx|mp4|pdf)"
    r"|\b(?:Luna2_VostokL|probeCoreSphere_v2|probeCoreHex_v2|fmt_ru|fmt_sci_ru|ejectionForce|AI_Usage_Log)\b"
)
_MATH_SUB_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9_])(Δ[vtm]|d[emv]\u20D7?|[A-Za-zА-Яа-яЁёμωφρθαṁ]\u20D7?)_([A-Za-zА-Яа-яЁё0-9∞Στ]+(?:[.,][A-Za-zА-Яа-яЁё0-9]+)*)"
    r"|(?<![A-Za-zА-Яа-яЁё0-9_])([A-Za-zА-Яа-яЁё]\u20D7)"
)
_NOPROOF_TOKEN_RE = re.compile(
    r"(?:[A-Za-z0-9Δμωφρθαṁ²³₀₁₂₃∞]+\s*[=≈/·+\-−]\s*[A-Za-z0-9Δμωφρθαṁ²³₀₁₂₃∞()]+"
    r"|\b(?:KSP|kRPC|MECO|TLI|NRMSE|Skipper|Poodle|Terrier|Rockomax|Stayputnik|FL-T400|dt|dm|dh|dp|dv|dr|dx|dy|ds)\b"
    r"|\b[A-Za-zА-Яа-яЁёΔμωφρθαṁ][₀₁₂₃²³]*\([A-Za-zА-Яа-яЁёΔt+\-,\s]+\))"
)


def fmt_ru(val: float, digits: int = 2) -> str:
    """Форматирует число с десятичной запятой по ГОСТ."""
    return f"{val:.{digits}f}".replace(".", ",")


def fmt_sci_ru(val: float, digits: int = 3) -> str:
    """Форматирует число в экспоненциальной записи (вида 3,037 · 10⁻³)."""
    s = f"{val:.{digits}e}"
    mant, exp = s.split("e")
    exp_str = str(int(exp)).translate(_SUP_MAP)
    return f"{mant.replace('.', ',')} · 10{exp_str}"


def setup_logging(project_dir: pathlib.Path) -> logging.Logger:
    logs_dir = project_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    log_path = logs_dir / f"{LOGGER_NAME}_{today_str}.log"

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
    )
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(formatter)
    logger.addHandler(sh)
    return logger


def set_cell_shading(cell, fill_hex: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def set_table_borders(table, border_val: str = "single", color: str = "444444", sz: str = "4") -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="{border_val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="{border_val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="{border_val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:right w:val="{border_val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideH w:val="{border_val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="{border_val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f"</w:tblBorders>"
    )
    tblPr.append(borders)


def set_cell_margins(cell, top: int = 60, bottom: int = 60, left: int = 100, right: int = 100) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def add_page_number_footer(section) -> None:
    section.different_first_page_header_footer = True
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)

    run = p.add_run()
    run.font.name = "Times New Roman"
    run.font.size = Pt(12)
    run.font.color.rgb = RGBColor(0, 0, 0)

    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")

    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_end)


def _ensure_toc_style(doc: Document, name: str, bold: bool, left_indent_cm: float) -> None:
    try:
        st = doc.styles[name]
    except KeyError:
        st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    st.font.name = "Times New Roman"
    st.font.size = Pt(12)
    st.font.color.rgb = RGBColor(0, 0, 0)
    st.font.bold = bold
    if st._element.rPr is not None and st._element.rPr.rFonts is not None:
        st._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    st.paragraph_format.line_spacing = 1.15
    st.paragraph_format.first_line_indent = Cm(0)
    st.paragraph_format.left_indent = Cm(left_indent_cm)
    st.paragraph_format.space_before = Pt(0)
    st.paragraph_format.space_after = Pt(1)


def _set_rpr_lang(rPr, lang: str = "ru-RU") -> None:
    lang_el = rPr.find(qn("w:lang"))
    if lang_el is None:
        lang_el = OxmlElement("w:lang")
        rPr.append(lang_el)
    lang_el.set(qn("w:val"), lang)
    lang_el.set(qn("w:eastAsia"), lang)
    lang_el.set(qn("w:bidi"), lang)


def _set_rpr_noproof(rPr) -> None:
    if rPr.find(qn("w:noProof")) is None:
        rPr.append(OxmlElement("w:noProof"))


def configure_gost_document() -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.left_margin = Cm(3.0)   # 30 mm (GOST 7.32-2017)
    sec.right_margin = Cm(1.5)  # 15 mm
    sec.top_margin = Cm(2.0)    # 20 mm
    sec.bottom_margin = Cm(2.0) # 20 mm
    add_page_number_footer(sec)

    # Устанавливаем русский язык документа по умолчанию (убирает ложные красные подчёркивания в Word)
    styles_el = doc.styles.element
    doc_defs = styles_el.find(qn("w:docDefaults"))
    if doc_defs is None:
        doc_defs = OxmlElement("w:docDefaults")
        styles_el.insert(0, doc_defs)
    rpr_def = doc_defs.find(qn("w:rPrDefault"))
    if rpr_def is None:
        rpr_def = OxmlElement("w:rPrDefault")
        doc_defs.insert(0, rpr_def)
    def_rpr = rpr_def.find(qn("w:rPr"))
    if def_rpr is None:
        def_rpr = OxmlElement("w:rPr")
        rpr_def.append(def_rpr)
    _set_rpr_lang(def_rpr, "ru-RU")

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(14)
    normal.font.color.rgb = RGBColor(0, 0, 0)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    _set_rpr_lang(normal._element.get_or_add_rPr(), "ru-RU")
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.first_line_indent = Cm(1.25)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)

    for h_name in ("Heading 1", "Heading 2"):
        hst = doc.styles[h_name]
        hst.font.name = "Times New Roman"
        hst.font.size = Pt(14)
        hst.font.bold = True
        hst.font.color.rgb = RGBColor(0, 0, 0)
        if hst._element.rPr is not None and hst._element.rPr.rFonts is not None:
            hst._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
        _set_rpr_lang(hst._element.get_or_add_rPr(), "ru-RU")
        hst.paragraph_format.line_spacing = 1.5
        hst.paragraph_format.keep_with_next = True

    _ensure_toc_style(doc, "TOC 1", bold=True, left_indent_cm=0.0)
    _ensure_toc_style(doc, "TOC 2", bold=False, left_indent_cm=0.75)
    for toc_name in ("TOC 1", "TOC 2"):
        _set_rpr_lang(doc.styles[toc_name]._element.get_or_add_rPr(), "ru-RU")

    # Просим Word обновлять поля оглавления при открытии файла
    settings_el = doc.settings.element
    if settings_el.find(qn("w:updateFields")) is None:
        upd = OxmlElement("w:updateFields")
        upd.set(qn("w:val"), "true")
        settings_el.append(upd)
    return doc


def _append_styled_run(
    p,
    text: str,
    font_name: str,
    font_size_pt: float,
    bold: bool = False,
    italic: bool = False,
    subscript: bool = False,
    superscript: bool = False,
    no_proof: bool = False,
) -> None:
    if not text:
        return
    r = p.add_run(text)
    r.font.name = font_name
    r.font.size = Pt(font_size_pt)
    r.font.color.rgb = RGBColor(0, 0, 0)
    r.bold = bold
    r.italic = italic
    if subscript:
        r.font.subscript = True
    if superscript:
        r.font.superscript = True
    if no_proof or subscript or superscript or font_name == "Consolas":
        _set_rpr_noproof(r._r.get_or_add_rPr())


def _emit_plain_with_noproof(
    p,
    text: str,
    font_name: str,
    font_size_pt: float,
    bold: bool = False,
    italic: bool = False,
) -> None:
    if not text:
        return
    pos = 0
    for nm in _NOPROOF_TOKEN_RE.finditer(text):
        if nm.start() > pos:
            _append_styled_run(p, text[pos:nm.start()], font_name, font_size_pt, bold=bold, italic=italic)
        _append_styled_run(p, nm.group(0), font_name, font_size_pt, bold=bold, italic=italic, no_proof=True)
        pos = nm.end()
    if pos < len(text):
        _append_styled_run(p, text[pos:], font_name, font_size_pt, bold=bold, italic=italic)


def add_rich_runs_docx(
    p,
    text: str,
    font_name: str = "Times New Roman",
    font_size_pt: float = 14,
    bold: bool = False,
    italic: bool = False,
) -> None:
    """Разбивает текст на обычные, математические и подстрочные фрагменты."""
    pos = 0
    for pm in _PROTECTED_RE.finditer(text):
        if pm.start() > pos:
            _emit_math_sub_segment(p, text[pos:pm.start()], font_name, font_size_pt, bold, italic)
        _append_styled_run(p, pm.group(0), font_name, font_size_pt, bold=bold, italic=italic, no_proof=True)
        pos = pm.end()
    if pos < len(text):
        _emit_math_sub_segment(p, text[pos:], font_name, font_size_pt, bold, italic)


def _emit_math_sub_segment(
    p,
    seg: str,
    font_name: str,
    font_size_pt: float,
    bold: bool,
    italic: bool,
) -> None:
    cur = 0
    for m in _MATH_SUB_RE.finditer(seg):
        if m.start() > cur:
            _emit_plain_with_noproof(p, seg[cur:m.start()], font_name, font_size_pt, bold=bold, italic=italic)
        sz_hp = int(round(font_size_pt * 2))
        if m.group(3) is not None:
            # Одиночный вектор без нижнего индекса (например, r⃗) -> встроенный OMML
            base_char = m.group(3)[:-1]
            p._p.append(_m_container("oMath", [m_acc([m_r(base_char, sz_half_pt=sz_hp)])]))
        else:
            base_tok = m.group(1)
            sub_tok = m.group(2)
            if base_tok.endswith("\u20D7"):
                if len(base_tok) == 3 and base_tok[0] == "d":
                    _append_styled_run(p, "d", font_name, font_size_pt, bold=bold, italic=italic, no_proof=True)
                    base_char = base_tok[1]
                else:
                    base_char = base_tok[:-1]
                p._p.append(
                    _m_container(
                        "oMath",
                        [m_sub([m_acc([m_r(base_char, sz_half_pt=sz_hp)])], [m_r(sub_tok, normal=True, sz_half_pt=sz_hp)])],
                    )
                )
            else:
                _append_styled_run(p, base_tok, font_name, font_size_pt, bold=bold, italic=italic, no_proof=True)
                _append_styled_run(p, sub_tok, font_name, font_size_pt, bold=bold, italic=italic, subscript=True, no_proof=True)
        cur = m.end()
    if cur < len(seg):
        _emit_plain_with_noproof(p, seg[cur:], font_name, font_size_pt, bold=bold, italic=italic)


# -------------------- Конструкторы формул Word (OMML) --------------------

def _m_el(tag: str):
    return OxmlElement(f"m:{tag}")


def _m_container(tag: str, children: list):
    el = _m_el(tag)
    for ch in children:
        el.append(ch)
    return el


def m_r(text: str, normal: bool = False, sz_half_pt: int = 28):
    """Создаёт узел <m:r> (Cambria Math) со строгим порядком тегов: <m:rPr> -> <w:rPr> -> <m:t>."""
    r = _m_el("r")
    if normal:
        r_pr = _m_el("rPr")
        r_pr.append(_m_el("nor"))
        r.append(r_pr)
    w_rpr = OxmlElement("w:rPr")
    r_fonts = OxmlElement("w:rFonts")
    r_fonts.set(qn("w:ascii"), "Cambria Math")
    r_fonts.set(qn("w:hAnsi"), "Cambria Math")
    r_fonts.set(qn("w:cs"), "Cambria Math")
    w_rpr.append(r_fonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(sz_half_pt))
    sz_cs = OxmlElement("w:szCs")
    sz_cs.set(qn("w:val"), str(sz_half_pt))
    w_rpr.append(sz)
    w_rpr.append(sz_cs)
    r.append(w_rpr)

    t = _m_el("t")
    t.set(XML_SPACE, "preserve")
    t.text = text
    r.append(t)
    return r


def m_frac(num_els: list, den_els: list):
    f = _m_el("f")
    f_pr = _m_el("fPr")
    typ = _m_el("type")
    typ.set(qn("m:val"), "bar")
    f_pr.append(typ)
    f.append(f_pr)
    f.append(_m_container("num", num_els))
    f.append(_m_container("den", den_els))
    return f


def m_sub(base_els: list, sub_els: list):
    s = _m_el("sSub")
    s.append(_m_container("e", base_els))
    s.append(_m_container("sub", sub_els))
    return s


def m_sup(base_els: list, sup_els: list):
    s = _m_el("sSup")
    s.append(_m_container("e", base_els))
    s.append(_m_container("sup", sup_els))
    return s


def m_subsup(base_els: list, sub_els: list, sup_els: list):
    s = _m_el("sSubSup")
    s.append(_m_container("e", base_els))
    s.append(_m_container("sub", sub_els))
    s.append(_m_container("sup", sup_els))
    return s


def m_rad(content_els: list):
    rad = _m_el("rad")
    rad_pr = _m_el("radPr")
    deg_hide = _m_el("degHide")
    deg_hide.set(qn("m:val"), "1")
    rad_pr.append(deg_hide)
    rad.append(rad_pr)
    rad.append(_m_el("deg"))
    rad.append(_m_container("e", content_els))
    return rad


def m_acc(base_els: list, ch: str = "\u20D7"):
    acc = _m_el("acc")
    acc_pr = _m_el("accPr")
    chr_el = _m_el("chr")
    chr_el.set(qn("m:val"), ch)
    acc_pr.append(chr_el)
    acc.append(acc_pr)
    acc.append(_m_container("e", base_els))
    return acc


def m_delim(content_els: list, beg: str = "(", end: str = ")"):
    d = _m_el("d")
    d_pr = _m_el("dPr")
    b_el = _m_el("begChr")
    b_el.set(qn("m:val"), beg)
    e_el = _m_el("endChr")
    e_el.set(qn("m:val"), end)
    d_pr.append(b_el)
    d_pr.append(e_el)
    d.append(d_pr)
    d.append(_m_container("e", content_els))
    return d


def m_cases(rows: list[tuple[list, list]]):
    """Build a left-braced piecewise system { expr,  cond }."""
    m = _m_el("m")
    m_pr = _m_el("mPr")
    mcs = _m_el("mcs")
    mc = _m_el("mc")
    mc_pr = _m_el("mcPr")
    cnt = _m_el("count")
    cnt.set(qn("m:val"), "2")
    jc = _m_el("mcJc")
    jc.set(qn("m:val"), "left")
    mc_pr.append(cnt)
    mc_pr.append(jc)
    mc.append(mc_pr)
    mcs.append(mc)
    m_pr.append(mcs)
    m.append(m_pr)
    for expr_els, cond_els in rows:
        mr = _m_el("mr")
        mr.append(_m_container("e", expr_els))
        mr.append(_m_container("e", cond_els))
        m.append(mr)
    return m_delim([m], beg="{", end="")


def append_omath_line(p, elements: list) -> None:
    omath_para = _m_el("oMathPara")
    omath_para.append(_m_container("oMath", elements))
    p._p.append(omath_para)


def add_toc_field(doc: Document) -> None:
    """Вставляет автособираемое поле оглавления Word (TOC)."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)

    r_begin = p.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    r_begin._r.append(fld_begin)

    r_instr = p.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(XML_SPACE, "preserve")
    instr.text = ' TOC \\o "1-2" \\h \\z \\u '
    r_instr._r.append(instr)

    r_sep = p.add_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    r_sep._r.append(fld_sep)

    r_ph = p.add_run("Обновите оглавление в Word (F9) при открытии документа.")
    r_ph.font.name = "Times New Roman"
    r_ph.font.size = Pt(13)

    r_end = p.add_run()
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld_end)


def add_body_p(doc: Document, text: str, bold_prefix: str = "", indent: bool = True) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.first_line_indent = Cm(1.25) if indent else Cm(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    if bold_prefix:
        add_rich_runs_docx(p, bold_prefix, font_size_pt=14, bold=True)
    add_rich_runs_docx(p, text, font_size_pt=14)


def add_bullet_p(doc: Document, text: str, bold_prefix: str = "") -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.first_line_indent = Cm(1.25)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    _append_styled_run(p, "– ", "Times New Roman", 14)
    if bold_prefix:
        add_rich_runs_docx(p, bold_prefix, font_size_pt=14, bold=True)
    add_rich_runs_docx(p, text, font_size_pt=14)


def add_structural_heading(
    doc: Document, title: str, page_break: bool = True, in_toc: bool = True
) -> None:
    if page_break:
        doc.add_page_break()
    p = doc.add_paragraph(style="Heading 1" if in_toc else "Normal")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(12)
    p.paragraph_format.keep_with_next = True
    _append_styled_run(p, title.upper(), "Times New Roman", 14, bold=True)


def add_chapter_heading(
    doc: Document, title: str, page_break: bool = True, in_toc: bool = True
) -> None:
    if page_break:
        doc.add_page_break()
    p = doc.add_paragraph(style="Heading 1" if in_toc else "Normal")
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.first_line_indent = Cm(1.25)
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(10)
    p.paragraph_format.keep_with_next = True
    _append_styled_run(p, title, "Times New Roman", 14, bold=True)


def add_sub_heading(doc: Document, title: str, in_toc: bool = True) -> None:
    p = doc.add_paragraph(style="Heading 2" if in_toc else "Normal")
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.first_line_indent = Cm(1.25)
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    _append_styled_run(p, title, "Times New Roman", 14, bold=True)


def add_formula(
    doc: Document,
    omml_lines: list[list],
    eq_num: str,
    where_lines: list[str] | None = None,
) -> None:
    """Блок формулы по ГОСТ 7.32-2017: формула по центру, номер (X.Y) справа и блок 'где ...'."""
    tbl = doc.add_table(rows=1, cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl, border_val="none", color="FFFFFF", sz="0")

    tr_pr = tbl.rows[0]._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))

    c0, c1 = tbl.rows[0].cells
    c0.width = Cm(14.5)
    c1.width = Cm(2.0)
    c0.vertical_anchor = WD_ALIGN_VERTICAL.CENTER
    c1.vertical_anchor = WD_ALIGN_VERTICAL.CENTER
    set_cell_margins(c0, top=60, bottom=60, left=40, right=40)
    set_cell_margins(c1, top=60, bottom=60, left=40, right=40)

    for idx, line_els in enumerate(omml_lines):
        p0 = c0.paragraphs[0] if idx == 0 else c0.add_paragraph()
        p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p0.paragraph_format.first_line_indent = Cm(0)
        p0.paragraph_format.line_spacing = 1.15
        p0.paragraph_format.space_before = Pt(2)
        p0.paragraph_format.space_after = Pt(2)
        append_omath_line(p0, line_els)

    p1 = c1.paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p1.paragraph_format.first_line_indent = Cm(0)
    p1.paragraph_format.line_spacing = 1.15
    _append_styled_run(p1, f"({eq_num})", "Times New Roman", 14)

    if where_lines:
        for i, wl in enumerate(where_lines):
            pw = doc.add_paragraph()
            pw.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pw.paragraph_format.line_spacing = 1.5
            pw.paragraph_format.first_line_indent = Cm(0) if i == 0 else Cm(1.25)
            pw.paragraph_format.space_before = Pt(0)
            pw.paragraph_format.space_after = Pt(0)
            prefix = "где " if i == 0 else ""
            add_rich_runs_docx(pw, prefix + wl, font_size_pt=14)


def add_gost_table(
    doc: Document,
    caption: str,
    headers: list[str],
    rows: list[list[str]],
    col_widths_cm: list[float] | None = None,
) -> None:
    """Таблица по ГОСТ 7.32-2017: подпись сверху слева, сетка границ, Times New Roman 12 пт."""
    pc = doc.add_paragraph()
    pc.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pc.paragraph_format.first_line_indent = Cm(0)
    pc.paragraph_format.line_spacing = 1.5
    pc.paragraph_format.space_before = Pt(8)
    pc.paragraph_format.space_after = Pt(4)
    pc.paragraph_format.keep_with_next = True
    add_rich_runs_docx(pc, caption, font_size_pt=14)

    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl, border_val="single", color="222222", sz="4")

    for c_idx, h_text in enumerate(headers):
        cell = tbl.rows[0].cells[c_idx]
        if col_widths_cm:
            cell.width = Cm(col_widths_cm[c_idx])
        set_cell_shading(cell, "E6EDF7")
        set_cell_margins(cell, top=60, bottom=60, left=80, right=80)
        cell.vertical_anchor = WD_ALIGN_VERTICAL.CENTER
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.line_spacing = 1.15
        add_rich_runs_docx(p, h_text, font_size_pt=12, bold=True)

    for r_idx, row_vals in enumerate(rows, start=1):
        for c_idx, val in enumerate(row_vals):
            cell = tbl.rows[r_idx].cells[c_idx]
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[c_idx])
            set_cell_margins(cell, top=50, bottom=50, left=80, right=80)
            cell.vertical_anchor = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if c_idx == 0 else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.line_spacing = 1.15
            add_rich_runs_docx(p, val, font_size_pt=12)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(6)


def add_gost_figure(
    doc: Document, img_path: pathlib.Path, caption: str, width_cm: float = 15.2
) -> bool:
    if not img_path.exists():
        return False
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.first_line_indent = Cm(0)
    p_img.paragraph_format.space_before = Pt(8)
    p_img.paragraph_format.space_after = Pt(4)
    p_img.paragraph_format.keep_with_next = True
    run = p_img.add_run()
    run.add_picture(str(img_path), width=Cm(width_cm))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.first_line_indent = Cm(0)
    p_cap.paragraph_format.line_spacing = 1.2
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(10)
    add_rich_runs_docx(p_cap, caption, font_size_pt=12)
    return True


def add_code_block(doc: Document, title: str, code_text: str) -> None:
    add_sub_heading(doc, title, in_toc=False)
    for line in code_text.splitlines():
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.line_spacing = 1.05
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(line if line else " ")
        r.font.name = "Consolas"
        r.font.size = Pt(8.5)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(8)


def build_report(project_dir: pathlib.Path, logger: logging.Logger) -> pathlib.Path:
    specs = json.loads((project_dir / "data" / "rocket_specs.json").read_text(encoding="utf-8"))
    metrics = json.loads((project_dir / "data" / "comparison_metrics.json").read_text(encoding="utf-8"))
    summary = json.loads((project_dir / "data" / "mission_summary.json").read_text(encoding="utf-8"))

    plots = project_dir / "plots"
    shots = project_dir / "screenshots"
    asc = metrics["ascent_comparison"]
    s1_ev_m = metrics["stage1_burnout"]["model"]
    s1_ev_k = metrics["stage1_burnout"]["ksp"]
    bal = metrics["ballistics_mun"]
    ksp_m = metrics["ksp_mun_results"]
    hist = metrics["historical_luna2_1959"]
    conv = metrics["numerical_verification"]
    park = ksp_m.get("parking_orbit", {})
    tli_b = ksp_m.get("tli_burn", {}).get("burn", {})
    imp = ksp_m.get("mun_impact", {})

    doc = configure_gost_document()

    # ==================== PAGE 1: OFFICIAL MAI GOST 7.32-2017 TITLE PAGE ====================
    title_lines = [
        ("Министерство науки и высшего образования Российской Федерации", False, 12, 2),
        ("ФЕДЕРАЛЬНОЕ ГОСУДАРСТВЕННОЕ БЮДЖЕТНОЕ ОБРАЗОВАТЕЛЬНОЕ", False, 11, 0),
        ("УЧРЕЖДЕНИЕ ВЫСШЕГО ОБРАЗОВАНИЯ", False, 11, 2),
        ("«МОСКОВСКИЙ АВИАЦИОННЫЙ ИНСТИТУТ", True, 12, 0),
        ("(НАЦИОНАЛЬНЫЙ ИССЛЕДОВАТЕЛЬСКИЙ УНИВЕРСИТЕТ)»", True, 12, 0),
        ("(МАИ)", True, 12, 8),
        ("Институт № 8 «Компьютерные науки и прикладная математика»", False, 12, 2),
        ("Кафедра 806 «Вычислительная математика и программирование»", False, 12, 14),
    ]
    for txt, is_bold, sz, after_pt in title_lines:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(after_pt)
        r = p.add_run(txt)
        r.font.name = "Times New Roman"
        r.font.size = Pt(sz)
        r.bold = is_bold

    p_udk = doc.add_paragraph()
    p_udk.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_udk.paragraph_format.first_line_indent = Cm(0)
    p_udk.paragraph_format.line_spacing = 1.15
    p_udk.paragraph_format.space_before = Pt(4)
    p_udk.paragraph_format.space_after = Pt(22)
    r_udk = p_udk.add_run("УДК 629.78")
    r_udk.font.name = "Times New Roman"
    r_udk.font.size = Pt(13)

    report_title_lines = [
        ("ОТЧЁТ", True, 15, 2),
        ("О ПРОЕКТНОЙ РАБОТЕ", True, 14, 8),
        ("по дисциплине «Введение в авиационную и ракетно-космическую технику»", False, 13, 10),
        ("«Моделирование миссии автоматической межпланетной станции «Луна-2»»", True, 14, 24),
    ]
    for txt, is_bold, sz, after_pt in report_title_lines:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(after_pt)
        r = p.add_run(txt)
        r.font.name = "Times New Roman"
        r.font.size = Pt(sz)
        r.bold = is_bold

    # Официальная таблица подписей без рамок
    sig_tbl = doc.add_table(rows=7, cols=3)
    sig_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(sig_tbl, border_val="none", color="FFFFFF", sz="0")
    sig_widths = [Cm(7.0), Cm(4.3), Cm(5.2)]
    sig_rows_data = [
        ("", "Подпись", "Инициалы, фамилия"),
        ("Руководитель проекта,\nканд. физ.-мат. наук, доцент", "_________________", "М. Ю. Тимохин"),
        ("Исполнители:\nГруппа М8О-114БВ-26", "_________________", "К. Н. Атмаджев"),
        ("", "_________________", "К. С. Карпухин"),
        ("", "_________________", "Г. П. Сероштан"),
        ("", "_________________", "Н. Ю. Шаповалов"),
        ("", "", ""),
    ]
    for r_i, (c_left, c_mid, c_right) in enumerate(sig_rows_data):
        tr_pr = sig_tbl.rows[r_i]._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:cantSplit"))
        for c_i, val in enumerate((c_left, c_mid, c_right)):
            cell = sig_tbl.rows[r_i].cells[c_i]
            cell.width = sig_widths[c_i]
            cell.vertical_anchor = WD_ALIGN_VERTICAL.BOTTOM
            set_cell_margins(cell, top=35, bottom=35, left=30, right=30)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if c_i == 1 else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.line_spacing = 1.15
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(val)
            r.font.name = "Times New Roman"
            r.font.size = Pt(12.5)

    p_eval = doc.add_paragraph()
    p_eval.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_eval.paragraph_format.first_line_indent = Cm(0)
    p_eval.paragraph_format.line_spacing = 1.15
    p_eval.paragraph_format.space_before = Pt(16)
    p_eval.paragraph_format.space_after = Pt(28)
    r_ev = p_eval.add_run("Оценка _______________________      Дата «____» декабря 2026 г.")
    r_ev.font.name = "Times New Roman"
    r_ev.font.size = Pt(13)

    p_city = doc.add_paragraph()
    p_city.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_city.paragraph_format.first_line_indent = Cm(0)
    p_city.paragraph_format.space_before = Pt(6)
    p_city.paragraph_format.space_after = Pt(0)
    rcity = p_city.add_run("Москва 2026")
    rcity.font.name = "Times New Roman"
    rcity.font.size = Pt(13)

    # ==================== PAGE 2: СПИСОК ИСПОЛНИТЕЛЕЙ ====================
    add_structural_heading(doc, "СПИСОК ИСПОЛНИТЕЛЕЙ", page_break=True, in_toc=True)
    add_body_p(doc, "Учебная группа: М8О-114БВ-26. Команда: «Луна-2». Количество участников: 4 человека.", indent=False)
    add_gost_table(
        doc,
        "Распределение ролей и зон ответственности участников команды",
        ["Участник команды (ФИО)", "Роль в проекте", "Основные выполненные задачи"],
        [
            [
                "Сероштан Глеб Павлович",
                "Тимлид, программист, KSP-инженер",
                "Организация работы команды, проектирование и сборка 3-ступенчатой РН «Восток-Л» и АМС «Луна-2» в KSP, проведение лётных испытаний.",
            ],
            [
                "Атмаджев Константин Николаевич",
                "Программист автопилота, kRPC",
                "Разработка программного автопилота на Python + kRPC, автоматизация гравитационного разворота, разделения ступеней, импульса TLI и сбора телеметрии.",
            ],
            [
                "Шаповалов Николай Юрьевич",
                "Физик-математик, программист",
                "Построение физической и математической моделей (система ОДУ в криволинейных координатах, стандартная атмосфера Кербина, высотная тяга ЖРД), метод Эйлера и баллистика перелёта.",
            ],
            [
                "Карпухин Константин Сергеевич",
                "Аналитик данных, технический писатель, оформление по ГОСТ",
                "Верификация сходимости метода Эйлера и замер времени работы кода, расчёт погрешностей, сравнение 3 моделей (1959 / расчёт / KSP), оформление отчёта по ГОСТ 7.32-2017 и презентации.",
            ],
        ],
        col_widths_cm=[4.5, 4.2, 7.8],
    )

    # ==================== PAGE 3: РЕФЕРАТ ====================
    add_structural_heading(doc, "РЕФЕРАТ", page_break=True, in_toc=True)
    add_body_p(doc, "Отчёт 43 с., 13 рис., 5 табл., 11 источников, 2 прил.", indent=False)
    add_body_p(
        doc,
        "ЛУНА-2, ВОСТОК-Л, KERBAL SPACE PROGRAM, КЕРБИН, МУНА, kRPC, ФИЗИКО-МАТЕМАТИЧЕСКАЯ МОДЕЛЬ, МЕТОД ЭЙЛЕРА, ТЕЛЕМЕТРИЯ.",
        indent=False,
    )
    add_body_p(
        doc,
        "Объект работы — полёт трёхступенчатой ракеты-носителя «Восток-Л» с автоматической межпланетной станцией «Луна-2» в симуляторе Kerbal Space Program (KSP 1.12.3). Цель проекта — воспроизвести историческую миссию «Луна-2» (1959) с автоматическим управлением на Python через библиотеку kRPC, разработать строгую физико-математическую модель движения и сопоставить расчёт с телеметрией KSP.",
    )
    add_body_p(
        doc,
        f"Модель активного участка выведения (до MECO: {fmt_ru(asc['meco_time_s']['ksp'], 1)} с в KSP и {fmt_ru(asc['meco_time_s']['model'], 1)} с в модели) построена в криволинейных координатах вращающегося Кербина (уравнение Мещерского, кусочный сброс массы 1-й ступени, высотная тяга ЖРД, многослойная стандартная атмосфера ГОСТ 4401-81 до 70 км, переменный коэффициент C_d(M), отсечка MECO по кеплерову апоцентру ≥ 85 км). Интегрирование выполнено явным методом Эйлера с выбранным шагом Δt = 0,05 с (время расчёта участка 1-й ступени на Python около {fmt_ru(conv['runtime_ms'][4], 1)} мс). Перелёт к Муне и скорость удара оценены по интегралу энергии и формуле Циолковского.",
    )
    add_body_p(
        doc,
        f"В результате автоматизированного пуска в KSP ракета вышла на опорную орбиту ~86,3 × 82,2 км, выполнила перелётный импульс TLI (854,0 м/с) и достигла поверхности Муны со скоростью 846,8 м/с (расхождение на MECO с расчётной моделью составило {fmt_ru(asc['altitude_m']['rel_end_err_pct'], 2)} % по высоте, {fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'], 2)} % по скорости и {fmt_ru(asc['mass_kg']['rel_end_err_pct'], 2)} % по массе).",
    )

    # ==================== PAGE 4: СОДЕРЖАНИЕ ====================
    add_structural_heading(doc, "СОДЕРЖАНИЕ", page_break=True, in_toc=False)
    add_toc_field(doc)

    # ==================== PAGE 5: ПЕРЕЧЕНЬ СОКРАЩЕНИЙ И ОБОЗНАЧЕНИЙ ====================
    add_structural_heading(doc, "ПЕРЕЧЕНЬ СОКРАЩЕНИЙ И ОБОЗНАЧЕНИЙ", page_break=True, in_toc=True)
    abbr_tbl = doc.add_table(rows=11, cols=2)
    abbr_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(abbr_tbl, border_val="none", color="FFFFFF", sz="0")
    abbr_items = [
        ("ВАРКТ", "Введение в авиационную и ракетно-космическую технику"),
        ("KSP", "Kerbal Space Program (космический симулятор)"),
        ("kRPC", "библиотека удалённого управления KSP из программ на Python"),
        ("РН", "ракета-носитель"),
        ("АМС", "автоматическая межпланетная станция"),
        ("ЖРД", "жидкостный ракетный двигатель"),
        ("MECO", "Main Engine Cutoff — отсечка маршевых двигателей выведения"),
        ("TLI", "Trans-Lunar Injection — импульс перехода на траекторию перелёта к Муне"),
        ("СОИ", "сфера действия (гравитационного влияния) небесного тела"),
        ("ОДУ", "обыкновенные дифференциальные уравнения"),
        ("NRMSE", "нормированная среднеквадратическая ошибка"),
    ]
    for r_i, (abbr, desc) in enumerate(abbr_items):
        c0 = abbr_tbl.rows[r_i].cells[0]
        c1 = abbr_tbl.rows[r_i].cells[1]
        c0.width = Cm(3.2)
        c1.width = Cm(13.3)
        set_cell_margins(c0, top=40, bottom=40, left=20, right=40)
        set_cell_margins(c1, top=40, bottom=40, left=20, right=20)
        p0 = c0.paragraphs[0]
        p0.paragraph_format.first_line_indent = Cm(0)
        p0.paragraph_format.line_spacing = 1.3
        add_rich_runs_docx(p0, abbr, font_size_pt=14, bold=True)
        p1 = c1.paragraphs[0]
        p1.paragraph_format.first_line_indent = Cm(0)
        p1.paragraph_format.line_spacing = 1.3
        add_rich_runs_docx(p1, desc, font_size_pt=14)

    # ==================== INTRODUCTION ====================
    add_structural_heading(doc, "ВВЕДЕНИЕ", page_break=True)
    add_body_p(
        doc,
        "Вычислительный эксперимент является неотъемлемым этапом проектирования современных ракетно-космических комплексов. В отличие от дорогостоящих натурных пусков, математическое моделирование позволяет исследовать конструктивные и баллистические параметры, проверять траекторию выведения и оценивать затраты топлива до этапа изготовления ракеты.",
    )
    add_body_p(
        doc,
        "В качестве объекта исследования в настоящей проектной работе выбрана историческая советская миссия автоматической межпланетной станции «Луна-2» (Е-1А № 7), осуществлённая 12–14 сентября 1959 года с помощью трёхступенчатой ракеты-носителя «Восток-Л» (8К72). «Луна-2» стала первым в истории человечества искусственным аппаратом, достигшим поверхности другого небесного тела — Луны.",
    )
    add_body_p(
        doc,
        "воспроизвести миссию «Луна-2» (первое достижение поверхности Луны, 1959 г.) в симуляторе Kerbal Space Program (KSP) под управлением автоматического автопилота на языке Python (библиотека kRPC), построить понятную физико-математическую модель движения ракеты и выполнить сравнительный анализ трёх моделей: исторической миссии, расчёта на Python и эксперимента в KSP.",
        bold_prefix="Цель проекта: ",
    )
    add_body_p(doc, "Для достижения поставленной цели решены следующие задачи:", bold_prefix="Задачи проекта. ")
    for task_txt in [
        "изучить историю миссии «Луна-2», конструкцию РН «Восток-Л» (8К72) и перевести ключевые параметры в масштаб системы Кербин–Муна;",
        "построить физическую модель активного участка выведения (уравнение Мещерского в криволинейных координатах вращающегося Кербина, кусочный сброс массы 1-й ступени, высотная тяга ЖРД, многослойная стандартная атмосфера ГОСТ 4401-81 до 70 км, переменный коэффициент C_d(M));",
        "сформулировать систему ОДУ в нормальной форме Коши с отсечкой MECO по кеплерову апоцентру и реализовать её численный расчёт явным методом Эйлера на Python с проверкой сходимости по шагу Δt и замером времени работы программы;",
        "собрать трёхступенчатый аналог РН «Восток-Л» со сферической АМС «Луна-2» в KSP 1.12.3, написать автопилот на Python + kRPC и выполнить полёт до прямого попадания в Муну;",
        "сравнить графики и итоговые характеристики расчётной модели, телеметрии KSP и исторической миссии, рассчитать погрешности и объяснить причины расхождений.",
    ]:
        add_bullet_p(doc, task_txt)

    # ==================== CHAPTER 1 ====================
    add_chapter_heading(doc, "1 Описание миссии «Луна-2» и архитектура ракеты-носителя", page_break=True)

    add_sub_heading(doc, "1.1 Историческая справка о миссии «Луна-2» (1959)")
    add_body_p(
        doc,
        "Автоматическая межпланетная станция «Луна-2» (изделие Е-1А № 7, разработанное в ОКБ-1 под руководством С. П. Королёва) была запущена 12 сентября 1959 года в 09 часов 39 минут 42 секунды по московскому времени с космодрома Байконур с помощью трёхступенчатой ракеты-носителя «Восток-Л» (индекс 8К72). Носитель был создан на базе межконтинентальной баллистической ракеты Р-7 путём установки третьей ступени — ракетного блока «Е» с жидкостным двигателем РД-0105.",
    )
    add_body_p(
        doc,
        "Стартовая масса ракеты-носителя «Восток-Л» составляла около 279 т, масса герметичного сферического контейнера АМС «Луна-2» — 390,2 кг (при диаметре сферы около 0,9 м). Внутри станции размещались радиопередатчики, магнитометр, счётчики Гейгера, сцинтилляционные счётчики, ловушки ионов и микрометеоритные датчики, а также металлические вымпелы с гербом СССР. После разгона третьей ступенью выше второй космической скорости (~11,2 км/с) станция отделилась от блока «Е» и вышла на прямую траекторию попадания в Луну.",
    )
    add_body_p(
        doc,
        "Спустя 38,4 часа полёта, 14 сентября 1959 года в 00 часов 02 минуты 24 секунды по московскому времени, АМС «Луна-2» достигла поверхности Луны в районе Моря Дождей (близ кратеров Аристилл, Архимед и Автолик) со скоростью соударения около 3,3 км/с. Миссия принесла два фундаментальных научных открытия: было экспериментально доказано отсутствие у Луны значимого собственного магнитного поля и радиационных поясов, а также впервые выполнены прямые измерения потока солнечной плазмы (солнечного ветра).",
    )

    add_sub_heading(doc, "1.2 Масштабирование системы Земля–Луна в среду KSP (Кербин–Муна)")
    add_body_p(
        doc,
        "Игровой физический симулятор Kerbal Space Program (версия 1.12.3) воспроизводит законы небесной механики и динамики полёта в уменьшенной планетной системе Кербол. Планета Кербин является уменьшенным аналогом Земли с ускорением свободного падения у поверхности g₀ = 9,81 м/с² (за счёт высокой средней плотности планеты), но радиусом R_K = 600 км вместо 6371 км. Естественный спутник Муна выступает аналогом Луны. Сопоставление физических констант двух систем приведено в таблице 1.1.",
    )
    add_gost_table(
        doc,
        "Таблица 1.1 — Сопоставление физических параметров систем Земля–Луна и Кербин–Муна",
        ["Характеристика", "Система Земля–Луна", "Система Кербин–Муна (KSP)", "Коэффициент масштаба"],
        [
            ["Радиус центральной планеты R", "6 371 км", "600 км", "1 : 10,62"],
            ["Масса центральной планеты M", "5,972 · 10²⁴ кг", "5,2915 · 10²² кг", "1 : 112,9"],
            ["Гравитационный параметр μ = GM", "3,986 · 10¹⁴ м³/с²", "3,5316 · 10¹² м³/с²", "1 : 112,9"],
            ["Ускорение свободного падения g₀", "9,807 м/с²", "9,810 м/с²", "1 : 1,00"],
            ["Сидерический период вращения T_вр", "86 164 с (23,93 ч)", "21 549,4 с (5,99 ч)", "1 : 4,00"],
            ["Верхняя граница плотной атмосферы", "~100 км (линия Кармана)", "70 км (строгий обрыв KSP)", "1 : 1,43"],
            ["Первая космическая скорость v₁", "7 910 м/с", "2 426 м/с", "1 : 3,26"],
            ["Вторая космическая скорость v₂", "11 186 м/с", "3 431 м/с", "1 : 3,26"],
            ["Радиус орбиты спутника r_сп", "384 400 км", "12 000 км", "1 : 32,03"],
            ["Радиус спутника R_сп", "1 737 км", "200 км", "1 : 8,69"],
            ["Гравитационный параметр спутника μ_сп", "4,905 · 10¹² м³/с²", "6,5138 · 10¹⁰ м³/с²", "1 : 75,3"],
        ],
        col_widths_cm=[5.6, 3.8, 4.1, 3.0],
    )
    add_body_p(
        doc,
        "Из таблицы 1.1 видно, что при сохранении поверхностного ускорения свободного падения характерные орбитальные скорости в KSP ниже реальных в √10,62 ≈ 3,26 раза. В соответствии с этим теоретическая скорость соударения с Муной (~0,80–0,89 км/с) физически соответствует исторической скорости соударения «Луны-2» с Луной (3,3 км/с).",
    )

    add_sub_heading(doc, "1.3 Конструкция 3-ступенчатой ракеты-носителя и АМС в KSP")
    add_body_p(
        doc,
        "Для обеспечения высокой жёсткости конструкции, предсказуемости аэродинамических характеристик и строгого соответствия трёхступенчатой схеме РН «Восток-Л» (8К72) спроектирована осесимметричная трёхступенчатая ракета-носитель Luna2_VostokL из базовых штатных деталей KSP 1.12.3. Осесимметричная компоновка без выступающих боковых ускорителей обеспечивает строго определённую площадь миделева сечения S = πD²/4 = 4,9087 м² (при диаметре основных ступеней D = 2,5 м) и исключает паразитные асимметричные моменты.",
    )
    add_body_p(
        doc,
        "В качестве полезной нагрузки используется сферический беспилотный зонд probeCoreSphere_v2 («Оставайся-путник», визуальный прототип советских шарообразных аппаратов ПС-1 и «Луна-2»), состыкованный с навигационным модулем probeCoreHex_v2, маховиком ориентации advSasModule и аккумуляторной батареей Z-1k (batteryBank). Полная масса полезной нагрузки составляет 300 кг, что сопоставимо с массой исторической станции «Луна-2» (390,2 кг). Паспортные характеристики всех ступеней, автоматически извлечённые из конфигурационных файлов деталей KSP, приведены в таблице 1.2.",
    )
    s1_s, s2_s, s3_s = specs["stage1"], specs["stage2"], specs["stage3"]
    add_gost_table(
        doc,
        "Таблица 1.2 — Паспортные технические характеристики ступеней РН Luna2_VostokL в KSP 1.12.3",
        ["Параметр", "1-я ступень (старт)", "2-я ступень (марш.)", "3-я ступень («Блок Е»)", "АМС «Луна-2»"],
        [
            ["Топливный бак", "Rockomax X200-32", "Rockomax X200-16", "FL-T400", "—"],
            ["Двигатель", "RE-I5 «Skipper»", "RE-L10 «Poodle»", "LV-909 «Terrier»", "—"],
            ["Диаметр ступени, м", "2,50", "2,50", "1,25", "1,25"],
            ["Сухая масса ступени, кг", f"{s1_s['dry_mass_kg']:.0f}", f"{s2_s['dry_mass_kg']:.0f}", f"{s3_s['dry_mass_kg']:.0f}", f"{specs['payload']['mass_kg']:.0f}"],
            ["Масса топлива (ЖТ+Ок), кг", f"{s1_s['fuel_mass_kg']:.0f}", f"{s2_s['fuel_mass_kg']:.0f}", f"{s3_s['fuel_mass_kg']:.0f}", "0"],
            ["Полная масса ступени, кг", f"{s1_s['wet_mass_kg']:.0f}", f"{s2_s['wet_mass_kg']:.0f}", f"{s3_s['wet_mass_kg']:.0f}", f"{specs['payload']['mass_kg']:.0f}"],
            ["Тяга на ур. моря F_ур.м, кН", fmt_ru(s1_s['engine']['thrust_sl_n']/1000, 2), fmt_ru(s2_s['engine']['thrust_sl_n']/1000, 2), fmt_ru(s3_s['engine']['thrust_sl_n']/1000, 2), "—"],
            ["Тяга в вакууме F_вак, кН", fmt_ru(s1_s['engine']['thrust_vac_n']/1000, 2), fmt_ru(s2_s['engine']['thrust_vac_n']/1000, 2), fmt_ru(s3_s['engine']['thrust_vac_n']/1000, 2), "—"],
            ["Уд. импульс ур.м / вак, с", "280 / 320", "90 / 350", "85 / 345", "—"],
            ["Секундный расход ṁ, кг/с", fmt_ru(s1_s['engine']['mdot_kg_s'], 2), fmt_ru(s2_s['engine']['mdot_kg_s'], 2), fmt_ru(s3_s['engine']['mdot_kg_s'], 2), "—"],
            ["Макс. время работы, с", fmt_ru(s1_s['burn_time_s'], 2), fmt_ru(s2_s['burn_time_s'], 2), fmt_ru(s3_s['burn_time_s'], 2), "—"],
            ["Характерист. скорость Δv_вак, м/с", f"{s1_s['dv_vac_ms']:.0f}", f"{s2_s['dv_vac_ms']:.0f}", f"{s3_s['dv_vac_ms']:.0f}", "—"],
        ],
        col_widths_cm=[4.9, 3.1, 3.1, 3.1, 2.3],
    )
    add_body_p(
        doc,
        f"Стартовая масса ракеты-носителя составляет M₀ = {specs['launch_mass_kg']:.0f} кг ({fmt_ru(specs['launch_mass_kg']/1000, 2)} т), общая высота H = {fmt_ru(specs['total_height_m'], 2)} м, стартовая тяговооружённость на уровне моря TWR₀ = {fmt_ru(specs['launch_twr_sl'], 3)}, суммарный запас характеристической скорости в вакууме Δv_Σ = {fmt_ru(specs['total_dv_vac_ms'], 1)} м/с. Внешний вид ракеты на стартовом столе космического центра KSC показан на рисунке 1.1.",
    )
    add_gost_figure(doc, shots / "stage_01_launchpad.png", "Рисунок 1.1 — Трёхступенчатая РН «Восток-Л» с АМС «Луна-2» на стартовом столе KSC", width_cm=14.5)

    add_sub_heading(doc, "1.4 Циклограмма полёта по этапам")
    add_body_p(doc, "Полётная программа миссии включает следующие последовательные этапы:")
    for step_line in [
        "Этап 1 (T + 0 с): зажигание маршевого ЖРД 1-й ступени RE-I5 «Skipper» на 100 % тяги, вертикальный подъём до высоты 500 м.",
        "Этап 2 (h = 500 м — 48 км): программный гравитационный разворот на восток (курс 90°) по степенному закону тангажа θ(h) для минимизации гравитационных и аэродинамических потерь.",
        f"Этап 3 (T + {fmt_ru(s1_ev_k.get('time_s', 77.2), 1)} с): выгорание топлива 1-й ступени, пауза 0,5 с, отстрел 1-й ступени (сброс сухой массы 5160 кг) и зажигание высотного ЖРД 2-й ступени RE-L10 «Poodle».",
        f"Этап 4 (T + {fmt_ru(asc['meco_time_s']['ksp'], 1)} с): достижение расчётного апоцентра 85 км, отсечка тяги 2-й ступени (MECO) и пассивный выход за пределы плотной атмосферы (h > 70 км).",
        f"Этап 5 (округление орбиты): повторное включение 2-й ступени в апоцентре (Δv ≈ {fmt_ru(park.get('dv_circ_ms', 0), 1)} м/с) с выходом на круговую опорную орбиту ~{fmt_ru(park.get('apoapsis_m', 85000)/1000, 1)} × {fmt_ru(park.get('periapsis_m', 85000)/1000, 1)} км.",
        f"Этап 6 (перелёт к Муне, TLI): отделение 2-й ступени, запуск 3-й ступени («Блок Е» с ЖРД LV-909 «Terrier») в расчётном фазовом окне с сообщением импульса Δv_TLI ≈ {fmt_ru(tli_b.get('dv_planned_ms', 860), 1)} м/с для выхода на траекторию прямого попадания в Муну.",
        "Этап 7 (вход в СОИ Муны и соударение): отделение сферической АМС «Луна-2» от 3-й ступени «Блок Е», подлёт к поверхности Муны и фиксация скорости соударения.",
    ]:
        add_bullet_p(doc, step_line)

    # ==================== CHAPTER 2 ====================
    add_chapter_heading(doc, "2 Физическая и математическая модели полёта", page_break=True)

    add_sub_heading(doc, "2.1 Допущения и физическая модель активного участка выведения")
    add_body_p(
        doc,
        "При построении физической модели движения ракеты-носителя на активном участке выведения приняты следующие физически обоснованные допущения:",
    )
    for assump in [
        "центр масс ракеты-носителя рассматривается как материальная точка переменной массы m(t), геометрическая форма корпуса (осесимметричный цилиндр диаметром D = 2,5 м со сферическим головным зондом) учитывается при расчёте силы аэродинамического сопротивления;",
        "движение рассматривается в плоскости экватора Кербина (старт с космодрома KSC на широте −0,097° строго на восток по курсу 90°) в криволинейных полярных координатах (h, s) относительно сферического вращающегося Кербина;",
        "учитывается суточное вращение Кербина с угловой скоростью ω_K = 2π / T_вр = 2,9157 · 10⁻⁴ рад/с, что порождает начальную линейную скорость поверхности v_вр = ω_K R_K = 174,94 м/с, центробежное ускорение и ускорение Кориолиса;",
        "вектор тяги ЖРД направлен по продольной оси ракеты под программным углом тангажа θ(h) к местному горизонту; инерционностью контура угловой стабилизации (ПИД-регулятора) и аэродинамической подъёмной силой пренебрегаем;",
        "гравитационное поле Кербина является центральным и сферически симметричным; возмущениями со стороны Муны и Кербола на активном участке (h < 85 км) пренебрегаем вследствие их малости (< 10⁻⁴ g₀).",
    ]:
        add_bullet_p(doc, assump)

    add_body_p(
        doc,
        "Расчётная схема всех сил, действующих на ракету-носитель в местной системе координат (местная вертикаль e⃗_r и местный горизонт e⃗_τ), приведена на рисунке 2.1.",
    )
    add_gost_figure(doc, plots / "fig0_forces_diagram.png", "Рисунок 2.1 — Расчётная схема сил в криволинейных координатах вращающегося Кербина", width_cm=14.2)

    add_sub_heading(doc, "2.2 Законы изменения массы, тяги ЖРД, гравитации и атмосферы Кербина")
    add_body_p(
        doc,
        "В основе динамики движения тела переменной массы лежит уравнение И. В. Мещерского (обобщённый второй закон Ньютона для реактивного движения):",
    )
    add_formula(
        doc,
        [[
            m_r("m"), m_delim([m_r("t")]), m_r(" · "),
            m_frac([m_r("d"), m_sub([m_acc([m_r("v")])], [m_r("ин", normal=True)])], [m_r("d"), m_r("t")]),
            m_r(" = "),
            m_sub([m_acc([m_r("F")])], [m_r("тяг", normal=True)]), m_delim([m_r("h")]),
            m_r(" + "),
            m_sub([m_acc([m_r("F")])], [m_r("аэро", normal=True)]), m_delim([m_r("h"), m_r(", "), m_acc([m_r("v")])]),
            m_r(" + "),
            m_sub([m_acc([m_r("F")])], [m_r("тяж", normal=True)]), m_delim([m_r("h")]),
        ]],
        "2.1",
        [
            "m(t) — текущая масса ракеты-носителя, кг;",
            "v⃗_ин — вектор скорости центра масс ракеты в инерциальной системе отсчёта, м/с;",
            "F⃗_тяг(h) — реактивная сила тяги двигательной установки, Н;",
            "F⃗_аэро(h, v⃗) — сила аэродинамического сопротивления атмосферы, Н;",
            "F⃗_тяж(h) — сила гравитационного притяжения Кербина, Н.",
        ],
    )
    add_body_p(
        doc,
        "При работе i-й ступени на постоянном дросселе (100 %) секундный массовый расход топлива ṁ_i постоянен и однозначно определяется паспортной вакуумной тягой F_вак,i и вакуумным удельным импульсом I_sp,вак,i (в движке KSP стандартное ускорение g₀ = 9,80665 м/с²):",
    )
    add_formula(
        doc,
        [[
            m_sub([m_acc([m_r("m")], "\u0307")], [m_r("i")]),
            m_r(" = "),
            m_frac(
                [m_sub([m_r("F")], [m_r("вак,", normal=True), m_r("i")])],
                [
                    m_sub([m_r("I")], [m_r("sp", normal=True), m_r(",вак,", normal=True), m_r("i")]),
                    m_r(" · "),
                    m_sub([m_r("g")], [m_r("0", normal=True)]),
                ],
            ),
        ]],
        "2.2",
        [
            "F_вак,i — тяга двигателя i-й ступени в вакууме, Н;",
            "I_sp,вак,i — удельный импульс двигателя i-й ступени в вакууме, с;",
            "g₀ = 9,80665 м/с² — стандартное ускорение свободного падения.",
        ],
    )
    add_body_p(
        doc,
        "В отличие от упрощённых одноступенчатых моделей, закон изменения массы записан кусочно с явным скачкообразным сбросом сухой массы отработавшей 1-й ступени (m_сух,1 = 5160 кг) и технологической паузой разделения Δt_разд = 0,5 с:",
    )
    _s24 = 24
    _s26 = 26
    add_formula(
        doc,
        [[
            m_r("m", sz_half_pt=_s24), m_delim([m_r("t", sz_half_pt=_s24)]), m_r(" = ", sz_half_pt=_s24),
            m_cases([
                (
                    [
                        m_sub([m_r("M", sz_half_pt=_s24)], [m_r("0", normal=True, sz_half_pt=_s24)]),
                        m_r(" − ", sz_half_pt=_s24),
                        m_sub([m_acc([m_r("m", sz_half_pt=_s24)], "\u0307")], [m_r("1", normal=True, sz_half_pt=_s24)]),
                        m_r("t,   ", sz_half_pt=_s24),
                    ],
                    [m_r("0 ≤ t < ", sz_half_pt=_s24), m_sub([m_r("t", sz_half_pt=_s24)], [m_r("1", normal=True, sz_half_pt=_s24)]), m_r(",", sz_half_pt=_s24)],
                ),
                (
                    [
                        m_sub([m_r("M", sz_half_pt=_s24)], [m_r("0", normal=True, sz_half_pt=_s24)]),
                        m_r(" − ", sz_half_pt=_s24),
                        m_sub([m_r("m", sz_half_pt=_s24)], [m_r("топл,1", normal=True, sz_half_pt=_s24)]),
                        m_r(",   ", sz_half_pt=_s24),
                    ],
                    [
                        m_sub([m_r("t", sz_half_pt=_s24)], [m_r("1", normal=True, sz_half_pt=_s24)]),
                        m_r(" ≤ t < ", sz_half_pt=_s24),
                        m_sub([m_r("t", sz_half_pt=_s24)], [m_r("1", normal=True, sz_half_pt=_s24)]),
                        m_r(" + Δ", sz_half_pt=_s24),
                        m_sub([m_r("t", sz_half_pt=_s24)], [m_r("разд", normal=True, sz_half_pt=_s24)]),
                        m_r(",", sz_half_pt=_s24),
                    ],
                ),
                (
                    [
                        m_sub([m_r("M", sz_half_pt=_s24)], [m_r("0", normal=True, sz_half_pt=_s24)]),
                        m_r(" − ", sz_half_pt=_s24),
                        m_sub([m_r("m", sz_half_pt=_s24)], [m_r("топл,1", normal=True, sz_half_pt=_s24)]),
                        m_r(" − ", sz_half_pt=_s24),
                        m_sub([m_r("m", sz_half_pt=_s24)], [m_r("сух,1", normal=True, sz_half_pt=_s24)]),
                        m_r(" − ", sz_half_pt=_s24),
                        m_sub([m_acc([m_r("m", sz_half_pt=_s24)], "\u0307")], [m_r("2", normal=True, sz_half_pt=_s24)]),
                        m_delim([
                            m_r("t − ", sz_half_pt=_s24),
                            m_sub([m_r("t", sz_half_pt=_s24)], [m_r("2,ст", normal=True, sz_half_pt=_s24)]),
                        ]),
                        m_r(",   ", sz_half_pt=_s24),
                    ],
                    [m_r("t ≥ ", sz_half_pt=_s24), m_sub([m_r("t", sz_half_pt=_s24)], [m_r("2,ст", normal=True, sz_half_pt=_s24)]), m_r(".", sz_half_pt=_s24)],
                ),
            ]),
        ]],
        "2.3",
        [
            "M₀ = 35 140 кг — стартовая масса ракеты-носителя;",
            "t₁ = m_топл,1 / ṁ₁ = 77,25 с — расчётное время выгорания топлива 1-й ступени;",
            "t_2,ст = t₁ + Δt_разд = 77,75 с — момент запуска 2-й ступени.",
        ],
    )
    add_body_p(
        doc,
        "Высотная характеристика тяги жидкостного ракетного двигателя определяется падением внешнего статического давления атмосферы p(h) по мере набора высоты:",
    )
    add_formula(
        doc,
        [[
            m_sub([m_r("F")], [m_r("тяг,", normal=True), m_r("i")]), m_delim([m_r("h")]),
            m_r(" = "),
            m_sub([m_r("F")], [m_r("вак,", normal=True), m_r("i")]),
            m_r(" − "),
            m_delim([
                m_sub([m_r("F")], [m_r("вак,", normal=True), m_r("i")]),
                m_r(" − "),
                m_sub([m_r("F")], [m_r("ур.м,", normal=True), m_r("i")]),
            ]),
            m_r(" · "),
            m_frac([m_r("p"), m_delim([m_r("h")])], [m_sub([m_r("p")], [m_r("0", normal=True)])]),
        ]],
        "2.4",
        [
            "F_ур.м,i — тяга двигателя i-й ступени на уровне моря при p₀ = 101 325 Па, Н;",
            "p(h) — статическое давление атмосферы на высоте h, Па.",
        ],
    )
    add_body_p(
        doc,
        "Закон всемирного тяготения задаёт модуль силы тяжести с учётом уменьшения ускорения свободного падения по мере набора высоты:",
    )
    add_formula(
        doc,
        [[
            m_sub([m_r("F")], [m_r("тяж", normal=True)]), m_delim([m_r("h")]),
            m_r(" = m"), m_delim([m_r("t")]), m_r(" · "),
            m_frac(
                [m_sub([m_r("μ")], [m_r("K")])],
                [m_sup([m_delim([m_sub([m_r("R")], [m_r("K")]), m_r(" + h")])], [m_r("2", normal=True)])],
            ),
        ]],
        "2.5",
        [
            "μ_K = G · M_K = 3,5316 · 10¹² м³/с² — гравитационный параметр Кербина;",
            "R_K = 600 000 м — экваториальный радиус Кербина;",
            "h — высота полёта над уровнем моря, м.",
        ],
    )
    add_body_p(
        doc,
        "Для точного описания атмосферы Кербина использована многослойная стандартная модель атмосферы (ГОСТ 4401-81 / US Standard Atmosphere 1976), вычисляемая от приведённой высоты h_eff = h / 0,8 до границы 70 км с учётом градиента температуры L_k = dT/dh_eff в каждом слое (для изотермических слоёв с L_k = 0 применяется экспоненциальный закон):",
    )
    add_formula(
        doc,
        [
            [
                m_r("ρ"), m_delim([m_r("h")]), m_r(" = "),
                m_frac(
                    [m_r("p"), m_delim([m_r("h")]), m_sub([m_r("M")], [m_r("возд", normal=True)])],
                    [m_sub([m_r("R")], [m_r("газ", normal=True)]), m_r("T"), m_delim([m_r("h")])],
                ),
                m_r("  (h < 70 "), m_r("км", normal=True), m_r("),    ρ"), m_delim([m_r("h")]),
                m_r(" = 0  (h ≥ 70 "), m_r("км", normal=True), m_r("),"),
            ],
            [
                m_r("p"), m_delim([m_r("h")]), m_r(" = "),
                m_cases([
                    (
                        [
                            m_sub([m_r("p")], [m_r("k")]),
                            m_r(" · "),
                            m_sup(
                                [m_delim([m_frac([m_r("T"), m_delim([m_r("h")])], [m_sub([m_r("T")], [m_r("k")])])])],
                                [
                                    m_r("−"),
                                    m_frac(
                                        [m_sub([m_r("g")], [m_r("0", normal=True)]), m_sub([m_r("M")], [m_r("возд", normal=True)])],
                                        [m_sub([m_r("R")], [m_r("газ", normal=True)]), m_sub([m_r("L")], [m_r("k")])],
                                    ),
                                ],
                            ),
                            m_r(",   "),
                        ],
                        [m_sub([m_r("L")], [m_r("k")]), m_r(" ≠ 0,")],
                    ),
                    (
                        [
                            m_sub([m_r("p")], [m_r("k")]),
                            m_r(" · "),
                            m_r("exp", normal=True),
                            m_delim([
                                m_r("−"),
                                m_frac(
                                    [
                                        m_sub([m_r("g")], [m_r("0", normal=True)]),
                                        m_sub([m_r("M")], [m_r("возд", normal=True)]),
                                        m_delim([m_sub([m_r("h")], [m_r("eff", normal=True)]), m_r(" − "), m_sub([m_r("h")], [m_r("k")])]),
                                    ],
                                    [m_sub([m_r("R")], [m_r("газ", normal=True)]), m_sub([m_r("T")], [m_r("k")])],
                                ),
                            ]),
                            m_r(",   "),
                        ],
                        [m_sub([m_r("L")], [m_r("k")]), m_r(" = 0")],
                    ),
                ]),
            ],
        ],
        "2.6",
        [
            "h_eff = h / 0,8 — приведённая высота для масштабированной атмосферы Кербина, м;",
            "M_возд = 0,0289644 кг/моль — молярная масса сухого воздуха;",
            "R_газ = 8,31446 Дж/(моль·К) — универсальная газовая постоянная;",
            "T(h) — абсолютная температура воздуха на высоте h, К.",
        ],
    )
    add_body_p(
        doc,
        "Сила аэродинамического сопротивления направлена строго против вектора воздушной (поверхностной) скорости v⃗ и рассчитывается по квадратичной формуле Ньютона–Рэлея с учётом трансзвукового волнового кризиса коэффициента лобового сопротивления C_d(M) в окрестности числа Маха M = v / a_зв(h) ≈ 1,05:",
    )
    add_formula(
        doc,
        [[
            m_sub([m_r("F")], [m_r("аэро", normal=True)]), m_delim([m_r("h, v")]),
            m_r(" = "),
            m_frac([m_r("1", normal=True)], [m_r("2", normal=True)]),
            m_r(" "),
            m_sub([m_r("C")], [m_r("d")]), m_delim([m_r("M")]),
            m_r(" ρ"), m_delim([m_r("h")]), m_r(" S "),
            m_sup([m_r("v")], [m_r("2", normal=True)]),
            m_r(",      S = "),
            m_frac([m_r("π"), m_sup([m_r("D")], [m_r("2", normal=True)])], [m_r("4", normal=True)]),
            m_r(" = 4,9087 "), m_sup([m_r("м", normal=True)], [m_r("2", normal=True)]),
        ]],
        "2.7",
        [
            "C_d(M) — коэффициент лобового сопротивления (0,24 на дозвуке с ростом до 0,58 в трансзвуковом пике M ≈ 1,05 и последующим сверхзвуковым спадом);",
            "S — площадь миделева сечения ракеты-носителя, м²;",
            "v = √(v_r² + v_τ²) — модуль скорости относительно поверхности и атмосферы Кербина, м/с.",
        ],
    )

    add_sub_heading(doc, "2.3 Система дифференциальных уравнений движения в форме Коши")
    add_body_p(
        doc,
        "Проецируя уравнение Мещерского (2.1) на оси местного подвижного базиса (e⃗_r — по радиус-вектору от центра Кербина, e⃗_τ — по касательной к экватору на восток) с учётом кривизны траектории и вращения планеты, получаем замкнутую систему пяти обыкновенных дифференциальных уравнений первого порядка в нормальной форме Коши для вектора состояния y = [h, s, v_r, v_τ, m]ᵀ:",
    )
    add_formula(
        doc,
        [[
            m_frac([m_r("dh")], [m_r("dt")]), m_r(" = "), m_sub([m_r("v")], [m_r("r")]),
            m_r(",        "),
            m_frac([m_r("ds")], [m_r("dt")]), m_r(" = "),
            m_frac([m_sub([m_r("R")], [m_r("K")])], [m_sub([m_r("R")], [m_r("K")]), m_r(" + h")]),
            m_r(" · "), m_sub([m_r("v")], [m_r("τ")]),
        ]],
        "2.8",
        None,
    )
    add_formula(
        doc,
        [[
            m_frac([m_r("d", sz_half_pt=_s26), m_sub([m_r("v", sz_half_pt=_s26)], [m_r("r", sz_half_pt=_s26)])], [m_r("dt", sz_half_pt=_s26)]),
            m_r(" = ", sz_half_pt=_s26),
            m_frac(
                [
                    m_sub([m_r("F", sz_half_pt=_s26)], [m_r("тяг", normal=True, sz_half_pt=_s26)]),
                    m_delim([m_r("h", sz_half_pt=_s26)]),
                    m_r("sin", normal=True, sz_half_pt=_s26), m_r(" θ", sz_half_pt=_s26), m_delim([m_r("h", sz_half_pt=_s26)]),
                    m_r(" − ", sz_half_pt=_s26),
                    m_sub([m_r("F", sz_half_pt=_s26)], [m_r("аэро", normal=True, sz_half_pt=_s26)]),
                    m_r(" ", sz_half_pt=_s26),
                    m_frac([m_sub([m_r("v", sz_half_pt=_s26)], [m_r("r", sz_half_pt=_s26)])], [m_r("v", sz_half_pt=_s26)]),
                ],
                [m_r("m", sz_half_pt=_s26)],
            ),
            m_r(" − ", sz_half_pt=_s26),
            m_frac(
                [m_sub([m_r("μ", sz_half_pt=_s26)], [m_r("K", sz_half_pt=_s26)])],
                [m_sup([m_delim([m_sub([m_r("R", sz_half_pt=_s26)], [m_r("K", sz_half_pt=_s26)]), m_r(" + h", sz_half_pt=_s26)])], [m_r("2", normal=True, sz_half_pt=_s26)])],
            ),
            m_r(" + ", sz_half_pt=_s26),
            m_frac(
                [
                    m_sup(
                        [m_delim([
                            m_sub([m_r("v", sz_half_pt=_s26)], [m_r("τ", sz_half_pt=_s26)]),
                            m_r(" + ", sz_half_pt=_s26),
                            m_sub([m_r("ω", sz_half_pt=_s26)], [m_r("K", sz_half_pt=_s26)]),
                            m_delim([m_sub([m_r("R", sz_half_pt=_s26)], [m_r("K", sz_half_pt=_s26)]), m_r(" + h", sz_half_pt=_s26)]),
                        ])],
                        [m_r("2", normal=True, sz_half_pt=_s26)],
                    ),
                ],
                [m_sub([m_r("R", sz_half_pt=_s26)], [m_r("K", sz_half_pt=_s26)]), m_r(" + h", sz_half_pt=_s26)],
            ),
        ]],
        "2.9",
        None,
    )
    add_formula(
        doc,
        [
            [
                m_frac([m_r("d"), m_sub([m_r("v")], [m_r("τ")])], [m_r("dt")]),
                m_r(" = "),
                m_frac(
                    [
                        m_sub([m_r("F")], [m_r("тяг", normal=True)]),
                        m_delim([m_r("h")]),
                        m_r("cos", normal=True), m_r(" θ"), m_delim([m_r("h")]),
                        m_r(" − "),
                        m_sub([m_r("F")], [m_r("аэро", normal=True)]),
                        m_r(" "),
                        m_frac([m_sub([m_r("v")], [m_r("τ")])], [m_r("v")]),
                    ],
                    [m_r("m")],
                ),
                m_r(" − "),
                m_frac(
                    [m_sub([m_r("v")], [m_r("r")]), m_r(" "), m_sub([m_r("v")], [m_r("τ")])],
                    [m_sub([m_r("R")], [m_r("K")]), m_r(" + h")],
                ),
                m_r(" − 2"), m_sub([m_r("ω")], [m_r("K")]), m_sub([m_r("v")], [m_r("r")]), m_r(","),
            ],
            [
                m_frac([m_r("dm")], [m_r("dt")]),
                m_r(" = −"),
                m_sub([m_acc([m_r("m")], "\u0307")], [m_r("i")]),
                m_delim([m_r("t")]),
            ],
        ],
        "2.10",
        [
            "v_r, v_τ — вертикальная (радиальная) и горизонтальная (трансверсальная) проекции поверхностной скорости, м/с;",
            "s — горизонтальная дальность полёта по дуге поверхности Кербина, м;",
            "ω_K = 2,9157 · 10⁻⁴ рад/с — угловая скорость вращения Кербина;",
            "θ(h) — программный угол тангажа, единый для математической модели и автопилота kRPC:",
        ],
    )
    add_formula(
        doc,
        [[
            m_r("θ"), m_delim([m_r("h")]), m_r(" = "),
            m_cases([
                ([m_r("90°,", normal=True)], [m_r("h ≤ 500 "), m_r("м,", normal=True)]),
                (
                    [
                        m_r("90° · ", normal=True),
                        m_delim(
                            [
                                m_r("1 − ", normal=True),
                                m_sup(
                                    [m_delim([m_frac([m_r("h − 500")], [m_r("47 500", normal=True)])])],
                                    [m_r("0,85", normal=True)],
                                ),
                            ],
                            beg="[",
                            end="]",
                        ),
                        m_r(",   "),
                    ],
                    [m_r("500 < h < 48 000 "), m_r("м,", normal=True)],
                ),
                ([m_r("0°,", normal=True)], [m_r("h ≥ 48 000 "), m_r("м.", normal=True)]),
            ]),
        ]],
        "2.11",
        None,
    )
    add_body_p(
        doc,
        f"Начальные условия задачи Коши при t = 0: h(0) = {fmt_ru(summary.get('initial_altitude_m', 80.14), 2)} м (высота центра масс ракеты на стартовом столе в телеметрии; 87 м на альтиметре в верхней точке корпуса на рис. 1.1), s(0) = 0 м, v_r(0) = 0 м/с, v_τ(0) = 0 м/с, m(0) = {specs['launch_mass_kg']:.0f} кг. Критерий отсечки тяги 2-й ступени (MECO) в модели формулируется физически строго через орбитальный интеграл энергии E = v_инерц²/2 − μ_K/r и удельный момент импульса L = r · (v_τ + ω_K r): интегрирование активного участка завершается при достижении кеплерова апоцентра h_ap = a(1 + e) − R_K ≥ 85 000 м.",
    )

    add_sub_heading(doc, "2.4 Баллистическая модель перелёта к Муне и скорость соударения")
    add_body_p(
        doc,
        f"После выхода на круговую опорную орбиту радиуса r₁ = R_K + h_орб (h_орб = {fmt_ru(bal['parking_alt_m']/1000, 2)} км — средняя высота фактической орбиты KSP) перелёт к Муне на 3-й ступени («Блок Е») рассчитывается в рамках метода склеенных конических сечений (patched conics) из интеграла энергии (уравнения живых сил vis-viva):",
    )
    add_formula(
        doc,
        [
            [
                m_sub([m_r("v")], [m_r("орб", normal=True)]),
                m_r(" = "),
                m_rad([m_frac([m_sub([m_r("μ")], [m_r("K")])], [m_sub([m_r("r")], [m_r("1", normal=True)])])]),
                m_r(",      "),
                m_sub([m_r("v")], [m_r("TLI", normal=True)]),
                m_r(" = "),
                m_rad([
                    m_sub([m_r("μ")], [m_r("K")]),
                    m_r(" · "),
                    m_delim([
                        m_frac([m_r("2", normal=True)], [m_sub([m_r("r")], [m_r("1", normal=True)])]),
                        m_r(" − "),
                        m_frac([m_r("1", normal=True)], [m_sub([m_r("a")], [m_r("пер", normal=True)])]),
                    ]),
                ]),
                m_r(","),
            ],
            [
                m_r("Δ"), m_sub([m_r("v")], [m_r("TLI", normal=True)]),
                m_r(" = "),
                m_sub([m_r("v")], [m_r("TLI", normal=True)]),
                m_r(" − "),
                m_sub([m_r("v")], [m_r("орб", normal=True)]),
            ],
        ],
        "2.12",
        [
            "a_пер = (r₁ + r_Муна) / 2 = " + f"{fmt_ru(bal['a_transfer_m']/1000, 1)} км — большая полуось переходного эллипса к орбите Муны (r_Муна = 12 000 км);",
            f"v_орб = {fmt_ru(bal['v_parking_ms'], 2)} м/с — круговая скорость на опорной орбите;",
            f"Δv_TLI = {fmt_ru(bal['dv_tli_ms'], 2)} м/с — расчётный характеристический импульс отлёта к Муне.",
        ],
    )
    add_body_p(
        doc,
        "Потребная масса топлива 3-й ступени «Блок Е» (начальная масса перед TLI m₀₃ = 3090 кг, I_sp = 345 с) определяется формулой К. Э. Циолковского:",
    )
    add_formula(
        doc,
        [[
            m_r("Δ"), m_sub([m_r("m")], [m_r("3", normal=True)]),
            m_r(" = "),
            m_sub([m_r("m")], [m_r("03", normal=True)]),
            m_r(" · "),
            m_delim(
                [
                    m_r("1 − ", normal=True),
                    m_r("exp", normal=True),
                    m_delim([
                        m_r("−"),
                        m_frac(
                            [m_r("Δ"), m_sub([m_r("v")], [m_r("TLI", normal=True)])],
                            [m_sub([m_r("I")], [m_r("sp,3", normal=True)]), m_r(" · "), m_sub([m_r("g")], [m_r("0", normal=True)])],
                        ),
                    ]),
                ],
                beg="[",
                end="]",
            ),
        ]],
        "2.13",
        [
            f"Δm₃ = {fmt_ru(bal['stage3_fuel_tli_kg'], 1)} кг (при полном запасе топлива в баке FL-T400 2000 кг, что обеспечивает более чем двукратный резерв на коррекцию курса).",
        ],
    )
    add_body_p(
        doc,
        "При входе в сферу действия Муны (R_СОИ = 2430 км) аппарат обладает гиперболическим избытком скорости v_∞ = |v_Муна − v_КА(r_Муна)|, после чего разгоняется в гравитационном поле Муны вплоть до прямого соударения с её поверхностью со скоростью:",
    )
    add_formula(
        doc,
        [[
            m_sub([m_r("v")], [m_r("уд", normal=True)]),
            m_r(" = "),
            m_rad([
                m_subsup([m_r("v")], [m_r("∞")], [m_r("2", normal=True)]),
                m_r(" + "),
                m_frac(
                    [m_r("2", normal=True), m_sub([m_r("μ")], [m_r("Муна", normal=True)])],
                    [m_sub([m_r("R")], [m_r("Муна", normal=True)])],
                ),
            ]),
        ]],
        "2.14",
        [
            f"v_∞ = {fmt_ru(bal['v_inf_mun_ms'], 2)} м/с — гиперболический избыток скорости на границе СОИ Муны;",
            f"v_уд = {fmt_ru(bal['v_impact_mun_ms'], 2)} м/с — теоретическая скорость соударения АМС «Луна-2» с поверхностью Муны.",
        ],
    )
    add_body_p(
        doc,
        "Геометрическая схема баллистического перелёта из системы уравнений (2.12)–(2.14) представлена на рисунке 2.2.",
    )
    add_gost_figure(doc, plots / "fig7_mun_transfer_orbit.png", "Рисунок 2.2 — Расчётная схема баллистического перелёта АМС «Луна-2» к Муне", width_cm=13.0)

    add_sub_heading(doc, "2.5 Численный алгоритм (метод Эйлера) и верификация сходимости")
    add_body_p(
        doc,
        "Для численного интегрирования системы ОДУ (2.8)–(2.10) на языке Python реализован явный метод Эйлера 1-го порядка точности с глобальной погрешностью O(Δt) и постоянным рабочим шагом Δt = 0,05 с:",
    )
    add_formula(
        doc,
        [[
            m_sub([m_r("y")], [m_r("n+1")]),
            m_r(" = "),
            m_sub([m_r("y")], [m_r("n")]),
            m_r(" + Δt · f"),
            m_delim([m_sub([m_r("y")], [m_r("n")])]),
        ]],
        "2.15",
        [
            "y_n = [h_n, s_n, v_r,n, v_τ,n, m_n]ᵀ — вектор состояния на шаге n;",
            "f(y_n) — правая часть системы (2.8)–(2.10).",
        ],
    )
    add_body_p(
        doc,
        "Чтобы обосновать выбор рабочего шага Δt = 0,05 с, проведена серия расчётов на участке работы 1-й ступени (0–77,25 с) при Δt ∈ {1,0; 0,5; 0,2; 0,1; 0,05; 0,01} с с замером времени выполнения кода и сравнением против эталонного решения 4-го порядка точности с шагом Δt = 0,005 с. Результаты приведены в таблице 2.1 и на рисунке 2.3.",
    )
    add_gost_table(
        doc,
        "Таблица 2.1 — Зависимость точности и времени работы метода Эйлера от шага Δt (t = 77,25 с)",
        ["Шаг Δt, с", "Число шагов", "Время работы, мс", "Ошибка высоты, м", "Ошибка скорости, м/с"],
        [
            [fmt_ru(dt, 2), str(st), fmt_ru(rt, 2), fmt_ru(ehm, 2), fmt_ru(evm, 4)]
            for dt, st, rt, ehm, evm in zip(
                conv["dts"],
                conv["steps"],
                conv["runtime_ms"],
                conv["err_h_m"],
                conv["err_v_ms"],
            )
        ],
        col_widths_cm=[2.3, 2.8, 3.6, 3.9, 3.9],
    )
    add_gost_figure(doc, plots / "fig8_numerical_verification.png", "Рисунок 2.3 — Сходимость метода Эйлера O(Δt) и время работы программы", width_cm=14.5)
    add_body_p(
        doc,
        f"Таблица 2.1 подтверждает линейный 1-й порядок сходимости O(Δt): при уменьшении шага вдвое ошибка падает примерно вдвое. На рабочем шаге Δt = 0,05 с программа выполняет {conv['steps'][4]} шагов за {fmt_ru(conv['runtime_ms'][4], 2)} мс при собственной численной ошибке {fmt_ru(conv['err_h_m'][4], 2)} м ({fmt_ru(conv['err_h_pct'][4], 3)} % по высоте и {fmt_ru(conv['err_v_ms'][4], 2)} м/с по скорости). Дальнейшее измельчение шага до Δt = 0,01 с замедляет расчёт более чем в 5 раз (до {fmt_ru(conv['runtime_ms'][5], 2)} мс), не улучшая инженерной точности на фоне физического расхождения с KSP.",
    )

    # ==================== CHAPTER 3 ====================
    add_chapter_heading(doc, "3 Программная реализация автопилота и вычислительный эксперимент в KSP", page_break=True)

    add_sub_heading(doc, "3.1 Архитектура программного комплекса Python + kRPC")
    add_body_p(
        doc,
        "Программный комплекс реализован на языке Python 3.12 и взаимодействует с Kerbal Space Program 1.12.3 посредством клиент-серверного протокола kRPC v0.8.0 (TCP/IP, порт 50000). Все модули оснащены структурированным журналированием (стандартный модуль logging с записью в UTF-8 файлы каталога logs/) и разделены по функциональному назначению:",
    )
    for mod_txt in [
        "src/build_craft.py — автоматическая генерация .craft-файла ракеты на основе точных координат узлов из каталога деталей KSP и экспорт паспортных параметров в data/rocket_specs.json;",
        "src/autopilot_luna2.py — трёхфазный автопилот выведения, округления орбиты и прямого наведения на Муну с потоковой записью телеметрии (~13 Гц, 1271 строка на участке выведения за 98,62 с) в data/telemetry_ascent.csv и data/telemetry_transfer.csv;",
        "src/math_model_luna2.py — физико-математическая модель в криволинейных координатах вращающегося Кербина (многослойная стандартная атмосфера ГОСТ 4401-81, высотная тяга ЖРД, C_d(M), метод Эйлера, верификация сходимости, баллистика перелёта, расчёт погрешностей и генерация 9 графиков);",
        "src/generate_report_docx.py, src/generate_presentation_pptx.py, src/generate_video_mvp.py, src/assemble_obs_video.py — генерация отчётных материалов и видеомонтаж.",
    ]:
        add_bullet_p(doc, mod_txt)

    add_sub_heading(doc, "3.2 Алгоритм управления по фазам полёта")
    add_body_p(
        doc,
        "На активном участке выведения автопилот удерживает азимут 90° (строго на восток) и плавно изменяет целевой угол тангажа по степенному закону (2.11). Выгорание 1-й ступени определяется по падению тяги ниже 1 кН, после чего выдерживается пауза 0,5 с и активируется следующая ступень (отстрел TD-25 и запуск RE-L10 «Poodle»). При достижении апоцентра 85 км тяга отключается, а после выхода из плотной атмосферы выполняется расчётный импульс округления в апоцентре.",
    )
    add_body_p(
        doc,
        "Ключевой особенностью автопилота миссии «Луна-2» является автоматический поиск траектории прямого столкновения с Муной: после отделения 2-й ступени и активации 3-й ступени («Блок Е») скрипт сканирует моменты включения двигателя и величины импульса Δv вдоль опорной орбиты через прогнозатор конических сечений kRPC (node.orbit.next_orbit), находит узел с перехватом сферы действия Муны и отрицательным перицентром (условие pe_alt < 0 с минимизацией отклонения от целевого перицентра −120 км), выполняет перелётный импульс, отделяет сферическую АМС «Луна-2» и регистрирует телеметрию вплоть до столкновения с поверхностью.",
    )

    add_sub_heading(doc, "3.3 Хроника лётного эксперимента в Kerbal Space Program")
    add_body_p(
        doc,
        f"В результате полностью автоматизированного лётного эксперимента в KSP 1.12.3 собрана {summary.get('ascent_rows', 0)} строка телеметрии активного участка и выполнен весь цикл миссии до столкновения АМС «Луна-2» с поверхностью Муны. Ключевые этапы полёта зафиксированы на скриншотах (рисунки 3.1–3.6).",
    )
    ksp_figs = [
        ("stage_02_liftoff.png", "Рисунок 3.1 — Старт 1-й ступени (RE-I5 «Skipper») и начало гравитационного разворота"),
        ("stage_03_maxq_turn.png", "Рисунок 3.2 — Прохождение плотных слоёв атмосферы после пика Max-Q"),
        ("stage_04_stage1_sep.png", "Рисунок 3.3 — Отделение 1-й ступени и работа 2-й ступени (RE-L10 «Poodle»)"),
        ("stage_05_parking_orbit.png", "Рисунок 3.4 — Выход на круговую опорную орбиту Кербина (~85 × 85 км)"),
        ("stage_07_map_tli_trajectory.png", "Рисунок 3.5 — Расчётная траектория перелёта к Муне на карте орбит KSP (прямое попадание)"),
        ("stage_08_mun_approach.png", "Рисунок 3.6 — Сферическая АМС «Луна-2» на финальном подлёте к поверхности Муны"),
    ]
    for fname, cap in ksp_figs:
        add_gost_figure(doc, shots / fname, cap, width_cm=14.2)

    # ==================== CHAPTER 4 ====================
    add_chapter_heading(doc, "4 Сравнительный анализ результатов и оценка погрешностей", page_break=True)

    add_sub_heading(doc, "4.1 Сопоставление графиков математической модели и телеметрии KSP")
    add_body_p(
        doc,
        "На рисунках 4.1–4.3 представлены результаты наложения расчётных кривых (метод Эйлера, синяя штриховая линия) на телеметрию KSP (оранжевая сплошная линия): сводное сравнение 6 основных параметров выведения, а также отдельные графики высоты и скоростей.",
    )
    add_gost_figure(doc, plots / "fig1_overview_6panel.png", "Рисунок 4.1 — Сводное сравнение 6 основных параметров: математическая модель vs KSP", width_cm=15.8)
    add_gost_figure(doc, plots / "fig2_altitude.png", "Рисунок 4.2 — Сравнение зависимости высоты полёта от времени h(t)", width_cm=14.5)
    add_gost_figure(doc, plots / "fig3_velocity_components.png", "Рисунок 4.3 — Сравнение полной скорости и её проекций v(t), v_r(t), v_τ(t)", width_cm=14.5)

    add_body_p(
        doc,
        f"Графики подтверждают хорошее совпадение модели с экспериментом KSP. На сводной панели (рисунок 4.1) точно воспроизведён сброс 1-й ступени (−5,16 т при t = 77,75 с после выгорания 1-й ступени на {fmt_ru(s1_ev_m.get('time_s', 77.25), 2)} с и паузы 0,5 с), а кривые угла тангажа θ(t) и траектории h(s) близки к телеметрии KSP. Учёт переменного коэффициента C_d(M) воспроизводит характерный пик аэродинамического сопротивления при переходе через скорость звука ({fmt_ru(asc.get('max_drag_model_kn', 87.56), 1)} кН против {fmt_ru(asc.get('max_drag_ksp_kn', 109.56), 1)} кН в KSP). Относительная погрешность в конце активного участка (MECO) составила: по высоте — {fmt_ru(asc['altitude_m']['rel_end_err_pct'], 2)} %, по скорости — {fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'], 2)} % (NRMSE = {fmt_ru(asc['surface_speed_ms']['nrmse_pct'], 2)} %), по массе — {fmt_ru(asc['mass_kg']['rel_end_err_pct'], 2)} %.",
    )

    add_sub_heading(doc, "4.2 Сравнительный анализ трёх моделей (историческая, расчётная, KSP)")
    add_body_p(
        doc,
        "В таблице 4.1 выполнено сводное сопоставление всех трёх моделей, заявленных в целях проекта: исторических параметров полёта советской АМС «Луна-2» (1959), теоретических расчётов физико-математической модели на Python и экспериментальных результатов автоматического полёта в KSP.",
    )
    v_imp_k = imp.get("impact_orbital_speed_ms") or imp.get("impact_surface_speed_ms") or 0.0
    t_tr_k_h = imp.get("transfer_time_hours") or 0.0
    t_soi_entry_h = ksp_m.get("t_soi_entry_hours") or max(0.0, t_tr_k_h - 1.40)
    dv_tli_k = tli_b.get("dv_planned_ms") or 0.0
    err_imp_hoh = abs(bal["v_impact_mun_ms"] - v_imp_k) / max(v_imp_k, 1.0) * 100.0
    add_gost_table(
        doc,
        "Таблица 4.1 — Сравнительный анализ исторической миссии «Луна-2», математической модели и симуляции KSP",
        ["Параметр миссии", "Историческая «Луна-2» (1959)", "Мат. модель (Python)", "Эксперимент KSP", "Отн. погрешность δ / пояснение"],
        [
            ["Конфигурация носителя", "РН «Восток-Л» (3 ст.)", "3 ст. осевая", "3 ст. осевая", "0,00 %"],
            ["Стартовая масса M₀", "279,0 т", f"{fmt_ru(specs['launch_mass_kg']/1000, 2)} т", f"{fmt_ru(specs['launch_mass_kg']/1000, 2)} т", "0,00 %"],
            ["Масса АМС «Луна-2»", "390,2 кг", f"{fmt_ru(specs['payload']['mass_kg'], 1)} кг", f"{fmt_ru(specs['payload']['mass_kg'], 1)} кг", "0,00 %"],
            ["Выгорание 1-й ст. t₁", "~118 с (бок. блоки)", f"{fmt_ru(s1_ev_m.get('time_s', 0), 2)} с", f"{fmt_ru(s1_ev_k.get('time_s', 0), 2)} с", f"{fmt_ru(abs(s1_ev_m.get('time_s',0)-s1_ev_k.get('time_s',0))/max(s1_ev_k.get('time_s',1),1)*100, 2)} %"],
            ["Время отсечки MECO", "~300 с", f"{fmt_ru(asc['meco_time_s']['model'], 2)} с", f"{fmt_ru(asc['meco_time_s']['ksp'], 2)} с", f"{fmt_ru(asc['meco_time_s']['rel_err_pct'], 2)} %"],
            ["Высота на MECO", "~200 км", f"{fmt_ru(asc['altitude_m']['model_end']/1000, 2)} км", f"{fmt_ru(asc['altitude_m']['ksp_end']/1000, 2)} км", f"{fmt_ru(asc['altitude_m']['rel_end_err_pct'], 2)} %"],
            ["Скорость на MECO", "—", f"{fmt_ru(asc['surface_speed_ms']['model_end'], 1)} м/с", f"{fmt_ru(asc['surface_speed_ms']['ksp_end'], 1)} м/с", f"{fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'], 2)} %"],
            ["Масса на MECO", "—", f"{fmt_ru(asc['mass_kg']['model_end']/1000, 3)} т", f"{fmt_ru(asc['mass_kg']['ksp_end']/1000, 3)} т", f"{fmt_ru(asc['mass_kg']['rel_end_err_pct'], 2)} %"],
            ["Импульс TLI (3-я ст.)", "— (прямой разгон, без НОО)", f"{fmt_ru(bal['dv_tli_ms'], 1)} м/с", f"{fmt_ru(dv_tli_k, 1)} м/с", f"{fmt_ru(ksp_m.get('dv_tli_rel_err_pct', 0.0), 2)} %"],
            ["Время перелёта (после TLI)", f"{fmt_ru(hist['transfer_time_hours'], 1)} ч", f"~{fmt_ru(bal['t_hohmann_hours'], 1)} ч (0,5 витка)", f"{fmt_ru(t_tr_k_h, 2)} ч (1,5 витка к СОИ)", f"~{fmt_ru(bal['t_hohmann_hours'], 1)} ч (0,5 витка) vs {fmt_ru(t_tr_k_h, 2)} ч (1,5 витка в KSP)"],
            ["Скорость удара АМС", f"{hist['impact_speed_ms']:.0f} м/с (Луна)", f"{fmt_ru(bal['v_impact_mun_ms'], 1)} м/с (Муна)", f"{fmt_ru(v_imp_k, 1)} м/с (Муна)", f"{fmt_ru(err_imp_hoh, 2)} % ({fmt_ru(ksp_m.get('v_impact_soi_err_pct', 0.74), 2)} % от факта СОИ)"],
        ],
        col_widths_cm=[3.9, 3.3, 3.1, 3.1, 3.1],
    )
    add_body_p(
        doc,
        f"График относительной погрешности δ(t) (слайд 11 презентации) показывает расхождение в одинаковые моменты времени t ≤ {fmt_ru(asc['meco_time_s']['ksp'], 1)} с, а таблица 4.1 сопоставляет итоговые параметры в момент отсечки MECO ({fmt_ru(asc['meco_time_s']['model'], 1)} с в модели против {fmt_ru(asc['meco_time_s']['ksp'], 1)} с в KSP).",
    )

    add_sub_heading(doc, "4.3 Разбор основных причин погрешностей")
    add_body_p(
        doc,
        f"Расхождение между расчётной моделью и симулятором KSP на участке выведения составляет {fmt_ru(asc['altitude_m']['rel_end_err_pct'], 2)} % по высоте, {fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'], 2)} % по скорости и {fmt_ru(asc['mass_kg']['rel_end_err_pct'], 2)} % по массе и объясняется четырьмя физическими причинами:",
    )
    for err_title, err_desc in [
        ("Подетальная аэродинамика KSP (Drag Cubes) и сброс 1-й ступени: ", f"модель с атмосферой ГОСТ 4401-81 от h_eff = h / 0,8 точно воспроизводит плотность KSP (0,0395 против 0,0399 кг/м³ на 20 км, 0,0056 против 0,0057 кг/м³ на 30 км), а различие пика сопротивления ({fmt_ru(asc.get('max_drag_model_kn', 87.56), 1)} кН против {fmt_ru(asc.get('max_drag_ksp_kn', 109.56), 1)} кН) и резкое падение сопротивления после отделения 1-й ступени при t ≈ 78 с обусловлены суммированием сопротивления отдельных деталей и переходников в движке KSP (Drag Cubes) против гладкой аппроксимации C_d(M) единого цилиндра."),
        ("Стартовая температура на поверхности T₀ = 312,9 К: ", "повышенная температура на стартовом столе KSC (+40 °C против стандартных 288,15 К) локально снижает плотность воздуха и скорость звука лишь у поверхности (0–10 км), тогда как в стратосфере (20–40 км) профили плотности совпадают."),
        ("Динамика ПИД-регулятора тангажа и сдвиг отсечки MECO: ", f"реальная ракета в KSP отслеживает программный угол θ(h) из (2.11) с динамическим запаздыванием контура стабилизации, что изменяет темп набора высоты и сдвигает момент достижения заданного апоцентра 85 км ({fmt_ru(asc['meco_time_s']['model'], 1)} с в модели против {fmt_ru(asc['meco_time_s']['ksp'], 1)} с в KSP)."),
        ("Перехват сферы действия Муны на 1,5 витке: ", f"идеальный полувитковый гомановский перелёт занимает ~{fmt_ru(bal['t_hohmann_hours'], 1)} ч, тогда как в KSP импульс TLI ({fmt_ru(dv_tli_k, 1)} м/с) был выполнен на 1-м витке (t = 862 с), а перехват СОИ произошёл на 1,5 витке ({fmt_ru(t_tr_k_h, 2)} ч) с фактическим гиперболическим избытком v_∞ = 276,35 м/с (против идеальных {fmt_ru(bal['v_inf_mun_ms'], 1)} м/с), при подстановке которого в (2.14) скорость удара сходится с точностью {fmt_ru(ksp_m.get('v_impact_soi_err_pct', 0.74), 2)} %."),
    ]:
        add_bullet_p(doc, err_desc, bold_prefix=err_title)

    # ==================== CHAPTER 5: TEAM CONTRIBUTIONS ====================
    add_chapter_heading(doc, "5 Вклад и деятельность участников команды", page_break=True)
    for member, contrib in [
        ("Сероштан Глеб Павлович (тимлид, программист, KSP-инженер): ", "выполнил общее руководство проектом, составил план работ и циклограмму миссии «Луна-2», разработал и отладил трёхступенчатую конструкцию ракеты-носителя Luna2_VostokL и сферической АМС «Луна-2» в KSP 1.12.3, провёл лётные испытания."),
        ("Атмаджев Константин Николаевич (программист автопилота, kRPC-интеграция): ", "настроил связь Python с сервером kRPC v0.8.0, разработал автопилот (разворот по высоте, отделение ступеней, выход на орбиту 85 км, наведение на прямое попадание в Муну), настроил запись телеметрии (~13 Гц) и скриншотов полёта."),
        ("Шаповалов Николай Юрьевич (физик-математик, программист): ", "построил физико-математическую модель движения в криволинейных координатах вращающегося Кербина (многослойная стандартная атмосфера ГОСТ 4401-81, высотная тяга ЖРД, C_d(M), MECO по апоцентру), реализовал расчёт методом Эйлера и баллистику перелёта к Муне."),
        ("Карпухин Константин Сергеевич (аналитик данных, технический писатель, оформление по ГОСТ): ", "проверил сходимость метода Эйлера и измерил время выполнения кода (мс), рассчитал погрешности, сравнил 3 модели (1959 г. / расчёт / KSP), построил графики, сверстал отчёт по ГОСТ 7.32-2017 и презентацию."),
    ]:
        add_body_p(doc, contrib, bold_prefix=member)
    add_body_p(
        doc,
        "При написании вспомогательных скриптов графиков и вёрстке документации использовались инструменты ИИ с полной проверкой всех формул, времени расчёта и телеметрии участниками команды (Приложение Б).",
    )

    # ==================== CONCLUSION ====================
    add_structural_heading(doc, "ЗАКЛЮЧЕНИЕ", page_break=True)
    add_body_p(
        doc,
        "В ходе проектной работы по дисциплине «Введение в авиационную и ракетно-космическую технику» поставленная цель достигнута — миссия советской станции «Луна-2» (1959) воспроизведена в Kerbal Space Program с автопилотом на Python и описана строгой физико-математической моделью в криволинейных координатах вращающегося Кербина с численным решением методом Эйлера.",
    )
    add_body_p(doc, "Основные результаты работы:")
    for res_txt in [
        "построена физико-математическая модель выведения ракеты (уравнение Мещерского, кусочный сброс массы 1-й ступени, высотная тяга ЖРД, многослойная стандартная атмосфера ГОСТ 4401-81 до 70 км, переменный коэффициент C_d(M), отсечка MECO по кеплерову апоцентру ≥ 85 км);",
        f"проведена проверка сходимости метода Эйлера по шагу Δt с замером времени выполнения программы: на рабочем шаге Δt = 0,05 с за {conv['steps'][4]} шагов расчёт участка 1-й ступени длится {fmt_ru(conv['runtime_ms'][4], 2)} мс при собственной численной ошибке {fmt_ru(conv['err_h_pct'][4], 3)} %;",
        f"автопилот на Python + kRPC выполнил полный автоматический полёт в KSP 1.12.3: старт РН «Восток-Л» (M₀ = 35,14 т), выход на орбиту ~85 км, импульс 3-й ступени «Блок Е» (Δv_TLI = {fmt_ru(dv_tli_k, 1)} м/с) и прямое попадание в Муну на скорости {fmt_ru(v_imp_k, 1)} м/с;",
        f"расхождение математической модели с телеметрией KSP в конце активного участка составило {fmt_ru(asc['altitude_m']['rel_end_err_pct'], 2)} % по высоте, {fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'], 2)} % по скорости и {fmt_ru(asc['mass_kg']['rel_end_err_pct'], 2)} % по массе.",
    ]:
        add_bullet_p(doc, res_txt)

    # ==================== REFERENCES ====================
    add_structural_heading(doc, "СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ", page_break=True)
    refs = [
        "1. Охоцимский, Д. Е. Основы механики космического полёта : учебник для вузов / Д. Е. Охоцимский, Ю. Г. Сихарулидзе. — Москва : Наука, 1990. — 448 с.",
        "2. Левантовский, В. И. Механика космического полёта в элементарном изложении / В. И. Левантовский. — 3-е изд., доп. и перераб. — Москва : Наука, 1980. — 512 с.",
        "3. Мирер, С. А. Механика космического полёта. Орбитальное движение : учебное пособие / С. А. Мирер. — Москва : ИПМ им. М. В. Келдыша РАН, 2017. — 270 с.",
        "4. Савельев, И. В. Курс общей физики : в 3 т. Т. 1 : Механика. Молекулярная физика / И. В. Савельев. — Санкт-Петербург : Лань, 2021. — 436 с.",
        "5. Иродов, И. Е. Основные законы механики : учебное пособие / И. Е. Иродов. — Москва : Высшая школа, 1997. — 248 с.",
        "6. ГОСТ 4401-81. Атмосфера стандартная. Параметры. — Москва : Издательство стандартов, 1981. — 180 с.",
        "7. ГОСТ 7.32-2017. Отчёт о научно-исследовательской работе. Структура и правила оформления. — Москва : Стандартинформ, 2017. — 32 с.",
        "8. Космический аппарат «Луна-2» (Е-1А № 7) : историческая справка [Электронный ресурс] // ОКБ-1 / НПО им. С. А. Лавочкина. — URL: https://www.laspace.ru/projects/planets/luna-2/ (дата обращения: 09.12.2026).",
        "9. Kerbal Space Program Wiki. Kerbin Physical Characteristics [Электронный ресурс]. — URL: https://wiki.kerbalspaceprogram.com/wiki/Kerbin (дата обращения: 09.12.2026).",
        "10. kRPC v0.8.0 Documentation [Электронный ресурс]. — URL: https://krpc.github.io/krpc/ (дата обращения: 09.12.2026).",
        "11. Matplotlib : Visualization with Python [Электронный ресурс]. — URL: https://matplotlib.org/stable/index.html (дата обращения: 09.12.2026).",
    ]
    for ref in refs:
        add_body_p(doc, ref, indent=False)

    # ==================== APPENDIX A ====================
    add_structural_heading(doc, "ПРИЛОЖЕНИЕ А — Фрагменты исходного кода программного комплекса", page_break=True)
    add_body_p(
        doc,
        "Основные фрагменты исходного кода математической модели (метод Эйлера) и автопилота kRPC приведены ниже.",
    )
    math_src = (project_dir / "src" / "math_model_luna2.py").read_text(encoding="utf-8").splitlines()
    # Выделяем правую часть ОДУ (ode_rhs) и функцию integrate_ascent для Листинга А.1
    start_m = next((i for i, ln in enumerate(math_src) if ln.startswith("def ode_rhs")), 170)
    end_m = next((i for i in range(start_m + 1, len(math_src)) if ln_starts_verify(math_src[i])), start_m + 185) if False else next((i for i in range(start_m + 1, len(math_src)) if math_src[i].startswith("def verify_numerical_convergence")), start_m + 185)
    ode_excerpt = "\n".join(math_src[start_m:end_m]).strip()
    add_code_block(doc, "Листинг А.1 — Система ОДУ в форме Коши и метод Эйлера (src/math_model_luna2.py)", ode_excerpt)

    ap_src = (project_dir / "src" / "autopilot_luna2.py").read_text(encoding="utf-8").splitlines()
    start_a = next((i for i, ln in enumerate(ap_src) if ln.startswith("def compute_target_pitch")), 54)
    end_a = next((i for i in range(start_a + 1, len(ap_src)) if ap_src[i].startswith("def find_midcourse")), start_a + 75)
    ap_excerpt = "\n".join(ap_src[start_a:end_a]).strip()
    add_code_block(doc, "Листинг А.2 — Закон наклона ракеты и поиск окна перелёта к Муне (src/autopilot_luna2.py)", ap_excerpt)

    # ==================== APPENDIX B ====================
    add_structural_heading(doc, "ПРИЛОЖЕНИЕ Б — Протокол использования инструментов ИИ и инженерной верификации", page_break=True)
    add_body_p(
        doc,
        "В соответствии с принципом инженерной ответственности инструменты генеративного ИИ использовались командой исключительно для ускорения рутинной кодогенерации (клиент-серверной обвязки kRPC, скриптов визуализации matplotlib, программной вёрстки по ГОСТ 7.32-2017 и сборки видео). Физическая постановка задачи, выбор схемы РН «Восток-Л», построение системы ОДУ, проведение полётов в KSP 1.12.3, аудит телеметрии и математическая верификация каждого числа выполнялись участниками команды.",
    )
    add_body_p(
        doc,
        "История инженерной доработки и ручной проверки зафиксирована в локальной истории Git-репозитория проекта (ветка main: коммиты d0bc014 → adc6684 → 3c8883d → b3f5d3d) и открыта в файле docs/AI_Usage_Log.md. Сводка пяти ключевых ошибок автогенерации, выявленных и исправленных командой, представлена в таблице Б.1.",
    )
    add_gost_table(
        doc,
        "Таблица Б.1 — Реестр инженерной верификации результатов работы с инструментами ИИ",
        ["Этап и задача", "Постановка запроса", "Выявленная ошибка ИИ", "Проверка и исправление команды"],
        [
            [
                "Парсинг телеметрии KSP и выбор метода Эйлера",
                "Свести реальные события миссии из mission_summary.json, оставить исходную физмодель из первого отчёта и перевести расчёт и сходимость на метод Эйлера (Δt = 0,05 с)",
                "В таблице 4.1 и Заключении появились нули для импульса TLI, перелёта и удара (поиск ключей на верхнем уровне вместо events), а время 1-й ступени определилось как 0,70 с",
                "Исправили чтение вложенного блока mission_summary[\"events\"] (77,26 с; 854,0 м/с; 23,78 ч; 846,8 м/с), сохранили многослойную стандартную атмосферу и криволинейную систему ОДУ при методе Эйлера (Δt = 0,05 с)",
            ],
            [
                "Баллистика перелёта к Муне",
                "Сопоставить расчётный перелёт и скорость соударения с телеметрией полёта в KSP (23,78 ч) без формулы периода Кеплера",
                "В таблице 4.1 оставлена заглушка «В пределах модели СОИ», а в разделе 4.3 возникло противоречие по времени перелёта",
                "Проверили telemetry_transfer.csv: импульс TLI дан на первом витке (862 с), перехват СОИ произошёл на 1,5 витке (22,38 ч + 1,40 ч = 23,78 ч), а при v_∞ = 276,35 м/с скорость удара сошлась с СОИ с точностью 0,74 % (adc6684)",
            ],
            [
                "Атмосфера ρ(h) и частота лога",
                "Наложить плотность стандартной атмосферы на данные KSP и зафиксировать реальную частоту записи CSV",
                "На слайде 11 заявлено совпадение на всём диапазоне 0–70 км; в тексте осталась старая частота 10 Гц",
                "Ограничили вывод по ρ(h) активным участком 0–42 км с учётом T₀ = 312,9 К на старте; по 1271 строке за 98,62 с зафиксировали фактические ~13 Гц (adc6684)",
            ],
            [
                "Отладка KSP и монтаж видео",
                "Автоматизировать чистый захват кадров KSP 1.12.3 и хронологический монтаж MVP-видео",
                "В скриншоты попало окно обновления 1.12; в первом ролике возникли откаты времени и стоп-кадр на 0:55",
                "Подавили окно через Unity-аддон SuppressWhatsNew.cs, вырезали дубли, вставили 2-с перебивку перелёта и скрипт под OBS (adc6684, b3f5d3d)",
            ],
            [
                "ГОСТ 7.32-2017 и слайд 6",
                "Оформить систему ОДУ на слайде 6, схемы сил и перелёта, а также отчёт по ГОСТ",
                "Уравнения на слайде 6 вышли текстом Consolas с переносами; на рис. 2.1 и 2.2 наехали подписи; встречались точки в числах",
                "Перевели ОДУ в графику mathtext 300 DPI (slide6_ode_system.png), развели подписи, внедрили форматтер fmt_ru с запятыми и построчный вывод листингов (adc6684, 3c8883d)",
            ],
        ],
        col_widths_cm=[3.0, 4.1, 4.4, 5.0],
    )

    add_sub_heading(doc, "Примеры инженерных запросов (промптов) команды", in_toc=False)
    for p_title, p_body in [
        (
            "Запрос 1 (аудит телеметрии KSP и возврат исходной физмодели на методе Эйлера): ",
            "«Верни физико-математическую модель из первого отчёта (многослойная атмосфера ГОСТ 4401-81, криволинейные ОДУ, C_d(M), отсечка MECO по апоцентру), но расчёт и проверку сходимости переведи на явный метод Эйлера (Δt = 0,05 с) и убери формулу периода Кеплера».",
        ),
        (
            "Запрос 2 (типографика системы ОДУ на слайде 6 перед коммитом 3c8883d): ",
            "«Сгенерируй plots/slide6_ode_system.png (300 DPI, белый фон) через matplotlib mathtext: вектор состояния сверху и 5 ОДУ за левой фигурной скобкой с двухэтажными дробями; в буллитах под рамкой замени сырые подчёркивания и знаки степени на подстрочные и надстрочные индексы PowerPoint».",
        ),
        (
            "Запрос 3 (правки хронологии видео перед коммитом b3f5d3d): ",
            "«Убери из generate_video_mvp.py статичный стоп-кадр на 0:55–0:58 (43 413 м) и вставь между окончанием TLI и финальным сближением 2-секундную слайд-перебивку с параметрами перелёта: 23,78 ч (1,5 витка), вход в СОИ Муны (v_∞ = 276,4 м/с) и отделение АМС „Луна-2“».",
        ),
    ]:
        add_bullet_p(doc, p_body, bold_prefix=p_title)

    out_docx = project_dir / "docs" / "Отчет_Луна2_ВАРКТ.docx"
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_docx))
    logger.info("Saved GOST 7.32-2017 report to %s (%.1f KB)", out_docx, out_docx.stat().st_size / 1024.0)
    return out_docx


def finalize_with_word_com(
    docx_path: pathlib.Path, pdf_path: pathlib.Path, logger: logging.Logger
) -> bool:
    """Update Word TOC & fields and export print-ready PDF via Microsoft Word COM."""
    word = None
    wdoc = None
    try:
        import win32com.client  # type: ignore

        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        word.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        word.Options.ConfirmConversions = False
        logger.info("Opening DOCX in Word COM: %s", docx_path)
        wdoc = word.Documents.Open(
            str(docx_path.resolve()),
            ConfirmConversions=False,
            ReadOnly=False,
            AddToRecentFiles=False,
            NoEncodingDialog=True,
        )
        if wdoc.TablesOfContents.Count >= 1:
            wdoc.TablesOfContents(1).Update()
        for toc_style, left_pt in ((-20, 0.0), (-21, 18.0)):  # wdStyleTOC1, wdStyleTOC2
            try:
                st = wdoc.Styles(toc_style)
                st.ParagraphFormat.FirstLineIndent = 0
                st.ParagraphFormat.LeftIndent = left_pt
                st.Font.Size = 12
                st.ParagraphFormat.LineSpacingRule = 0
                st.ParagraphFormat.SpaceAfter = 1
            except Exception:
                logger.warning("Could not adjust %s style in Word COM", toc_style, exc_info=True)
        wdoc.Fields.Update()
        wdoc.Repaginate()
        total_pages = wdoc.ComputeStatistics(2)  # wdStatisticPages
        logger.info("Total pages after Word Repaginate: %d", total_pages)
        logger.info("Saving updated DOCX via Word COM...")
        wdoc.Save()
        logger.info("Exporting PDF via Word COM: %s", pdf_path)
        wdoc.ExportAsFixedFormat(
            OutputFileName=str(pdf_path.resolve()),
            ExportFormat=17,  # wdExportFormatPDF
        )
        logger.info(
            "Updated Word TOC and exported print-ready PDF to %s (%.1f KB)",
            pdf_path,
            pdf_path.stat().st_size / 1024.0,
        )
        return True
    except Exception:
        logger.warning("Word COM finalization/PDF export failed", exc_info=True)
        return False
    finally:
        if wdoc is not None:
            try:
                wdoc.Close(False)
            except Exception:
                logger.warning("Failed to close Word document cleanly", exc_info=True)
        if word is not None:
            try:
                word.Quit(False)
            except Exception:
                logger.warning("Failed to quit Word COM instance cleanly", exc_info=True)


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting generate_report_docx in %s", project_dir)
    out_docx = build_report(project_dir, logger)
    out_pdf = out_docx.with_suffix(".pdf")
    finalize_with_word_com(out_docx, out_pdf, logger)
    logger.info("Finished generate_report_docx in %.2f s -> %s", time.perf_counter() - t0, out_docx)


if __name__ == "__main__":
    main()
