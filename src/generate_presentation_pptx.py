"""Generate the 14-slide 16:9 defense presentation for VARKT Luna-2 project."""

import datetime
import json
import logging
import pathlib
import re
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt


LOGGER_NAME = "generate_presentation_pptx"
_SUP_MAP = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def fmt_ru(val: float, digits: int = 2) -> str:
    return f"{val:.{digits}f}".replace(".", ",")


def fmt_sci_ru(val: float, digits: int = 3) -> str:
    s = f"{val:.{digits}e}"
    mant, exp = s.split("e")
    exp_str = str(int(exp)).translate(_SUP_MAP)
    return f"{mant.replace('.', ',')}·10{exp_str}"


def add_rich_runs(
    p,
    text: str,
    font_size: float,
    color: RGBColor,
    bold: bool = False,
) -> None:
    """Append text supporting _{sub} and ^{sup} typographic scripts instead of raw '_' / '^'."""
    token_re = re.compile(r"(_\{[^}]+\}|\^\{[^}]+\})")
    pos = 0
    for m in token_re.finditer(text):
        if m.start() > pos:
            r = p.add_run()
            r.text = text[pos : m.start()]
            r.font.name = "Arial"
            r.font.size = Pt(font_size)
            r.font.bold = bold
            r.font.color.rgb = color
        tok = m.group(0)
        is_sub = tok.startswith("_")
        inner = tok[2:-1]
        r_s = p.add_run()
        r_s.text = inner
        r_s.font.name = "Arial"
        r_s.font.size = Pt(max(8.0, font_size * 0.78))
        r_s.font.bold = bold
        r_s.font.color.rgb = color
        r_s._r.get_or_add_rPr().set("baseline", "-22000" if is_sub else "30000")
        pos = m.end()
    if pos < len(text):
        r = p.add_run()
        r.text = text[pos:]
        r.font.name = "Arial"
        r.font.size = Pt(font_size)
        r.font.bold = bold
        r.font.color.rgb = color

NAVY = RGBColor(15, 32, 65)
ACCENT = RGBColor(38, 118, 210)
LIGHT_BG = RGBColor(246, 248, 252)
WHITE = RGBColor(255, 255, 255)
TEXT_DARK = RGBColor(25, 32, 44)
TEXT_MUTED = RGBColor(90, 102, 120)
ROW_ALT = RGBColor(232, 240, 252)
BORDER_GRAY = RGBColor(195, 205, 220)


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


def add_header_footer(
    slide, title: str, slide_num: int, total: int = 14, footer_label: str | None = None
) -> None:
    # Subtle light background
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = LIGHT_BG

    # Top header bar
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.95))
    bar.fill.solid()
    bar.fill.fore_color.rgb = NAVY
    bar.line.fill.background()

    accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0.95), Inches(13.333), Inches(0.06))
    accent.fill.solid()
    accent.fill.fore_color.rgb = ACCENT
    accent.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.55), Inches(0.14), Inches(12.2), Inches(0.7))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.name = "Arial"
    p.font.size = Pt(24)
    p.font.bold = True
    p.font.color.rgb = WHITE

    # Footer
    ft = slide.shapes.add_textbox(Inches(0.55), Inches(7.05), Inches(9.5), Inches(0.32))
    fp = ft.text_frame.paragraphs[0]
    fp.text = "МАИ, Институт №8, каф. 806  |  ВАРКТ: Миссия «Луна-2»  |  Группа М8О-114БВ-26"
    fp.font.name = "Arial"
    fp.font.size = Pt(10.5)
    fp.font.color.rgb = TEXT_MUTED

    pn = slide.shapes.add_textbox(Inches(11.3), Inches(7.05), Inches(1.5), Inches(0.32))
    pp = pn.text_frame.paragraphs[0]
    pp.alignment = PP_ALIGN.RIGHT
    pp.text = footer_label if footer_label is not None else f"{slide_num} / {total}"
    pp.font.name = "Arial"
    pp.font.size = Pt(11)
    pp.font.bold = True
    pp.font.color.rgb = NAVY


def add_bullets(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    items: list[tuple[str, str]],
    font_size: float = 14.5,
) -> None:
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    for i, (bold_prefix, rest) in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(7)
        if bold_prefix:
            add_rich_runs(p, f"• {bold_prefix}", font_size=font_size, color=NAVY, bold=True)
            add_rich_runs(p, rest, font_size=font_size, color=TEXT_DARK, bold=False)
        else:
            add_rich_runs(p, f"• {rest}", font_size=font_size, color=TEXT_DARK, bold=False)


def add_styled_table(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    headers: list[str],
    rows: list[list[str]],
    col_widths: list[float] | None = None,
    font_size: float = 12.0,
) -> None:
    shape = slide.shapes.add_table(
        len(rows) + 1, len(headers), Inches(left), Inches(top), Inches(width), Inches(height)
    )
    tbl = shape.table
    if col_widths:
        for idx, cw in enumerate(col_widths):
            tbl.columns[idx].width = Inches(cw)

    for c, htext in enumerate(headers):
        cell = tbl.cell(0, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = NAVY
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        add_rich_runs(p, htext, font_size=font_size, color=WHITE, bold=True)

    for r_idx, rdata in enumerate(rows, start=1):
        bg_c = WHITE if r_idx % 2 == 1 else ROW_ALT
        for c_idx, val in enumerate(rdata):
            cell = tbl.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg_c
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.CENTER
            add_rich_runs(p, val, font_size=font_size, color=TEXT_DARK, bold=False)


def add_pic_fit(
    slide, img_path: pathlib.Path, left: float, top: float, max_w: float, max_h: float
) -> None:
    if not img_path.exists():
        return
    from PIL import Image

    with Image.open(img_path) as im:
        iw, ih = im.size
    ratio = min(max_w / iw, max_h / ih)
    w = iw * ratio
    h = ih * ratio
    x = left + (max_w - w) / 2.0
    y = top + (max_h - h) / 2.0
    slide.shapes.add_picture(str(img_path), Inches(x), Inches(y), width=Inches(w), height=Inches(h))


def render_slide5_formulas(out_path: pathlib.Path, logger: logging.Logger) -> pathlib.Path:
    """Render 300-DPI mathtext card for Slide 5 active-ascent physical laws."""
    with plt.rc_context({"font.family": "DejaVu Sans", "mathtext.fontset": "dejavusans"}):
        fig, ax = plt.subplots(figsize=(6.2, 4.1), dpi=300)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, 1.0)
        ax.axis("off")

        sections = [
            (
                0.93,
                "1. Уравнение Мещерского (переменная масса):",
                0.815,
                r"$m(t)\,\frac{d\vec{v}}{dt} = \vec{F}_{\mathrm{тяг}}(h) + \vec{F}_{\mathrm{аэро}}(h,\vec{v}) + \vec{F}_{\mathrm{тяж}}(h)$",
                12.8,
                0.71,
            ),
            (
                0.65,
                "2. Высотная тяга ЖРД и секундный расход:",
                0.525,
                r"$F_{\mathrm{тяг},i}(h) = F_{\mathrm{вак},i} - (F_{\mathrm{вак},i} - F_{\mathrm{ур.м},i})\,\frac{p(h)}{p_0}, \quad \dot{m}_i = \frac{F_{\mathrm{вак},i}}{I_{\mathrm{sp},\mathrm{вак},i}\,g_0}$",
                11.3,
                0.415,
            ),
            (
                0.355,
                "3. Стандартная атмосфера Кербина (0–70 км):",
                0.24,
                r"$\rho(h) = \frac{p(h)\,M_{\mathrm{возд}}}{R_{\mathrm{газ}}\,T(h)}, \qquad \frac{dp}{dh} = -\rho(h)\,g_0$",
                12.3,
                0.145,
            ),
            (
                0.095,
                "4. Аэродинамическое сопротивление (пик при $M \\approx 1{,}05$):",
                0.025,
                r"$F_{\mathrm{аэро}}(h, v) = \frac{1}{2}\,C_d(M)\,\rho(h)\,S\,v^2$",
                12.5,
                None,
            ),
        ]
        for y_lbl, lbl, y_eq, eq, fsz, y_div in sections:
            ax.text(0.03, y_lbl, lbl, ha="left", va="center", fontsize=10.5, fontweight="bold", color="#0f2041")
            ax.text(0.50, y_eq, eq, ha="center", va="center", fontsize=fsz, color="#19202c")
            if y_div is not None:
                ax.plot([0.03, 0.97], [y_div, y_div], color="#dce6f2", lw=1.1)

        plt.subplots_adjust(left=0.01, right=0.99, top=0.98, bottom=0.02)
        fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.06, facecolor="white")
        plt.close(fig)
    logger.info("Saved Slide 5 physics formulas card to %s", out_path)
    return out_path


def render_slide7_formulas(
    out_path: pathlib.Path, bal: dict, logger: logging.Logger
) -> pathlib.Path:
    """Render 300-DPI mathtext card for Slide 7 Mun transfer ballistics."""
    v_orb_s = fmt_ru(bal["v_parking_ms"], 1)
    v_tli_s = fmt_ru(bal["v_tli_periapsis_ms"], 1)
    dv_tli_s = fmt_ru(bal["dv_tli_ms"], 1)
    dm3_s = fmt_ru(bal["stage3_fuel_tli_kg"], 1)
    v_inf_s = fmt_ru(bal["v_inf_mun_ms"], 1)
    v_imp_s = fmt_ru(bal["v_impact_mun_ms"], 1)

    with plt.rc_context({"font.family": "DejaVu Sans", "mathtext.fontset": "dejavusans"}):
        fig, ax = plt.subplots(figsize=(6.2, 4.25), dpi=300)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, 1.0)
        ax.axis("off")

        ax.text(
            0.03,
            0.945,
            "1. Опорная орбита ($h = 85$ км) и импульс TLI (vis-viva):",
            ha="left",
            va="center",
            fontsize=10.4,
            fontweight="bold",
            color="#0f2041",
        )
        ax.text(
            0.50,
            0.84,
            rf"$v_{{\mathrm{{орб}}}} = \sqrt{{\frac{{\mu_K}}{{r_1}}}} = {v_orb_s}\ \mathrm{{м/с}}$",
            ha="center",
            va="center",
            fontsize=12.2,
            color="#19202c",
        )
        ax.text(
            0.50,
            0.70,
            rf"$v_{{\mathrm{{TLI}}}} = \sqrt{{\mu_K \left(\frac{{2}}{{r_1}} - \frac{{1}}{{a_{{\mathrm{{пер}}}}}}\right)}} = {v_tli_s}\ \mathrm{{м/с}}$",
            ha="center",
            va="center",
            fontsize=12.2,
            color="#19202c",
        )
        ax.text(
            0.50,
            0.575,
            rf"$\Delta v_{{\mathrm{{TLI}}}} = v_{{\mathrm{{TLI}}}} - v_{{\mathrm{{орб}}}} = {dv_tli_s}\ \mathrm{{м/с}}$",
            ha="center",
            va="center",
            fontsize=12.2,
            color="#19202c",
        )
        ax.plot([0.03, 0.97], [0.505, 0.505], color="#dce6f2", lw=1.1)

        ax.text(
            0.03,
            0.445,
            "2. Расход топлива 3-й ст. «Блок Е» (Циолковский):",
            ha="left",
            va="center",
            fontsize=10.4,
            fontweight="bold",
            color="#0f2041",
        )
        ax.text(
            0.50,
            0.335,
            rf"$\Delta m_3 = m_{{03}} \left[ 1 - \exp\left(-\frac{{\Delta v_{{\mathrm{{TLI}}}}}}{{I_{{\mathrm{{sp}},3}}\,g_0}}\right) \right] = {dm3_s}\ \mathrm{{кг}}$",
            ha="center",
            va="center",
            fontsize=12.0,
            color="#19202c",
        )
        ax.plot([0.03, 0.97], [0.245, 0.245], color="#dce6f2", lw=1.1)

        ax.text(
            0.03,
            0.185,
            "3. Вход в СОИ Муны и скорость соударения:",
            ha="left",
            va="center",
            fontsize=10.4,
            fontweight="bold",
            color="#0f2041",
        )
        ax.text(
            0.50,
            0.075,
            rf"$v_{{\mathrm{{уд}}}} = \sqrt{{v_\infty^2 + \frac{{2\mu_{{\mathrm{{Муна}}}}}}{{R_{{\mathrm{{Муна}}}}}}}} = {v_imp_s}\ \mathrm{{м/с}} \ \ (v_\infty = {v_inf_s}\ \mathrm{{м/с}})$",
            ha="center",
            va="center",
            fontsize=11.6,
            color="#19202c",
        )

        plt.subplots_adjust(left=0.01, right=0.99, top=0.98, bottom=0.02)
        fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.06, facecolor="white")
        plt.close(fig)
    logger.info("Saved Slide 7 ballistics formulas card to %s", out_path)
    return out_path


def build_presentation(project_dir: pathlib.Path, logger: logging.Logger) -> pathlib.Path:
    specs = json.loads((project_dir / "data" / "rocket_specs.json").read_text(encoding="utf-8"))
    metrics = json.loads((project_dir / "data" / "comparison_metrics.json").read_text(encoding="utf-8"))
    plots = project_dir / "plots"
    shots = project_dir / "screenshots"

    asc = metrics["ascent_comparison"]
    bal = metrics["ballistics_mun"]
    ksp_m = metrics["ksp_mun_results"]
    hist = metrics["historical_luna2_1959"]
    conv = metrics["numerical_verification"]
    imp = ksp_m.get("mun_impact", {})
    park = ksp_m.get("parking_orbit", {})
    tli_b = ksp_m.get("tli_burn", {}).get("burn", {})

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---------- SLIDE 1: TITLE ----------
    s1 = prs.slides.add_slide(blank)
    s1.background.fill.solid()
    s1.background.fill.fore_color.rgb = NAVY
    stripe = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.32), Inches(7.5))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = ACCENT
    stripe.line.fill.background()

    tb = s1.shapes.add_textbox(Inches(0.9), Inches(0.75), Inches(11.6), Inches(1.2))
    p = tb.text_frame.paragraphs[0]
    p.text = "МОСКОВСКИЙ АВИАЦИОННЫЙ ИНСТИТУТ (НИУ)\nИнститут №8 «Компьютерные науки и прикладная математика» • Кафедра 806"
    p.font.name = "Arial"
    p.font.size = Pt(15)
    p.font.color.rgb = RGBColor(180, 205, 238)

    tb2 = s1.shapes.add_textbox(Inches(0.9), Inches(2.05), Inches(11.6), Inches(2.2))
    tf2 = tb2.text_frame
    tf2.word_wrap = True
    p1 = tf2.paragraphs[0]
    p1.text = "Моделирование миссии АМС «Луна-2»"
    p1.font.name = "Arial"
    p1.font.size = Pt(42)
    p1.font.bold = True
    p1.font.color.rgb = WHITE

    p2 = tf2.add_paragraph()
    p2.space_before = Pt(14)
    p2.text = "Проектная работа по курсу «Введение в авиационную и ракетно-космическую технику»\nФизико-математическая модель (Python) и автоматизированная симуляция в KSP (kRPC)"
    p2.font.name = "Arial"
    p2.font.size = Pt(18)
    p2.font.color.rgb = RGBColor(210, 226, 248)

    tb3 = s1.shapes.add_textbox(Inches(0.9), Inches(4.75), Inches(11.6), Inches(1.9))
    tf3 = tb3.text_frame
    tf3.word_wrap = True
    for idx, line in enumerate(
        [
            "Команда «Луна-2»  |  Группа М8О-114БВ-26",
            "Выполнили: Сероштан Г. П., Атмаджев К. Н., Шаповалов Н. Ю., Карпухин К. С.",
            "Руководитель проекта: Тимохин Максим Юрьевич",
            "Москва, 2026",
        ]
    ):
        pp = tf3.paragraphs[0] if idx == 0 else tf3.add_paragraph()
        pp.text = line
        pp.space_after = Pt(6)
        pp.font.name = "Arial"
        pp.font.size = Pt(16 if idx < 3 else 14)
        pp.font.bold = idx == 0
        pp.font.color.rgb = WHITE if idx < 3 else RGBColor(165, 190, 222)

    # ---------- SLIDE 2: TEAM ----------
    s2 = prs.slides.add_slide(blank)
    add_header_footer(s2, "Состав команды «Луна-2» и распределение ролей", 2)
    add_styled_table(
        s2,
        left=0.6,
        top=1.45,
        width=12.1,
        height=4.7,
        headers=["Участник (М8О-114БВ-26)", "Роль в проекте", "Выполненный объём работ"],
        rows=[
            [
                "Сероштан Глеб Павлович",
                "Тимлид, программист, KSP-инженер",
                "Координация команды, проектирование и сборка 3-ступенчатой РН «Восток-Л» и АМС «Луна-2» в KSP, лётные испытания и контроль этапов.",
            ],
            [
                "Атмаджев Константин Николаевич",
                "Программист автопилота, kRPC",
                "Разработка автопилота на Python + kRPC, гравитационный разворот, разделение ступеней, наведение на прямое попадание в Муну, запись телеметрии.",
            ],
            [
                "Шаповалов Николай Юрьевич",
                "Физик-математик, программист",
                "Вывод ОДУ в криволинейных координатах вращающегося Кербина, модель атмосферы и тяги ЖРД, метод RK4, баллистика перелёта к Муне.",
            ],
            [
                "Карпухин Константин Сергеевич",
                "Аналитик данных, техписатель, оформление по ГОСТ",
                "Верификация численной сходимости, расчёт погрешностей, сравнение 3 моделей (1959 / модель / KSP), вёрстка отчёта по ГОСТ 7.32-2017 и презентации.",
            ],
        ],
        col_widths=[3.1, 2.9, 6.1],
        font_size=13.0,
    )

    # ---------- SLIDE 3: HISTORICAL MISSION & GOALS ----------
    s3 = prs.slides.add_slide(blank)
    add_header_footer(s3, "Миссия «Луна-2» (1959): цель, задачи и масштабирование в KSP", 3)
    add_bullets(
        s3,
        0.55,
        1.25,
        6.1,
        5.5,
        [
            ("Историческое значение: ", "12–14 сентября 1959 г. советская АМС «Луна-2» (Е-1 № 6) на 3-ступенчатой РН «Восток-Л» (8К72) впервые в истории достигла поверхности Луны (Море Дождей)."),
            ("Научные открытия: ", "впервые напрямую зарегистрирован солнечный ветер и доказано отсутствие значимого собственного магнитного поля у Луны."),
            ("Цель проекта: ", "воспроизвести миссию «Луна-2» в KSP через автопилот kRPC, разработать строгую физико-математическую модель на Python и сравнить 3 модели (историческая, расчётная, KSP)."),
            ("Ключевые задачи: ", "1) физико-математическая модель активного участка и перелёта; 2) сборка 3-ступенчатой РН в KSP; 3) автоматический полёт до удара о Муну; 4) анализ погрешностей."),
        ],
        font_size=14.0,
    )
    add_styled_table(
        s3,
        6.85,
        1.45,
        5.95,
        4.6,
        headers=["Параметр системы", "Земля – Луна", "Кербин – Муна"],
        rows=[
            ["Радиус планеты", "6 371 км", "600 км (~1:10,6)"],
            ["Гравит. параметр μ", "3,986·10¹⁴ м³/с²", "3,532·10¹² м³/с²"],
            ["Первая косм. скорость", "7 910 м/с", "2 296 м/с (~1:3,4)"],
            ["Вторая косм. скорость", "11 186 м/с", "3 431 м/с (~1:3,3)"],
            ["Орбита спутника", "384 400 км", "12 000 км"],
            ["Радиус спутника", "1 737 км", "200 км"],
            ["Скорость удара АМС", "3 300 м/с", f"{bal['v_impact_mun_ms']:.0f} м/с (расчёт)"],
        ],
        col_widths=[2.35, 1.75, 1.85],
        font_size=12.0,
    )

    # ---------- SLIDE 4: ROCKET ARCHITECTURE ----------
    s4 = prs.slides.add_slide(blank)
    add_header_footer(s4, "Конструкция 3-ступенчатой РН «Восток-Л» и АМС «Луна-2» в KSP", 4)
    s1_s, s2_s, s3_s = specs["stage1"], specs["stage2"], specs["stage3"]
    add_styled_table(
        s4,
        0.55,
        1.3,
        7.65,
        3.9,
        headers=["Ступень / узел", "Двигатель", "Масса (т)", "Тяга ур.м/вак (кН)", "I_{sp} (с)", "Δv (м/с)"],
        rows=[
            ["1-я ст. (Старт)", "RE-I5 Skipper", f"{fmt_ru(s1_s['wet_mass_kg']/1000, 2)} (сух. {fmt_ru(s1_s['dry_mass_kg']/1000, 2)})", "568,8 / 650,0", "280 / 320", f"{s1_s['dv_vac_ms']:.0f}"],
            ["2-я ст. (Марш.)", "RE-L10 Poodle", f"{fmt_ru(s2_s['wet_mass_kg']/1000, 2)} (сух. {fmt_ru(s2_s['dry_mass_kg']/1000, 2)})", "64,3 / 250,0", "90 / 350", f"{s2_s['dv_vac_ms']:.0f}"],
            ["3-я ст. («Блок Е»)", "LV-909 Terrier", f"{fmt_ru(s3_s['wet_mass_kg']/1000, 2)} (сух. {fmt_ru(s3_s['dry_mass_kg']/1000, 2)})", "14,8 / 60,0", "85 / 345", f"{s3_s['dv_vac_ms']:.0f}"],
            ["АМС «Луна-2»", "ПС-1 + Hex + RW", f"{fmt_ru(specs['payload']['mass_kg']/1000, 2)}", "—", "—", "—"],
            ["ИТОГО ракета", "3 ступени (осев.)", f"{fmt_ru(specs['launch_mass_kg']/1000, 2)} т", f"TWR_{{0}} = {fmt_ru(specs['launch_twr_sl'], 2)}", "H = 15,7 м", f"{specs['total_dv_vac_ms']:.0f}"],
        ],
        col_widths=[1.7, 1.5, 1.45, 1.35, 0.9, 0.75],
        font_size=11.0,
    )
    add_bullets(
        s4,
        0.55,
        5.35,
        7.65,
        1.65,
        [
            ("Осесимметричная компоновка (D = 2,5 м): ", f"точное миделево сечение S = πD^{{2}}/4 = {fmt_ru(specs['cross_section_m2'], 3)} м^{{2}} без паразитного бокового сопротивления."),
            ("Аутентичный зонд: ", "сферический корпус ПС-1 (Stayputnik) + гиродин + АКБ Z-1k — аналог сферического вымпела «Луны-2» массой 300 кг."),
        ],
        font_size=12.5,
    )
    add_pic_fit(s4, shots / "stage_01_launchpad.png", 8.35, 1.3, 4.45, 5.4)

    # ---------- SLIDE 5: PHYSICAL MODEL ----------
    s5 = prs.slides.add_slide(blank)
    add_header_footer(s5, "Физическая модель активного участка выведения", 5)
    s5_box = s5.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.48), Inches(1.18), Inches(5.98), Inches(4.06))
    s5_box.adjustments[0] = 0.03
    s5_box.fill.solid()
    s5_box.fill.fore_color.rgb = WHITE
    s5_box.line.color.rgb = ACCENT
    s5_box.line.width = Pt(1.5)
    s5_img = render_slide5_formulas(plots / "slide5_physics_formulas.png", logger)
    add_pic_fit(s5, s5_img, 0.62, 1.28, 5.70, 3.86)
    add_bullets(
        s5,
        0.50,
        5.32,
        5.96,
        1.60,
        [
            ("Вращение и ступенчатость: ", "учтено суточное вращение Кербина (ω_{K} = 2π / 21 549,4 с) и сброс сухой массы 1-й ступени (−5,16 т при t_{1} = 77,25 с, пауза 0,5 с)."),
            ("Атмосфера ГОСТ 4401-81: ", "многослойный профиль T(h) в масштабе 0,8 до 70 км вместо грубой изотермической экспоненты."),
        ],
        font_size=12.2,
    )
    add_pic_fit(s5, plots / "fig0_forces_diagram.png", 6.55, 1.20, 6.25, 5.55)

    # ---------- SLIDE 6: MATHEMATICAL MODEL ----------
    s6 = prs.slides.add_slide(blank)
    add_header_footer(s6, "Математическая модель: система ОДУ в нормальной форме Коши", 6)
    eq_box = s6.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.48), Inches(1.18), Inches(12.37), Inches(3.85))
    eq_box.fill.solid()
    eq_box.fill.fore_color.rgb = WHITE
    eq_box.line.color.rgb = ACCENT
    eq_box.line.width = Pt(1.5)

    ode_img = plots / "slide6_ode_system.png"
    if not ode_img.exists():
        raise FileNotFoundError(f"Missing Slide 6 ODE image: {ode_img}")
    add_pic_fit(s6, ode_img, 0.62, 1.26, 12.09, 3.69)

    add_bullets(
        s6,
        0.55,
        5.12,
        12.2,
        1.85,
        [
            ("Программный тангаж θ(h) (единый для модели и автопилота): ", "θ = 90° при h ≤ 500 м; θ = 90°·[1 − ((h − 500)/47 500)^{0,85}] до 48 км; θ = 0° выше 48 км."),
            ("Учёт сферичности и вращения Кербина: ", "центробежный член [v_{τ} + ω_{K}r]^{2}/r и ускорение Кориолиса −2ω_{K}v_{r} обеспечивают точный выход на орбиту (без упрощений «плоской Земли»)."),
            ("Критерий отсечки (MECO): ", "вычисление орбитального апоцентра r_{ap} = a(1 + e) из интеграла энергии E и момента импульса L — остановка при h_{ap} ≥ 85 км без подгонки по времени."),
        ],
        font_size=12.8,
    )

    # ---------- SLIDE 7: MUN TRANSFER BALLISTICS ----------
    s7 = prs.slides.add_slide(blank)
    add_header_footer(s7, "Баллистический расчёт перелёта к Муне и скорости соударения", 7)
    s7_box = s7.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.48), Inches(1.18), Inches(6.18), Inches(4.26))
    s7_box.adjustments[0] = 0.03
    s7_box.fill.solid()
    s7_box.fill.fore_color.rgb = WHITE
    s7_box.line.color.rgb = ACCENT
    s7_box.line.width = Pt(1.5)
    s7_img = render_slide7_formulas(plots / "slide7_ballistics_formulas.png", bal, logger)
    add_pic_fit(s7, s7_img, 0.62, 1.28, 5.90, 4.06)
    add_bullets(
        s7,
        0.50,
        5.50,
        6.16,
        1.45,
        [
            ("Запас топлива «Блок Е»: ", f"потребные {fmt_ru(bal['stage3_fuel_tli_kg'], 1)} кг из 2000 кг в баке FL-T400 дают почти трёхкратный резерв на коррекцию."),
            ("Фазовое окно и СОИ: ", f"упреждение Муны φ = {fmt_ru(bal['phase_lead_deg'], 1)}°, расчётный перелёт ≈ {fmt_ru(bal['t_to_impact_est_hours'], 2)} ч ({bal['t_to_impact_est_s']:.0f} с), R_{{СОИ}} = 2430 км."),
        ],
        font_size=12.2,
    )
    add_pic_fit(s7, plots / "fig7_mun_transfer_orbit.png", 6.8, 1.15, 6.0, 5.7)

    # ---------- SLIDE 8: NUMERICAL VERIFICATION ----------
    s8 = prs.slides.add_slide(blank)
    add_header_footer(s8, "Численный алгоритм (RK4) и верификация программного кода", 8)
    add_pic_fit(s8, plots / "fig8_numerical_verification.png", 0.5, 1.25, 7.1, 5.45)
    add_styled_table(
        s8,
        7.75,
        1.35,
        5.05,
        3.2,
        headers=["Шаг Δt, с", "Ошибка Эйлера (м)", "Ошибка RK4 (м)"],
        rows=[
            [fmt_ru(dt, 2), fmt_ru(eh, 3), fmt_sci_ru(rh, 3)]
            for dt, eh, rh in zip(conv["dts"], conv["euler_err_h_m"], conv["rk4_err_h_m"])
        ],
        col_widths=[1.25, 1.9, 1.9],
        font_size=11.5,
    )
    add_bullets(
        s8,
        7.75,
        4.65,
        5.05,
        2.25,
        [
            ("Верификация кода (п. 5 Тимохина): ", "сравнение на сгущающихся сетках с эталоном SciPy RK45 (rtol = 10⁻¹¹)."),
            ("Точность и полка: ", "RK4 при Δt = 0,05 с даёт 3,04·10⁻³ м (~3 мм) — почти в 10⁴ раз (≈8,6·10³) точнее Эйлера (26,1 м); плато на 0,01 с вызвано изломами C_{d}(M) и слоёв атмосферы."),
        ],
        font_size=12.0,
    )

    # ---------- SLIDE 9: AUTOPILOT & KSP COLLAGE ----------
    s9 = prs.slides.add_slide(blank)
    add_header_footer(s9, "Автопилот Python + kRPC и реальная хроника полёта в KSP", 9)
    grid_shots = [
        ("stage_02_liftoff.png", "1. Старт и набор высоты (1-я ст.)", 0.55, 1.15),
        ("stage_04_stage1_sep.png", "2. Отделение 1-й ступени, запуск 2-й ст.", 6.75, 1.15),
        ("stage_07_map_tli_trajectory.png", "3. Расчёт узла TLI с попаданием в Муну", 0.55, 4.12),
        ("stage_08_mun_approach.png", "4. Подлёт АМС «Луна-2» к поверхности Муны", 6.75, 4.12),
    ]
    for fname, cap, gx, gy in grid_shots:
        add_pic_fit(s9, shots / fname, gx, gy, 5.95, 2.55)
        ct = s9.shapes.add_textbox(Inches(gx), Inches(gy + 2.56), Inches(5.95), Inches(0.32))
        cp = ct.text_frame.paragraphs[0]
        cp.alignment = PP_ALIGN.CENTER
        cp.text = cap
        cp.font.name = "Arial"
        cp.font.size = Pt(11.5)
        cp.font.bold = True
        cp.font.color.rgb = NAVY

    # ---------- SLIDE 10: COMPARISON PART 1 ----------
    s10 = prs.slides.add_slide(blank)
    add_header_footer(s10, "Сравнение модели и KSP: высота, масса и тяга ЖРД", 10)
    add_pic_fit(s10, plots / "fig2_altitude.png", 0.45, 1.2, 6.1, 4.35)
    add_pic_fit(s10, plots / "fig4_mass_thrust.png", 6.65, 1.2, 6.25, 4.35)
    add_bullets(
        s10,
        0.55,
        5.65,
        12.2,
        1.25,
        [
            ("Точная ступенька массы: ", f"в отличие от упрощённых линейных моделей, наша модель точно воспроизводит сброс 1-й ступени (−5,16 т) и смену расхода ṁ₁→ṁ₂ (погрешность по массе {fmt_ru(asc['mass_kg']['rel_end_err_pct'])}%)."),
            ("Совпадение по высоте и тяге: ", f"высотный рост тяги ЖРД RE-I5 (568,8→650 кН) и переход на RE-L10 (250 кН) совпадают с KSP; погрешность высоты на MECO — {fmt_ru(asc['altitude_m']['rel_end_err_pct'])}%."),
        ],
        font_size=12.8,
    )

    # ---------- SLIDE 11: COMPARISON PART 2 ----------
    s11 = prs.slides.add_slide(blank)
    add_header_footer(s11, "Сравнение модели и KSP: атмосфера, сопротивление и погрешность", 11)
    add_pic_fit(s11, plots / "fig5_drag_atmosphere.png", 0.45, 1.2, 6.2, 4.35)
    add_pic_fit(s11, plots / "fig6_trajectory_errors.png", 6.75, 1.2, 6.15, 4.35)
    add_bullets(
        s11,
        0.55,
        5.65,
        12.2,
        1.25,
        [
            ("Атмосфера Кербина: ", "модель ρ(h) воспроизводит экспоненциальный спад плотности KSP на активном участке (0–42 км) без расхождения на порядки (сдвиг вызван T_{0} = 312,9 К)."),
            ("Сходимость скорости и траектории: ", f"погрешность по конечной скорости v_{{пов}} на MECO составляет {fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'])}% (NRMSE = {fmt_ru(asc['surface_speed_ms']['nrmse_pct'])}%)."),
        ],
        font_size=12.6,
    )

    # ---------- SLIDE 12: 3-MODEL COMPARISON TABLE ----------
    s12 = prs.slides.add_slide(blank)
    add_header_footer(s12, "Сводный сравнительный анализ 3 моделей (1959 / Матмодель / KSP)", 12)
    v_imp_k = imp.get("impact_orbital_speed_ms") or imp.get("impact_surface_speed_ms") or 0.0
    t_tr_k_h = imp.get("transfer_time_hours") or 0.0
    dv_tli_k = tli_b.get("dv_planned_ms") or 0.0
    add_styled_table(
        s12,
        0.55,
        1.3,
        12.2,
        5.3,
        headers=["Параметр миссии", "Историческая «Луна-2» (1959)", "Мат. модель (Python)", "Симуляция KSP (kRPC)", "Погрешность / пояснение"],
        rows=[
            ["Стартовая масса M₀", "279,0 т (РН «Восток-Л»)", f"{specs['launch_mass_kg']/1000:.2f} т".replace(".", ","), f"{specs['launch_mass_kg']/1000:.2f} т".replace(".", ","), "0,00%"],
            ["Масса АМС «Луна-2»", "390,2 кг", f"{specs['payload']['mass_kg']:.1f} кг".replace(".", ","), f"{specs['payload']['mass_kg']:.1f} кг".replace(".", ","), "0,00%"],
            ["Время отсечки MECO", "~300 с (прямой разгон)", f"{asc['meco_time_s']['model']:.1f} с".replace(".", ","), f"{asc['meco_time_s']['ksp']:.1f} с".replace(".", ","), f"{asc['meco_time_s']['rel_err_pct']:.2f}%".replace(".", ",")],
            ["Высота на MECO", "~200 км", f"{asc['altitude_m']['model_end']/1000:.2f} км".replace(".", ","), f"{asc['altitude_m']['ksp_end']/1000:.2f} км".replace(".", ","), f"{asc['altitude_m']['rel_end_err_pct']:.2f}%".replace(".", ",")],
            ["Скорость пов. на MECO", "—", f"{asc['surface_speed_ms']['model_end']:.1f} м/с".replace(".", ","), f"{asc['surface_speed_ms']['ksp_end']:.1f} м/с".replace(".", ","), f"{asc['surface_speed_ms']['rel_end_err_pct']:.2f}%".replace(".", ",")],
            ["Масса на MECO", "—", f"{asc['mass_kg']['model_end']/1000:.2f} т".replace(".", ","), f"{asc['mass_kg']['ksp_end']/1000:.2f} т".replace(".", ","), f"{asc['mass_kg']['rel_end_err_pct']:.2f}%".replace(".", ",")],
            ["Импульс TLI (3-я ст.)", "~3 100 м/с (с НОО)", f"{bal['dv_tli_ms']:.1f} м/с".replace(".", ","), f"{dv_tli_k:.1f} м/с".replace(".", ","), f"{ksp_m.get('dv_tli_rel_err_pct', 0.0):.2f}%".replace(".", ",")],
            ["Время перелёта (после TLI)", f"{hist['transfer_time_hours']:.1f} ч".replace(".", ","), f"{bal['t_to_impact_est_hours']:.2f} ч (1-й полувиток)".replace(".", ","), f"{t_tr_k_h:.2f} ч (2-й виток к СОИ)".replace(".", ","), "1,5 витка орбиты до СОИ"],
            ["Скорость удара о поверхность", f"{hist['impact_speed_ms']:.0f} м/с (Луна)", f"{bal['v_impact_mun_ms']:.1f} м/с (Муна)".replace(".", ","), f"{v_imp_k:.1f} м/с (Муна)".replace(".", ","), f"{ksp_m.get('v_impact_rel_err_pct', 0.0):.2f}% (<0,7% от СОИ)".replace(".", ",")],
        ],
        col_widths=[2.7, 2.55, 2.35, 2.35, 2.25],
        font_size=11.0,
    )

    # ---------- SLIDE 13: ERROR ANALYSIS ----------
    s13 = prs.slides.add_slide(blank)
    add_header_footer(s13, "Инженерный разбор причин расхождения модели и KSP", 13)
    add_bullets(
        s13,
        0.65,
        1.3,
        12.0,
        5.5,
        [
            ("1. Аэродинамика Drag Cubes в KSP и трансзвуковой кризис (Max-Q): ", "KSP рассчитывает сопротивление поэлементно (14 деталей со своими Drag Cubes), включая волновой скачок C_{d} при M ≈ 0,8–1,2 и поперечную силу при ненулевом угле атаки α ≠ 0. Наша осевая модель использует единую кривую C_{d}(M) и α ≈ 0."),
            ("2. Инерционность контура управления (ПИД автопилота и УВТ): ", "в модели тангаж θ(h) задаётся мгновенно, а в KSP ракета — протяжённое твёрдое тело с моментом инерции, поворачиваемое отклонением сопла (гимбал 2°) и гиродином с запаздыванием 1–2°."),
            ("3. Импульс отделителя и конечная задержка запуска 2-й ступени: ", "при срабатывании пироболтов TD-25 (ejectionForce) 2-я ступень получает небольшой дополнительный импульс, а выход двигателя Poodle на 100% тяги занимает несколько физических тиков."),
            ("4. Локальные температурные вариации атмосферы Кербина: ", "плотность воздуха в KSP зависит от времени суток на космодроме KSC (T₀ = 312,9 К вместо стандартных 288,15 К), что меняет профиль ρ(h) в нижних и средних слоях атмосферы."),
            ("5. Отличие баллистики 1-го полувитка от перехвата на 2-м витке (СОИ): ", "в KSP импульс TLI (854,0 м/с) был выполнен без многодневного ожидания на опорной орбите, поэтому аппарат вошёл в СОИ Муны на 2-м витке (22,38 ч) с v_{∞} = 276,4 м/с и столкнулся через 23,78 ч."),
        ],
        font_size=13.8,
    )

    # ---------- SLIDE 14: CONCLUSIONS ----------
    s14 = prs.slides.add_slide(blank)
    add_header_footer(s14, "Выводы и итоги проектной работы", 14)
    add_bullets(
        s14,
        0.65,
        1.35,
        12.0,
        4.4,
        [
            ("Построена и верифицирована физико-математическая модель: ", "учтены переменная ступенчатая масса, высотная характеристика тяги ЖРД, стандартная атмосфера Кербина 0–70 км, кривизна и вращение планеты; подтверждён 4-й порядок сходимости метода RK4."),
            ("Реализован полностью автоматизированный полёт в KSP (Python + kRPC): ", "3-ступенчатая РН «Восток-Л» вывела сферическую АМС «Луна-2» на опорную орбиту ~85 км, выполнила импульс TLI на 3-й ступени «Блок Е» и осуществила прямое попадание в поверхность Муны."),
            ("Достигнута высокая сходимость расчёта и эксперимента: ", f"погрешность по высоте ({fmt_ru(asc['altitude_m']['rel_end_err_pct'])}%), скорости ({fmt_ru(asc['surface_speed_ms']['rel_end_err_pct'])}%), массе ({fmt_ru(asc['mass_kg']['rel_end_err_pct'])}%) и импульсу TLI ({fmt_ru(ksp_m.get('dv_tli_rel_err_pct', 0.0))}%) полностью объяснена физическими факторами."),
            ("Выполнено сопоставление 3 моделей: ", "показана физическая аналогия миссии «Луна-2» (1959) с учётом масштабных коэффициентов системы Земля–Луна ↔ Кербин–Муна."),
        ],
        font_size=14.2,
    )
    thanks = s14.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(3.2), Inches(5.85), Inches(6.9), Inches(0.85))
    thanks.fill.solid()
    thanks.fill.fore_color.rgb = NAVY
    thanks.line.fill.background()
    tp = thanks.text_frame.paragraphs[0]
    tp.alignment = PP_ALIGN.CENTER
    tp.text = "Спасибо за внимание! Готовы ответить на вопросы."
    tp.font.name = "Arial"
    tp.font.size = Pt(19)
    tp.font.bold = True
    tp.font.color.rgb = WHITE

    # ---------- SLIDE 15 (BACKUP): AI USAGE & ENGINEERING VERIFICATION ----------
    s15 = prs.slides.add_slide(blank)
    add_header_footer(
        s15,
        "Протокол использования ИИ и верификация результатов",
        15,
        footer_label="Резерв (15)",
    )
    add_bullets(
        s15,
        0.55,
        1.14,
        12.2,
        0.92,
        [
            ("Разделение ролей: ", "ИИ ускорял рутинную кодогенерацию (kRPC, matplotlib, python-docx/pptx, видеомонтаж); команда ставила физмодель, ОДУ, вела испытания в KSP и проверяла каждую цифру (полный лог — Приложение Б и docs/AI_Usage_Log.md)."),
        ],
        font_size=12.4,
    )
    add_styled_table(
        s15,
        0.55,
        2.08,
        12.2,
        4.75,
        headers=["Этап", "Выявленная ошибка автогенерации", "Проверка и исправление команды (Git)"],
        rows=[
            [
                "Верификация RK4",
                "В тексте отчёта и слайде 8 стояло «< 10⁻⁴ м, точнее в 10⁵ раз», хотя таблица 2.1 дала 3,037·10⁻³ м на Δt = 0,05 с.",
                "Уточнили до ~3,04 мм (в ≈8,6·10³ раз точнее Эйлера); полку на 0,01 с объяснили изломами C_{d}(M) и атмосферы (adc6684).",
            ],
            [
                "Перелёт к Муне",
                "Противоречивая заглушка «в пределах СОИ» и «сокращает время перелёта» при фактических 23,78 ч vs 6,45 ч.",
                "По telemetry_transfer.csv выявлен перехват СОИ на 1,5 витке (22,38 + 1,40 ч) и сходимость < 0,7 % при v_{∞} = 276,4 м/с (adc6684).",
            ],
            [
                "Атмосфера и лог",
                "Слайд 11 утверждал совпадение ρ(h) на 0–70 км; в отчёте оставалась устаревшая частота записи 10 Гц.",
                "Ограничили вывод участком 0–42 км с T₀ = 312,9 К; по 1271 строке за 98,58 с зафиксировали реальные ~13 Гц (adc6684).",
            ],
            [
                "KSP и видеомонтаж",
                "Окно KSP 1.12 на скринах; откаты времени и 2-с стоп-кадр «Ускорение: 1x» на 0:55 в первом ролике.",
                "Аддон SuppressWhatsNew.cs; вырезали дубли, вставили 2-с перебивку перелёта + скрипт под OBS 30–60 fps (adc6684, b3f5d3d).",
            ],
            [
                "ГОСТ и слайд 6",
                "ОДУ моноширинным текстом Consolas с разрывами, наезды подписей fig0/fig7, точки в числах, запятая на слайде 11.",
                "ОДУ в mathtext 300 DPI + реальные индексы PPTX; развели подписи, внедрили fmt_ru и построчный код Приложения А (3c8883d).",
            ],
        ],
        col_widths=[2.2, 4.6, 5.4],
        font_size=11.0,
    )

    out_path = project_dir / "docs" / "Презентация_Луна2_ВАРКТ.pptx"
    prs.save(str(out_path))
    logger.info("Saved 15-slide presentation (14 main + 1 backup) to %s", out_path)
    return out_path


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting generate_presentation_pptx in %s", project_dir)
    out_path = build_presentation(project_dir, logger)
    logger.info("Finished generate_presentation_pptx in %.2f s -> %s", time.perf_counter() - t0, out_path)


if __name__ == "__main__":
    main()
