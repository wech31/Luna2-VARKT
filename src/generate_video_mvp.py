"""Compile a 1280x720 MP4 MVP video report from real KSP flight frames and comparison plots."""

import datetime
import json
import logging
import pathlib
import time

import imageio.v2 as imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont


LOGGER_NAME = "generate_video_mvp"
VIDEO_W = 1280
VIDEO_H = 720
FPS = 12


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


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = (
        [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\timesbd.ttf"]
        if bold
        else [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\times.ttf"]
    )
    for path in candidates:
        if pathlib.Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def make_title_card(title: str, subtitle: str, bullets: list[str] | None = None) -> np.ndarray:
    img = Image.new("RGB", (VIDEO_W, VIDEO_H), (14, 26, 48))
    draw = ImageDraw.Draw(img)

    # Top accent bar
    draw.rectangle([0, 0, VIDEO_W, 10], fill=(46, 134, 222))
    draw.rectangle([0, VIDEO_H - 10, VIDEO_W, VIDEO_H], fill=(46, 134, 222))

    f_title = load_font(44, bold=True)
    f_sub = load_font(26, bold=False)
    f_bul = load_font(23, bold=False)
    f_foot = load_font(18, bold=False)

    draw.text((80, 120), title, fill=(255, 255, 255), font=f_title)
    draw.line([(80, 190), (VIDEO_W - 80, 190)], fill=(72, 160, 240), width=3)
    draw.text((80, 215), subtitle, fill=(195, 220, 248), font=f_sub)

    if bullets:
        y = 300
        for b in bullets:
            draw.text((100, y), f"•  {b}", fill=(235, 242, 250), font=f_bul)
            y += 48

    draw.text(
        (80, VIDEO_H - 55),
        "МАИ, Институт №8, кафедра 806  |  Группа М8О-114БВ-26  |  Проект ВАРКТ «Луна-2» (2026)",
        fill=(145, 175, 210),
        font=f_foot,
    )
    return np.asarray(img)


def make_interlude_card(heading: str, lines: list[str]) -> np.ndarray:
    """Create a centered 1280x720 dark-navy transition card with guaranteed safe margins."""
    img = Image.new("RGB", (VIDEO_W, VIDEO_H), (14, 26, 48))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, VIDEO_W, 10], fill=(46, 134, 222))
    draw.rectangle([0, VIDEO_H - 10, VIDEO_W, VIDEO_H], fill=(46, 134, 222))

    f_head = load_font(38, bold=True)
    f_line = load_font(28, bold=False)
    f_foot = load_font(18, bold=False)

    draw.text((VIDEO_W // 2, 210), heading, fill=(130, 195, 255), font=f_head, anchor="mm")
    draw.line([(180, 258), (VIDEO_W - 180, 258)], fill=(72, 160, 240), width=3)

    y = 325
    f_sub = load_font(20, bold=False)
    for ln in lines:
        if "_{" in ln:
            # Render segment with genuine lowered subscript cleanly
            parts = ln.split("_{", 1)
            sub_txt, tail = parts[1].split("}", 1)
            w1 = draw.textlength(parts[0], font=f_line)
            w2 = draw.textlength(sub_txt, font=f_sub)
            w3 = draw.textlength(tail, font=f_line)
            x0 = (VIDEO_W - (w1 + w2 + w3)) / 2.0
            draw.text((x0, y), parts[0], fill=(245, 248, 255), font=f_line, anchor="lm")
            draw.text((x0 + w1, y + 7), sub_txt, fill=(245, 248, 255), font=f_sub, anchor="lm")
            draw.text((x0 + w1 + w2, y), tail, fill=(245, 248, 255), font=f_line, anchor="lm")
        else:
            draw.text((VIDEO_W // 2, y), ln, fill=(245, 248, 255), font=f_line, anchor="mm")
        y += 52

    draw.text(
        (VIDEO_W // 2, VIDEO_H - 50),
        "МАИ, Институт №8, кафедра 806  |  Проект ВАРКТ «Луна-2»",
        fill=(145, 175, 210),
        font=f_foot,
        anchor="mm",
    )
    return np.asarray(img)


def fit_image_with_banner(
    img_path: pathlib.Path, banner_text: str, dark_bg: bool = True
) -> np.ndarray:
    bg = (12, 18, 30) if dark_bg else (255, 255, 255)
    canvas = Image.new("RGB", (VIDEO_W, VIDEO_H), bg)
    src = Image.open(img_path).convert("RGB")

    banner_h = 56
    avail_h = VIDEO_H - banner_h
    scale = min(VIDEO_W / src.width, avail_h / src.height)
    nw = max(1, int(src.width * scale))
    nh = max(1, int(src.height * scale))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    x0 = (VIDEO_W - nw) // 2
    y0 = banner_h + (avail_h - nh) // 2
    canvas.paste(resized, (x0, y0))

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, VIDEO_W, banner_h], fill=(16, 32, 60))
    draw.line([(0, banner_h), (VIDEO_W, banner_h)], fill=(46, 134, 222), width=2)
    f_bar = load_font(23, bold=True)
    draw.text((28, 14), banner_text, fill=(255, 255, 255), font=f_bar)
    return np.asarray(canvas)


def write_hold(writer, frame: np.ndarray, seconds: float) -> int:
    n = max(1, int(round(seconds * FPS)))
    for _ in range(n):
        writer.append_data(frame)
    return n


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting generate_video_mvp in %s", project_dir)

    metrics = json.loads((project_dir / "data" / "comparison_metrics.json").read_text(encoding="utf-8"))
    specs = json.loads((project_dir / "data" / "rocket_specs.json").read_text(encoding="utf-8"))
    asc = metrics["ascent_comparison"]
    bal = metrics["ballistics_mun"]
    imp = metrics["ksp_mun_results"].get("mun_impact", {})

    out_mp4 = project_dir / "video" / "Luna2_Video_Report_MVP.mp4"
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    total_frames = 0
    writer = imageio.get_writer(
        str(out_mp4),
        fps=FPS,
        codec="libx264",
        quality=8,
        pixelformat="yuv420p",
        macro_block_size=16,
    )

    try:
        # 1. Opening Title Card
        card1 = make_title_card(
            "Проект ВАРКТ: Миссия АМС «Луна-2» (1959)",
            "Моделирование полёта в Kerbal Space Program (kRPC) и верификация физ-мат модели",
            [
                "Команда «Луна-2», группа М8О-114БВ-26 (МАИ, Институт № 8)",
                "Участники: Сероштан Г. П., Атмаджев К. Н., Шаповалов Н. Ю., Карпухин К. С.",
                "Руководитель: Тимохин Максим Юрьевич",
                (
                    f"РН «Восток-Л»: M₀ = {specs['launch_mass_kg']/1000:.2f} т, "
                    f"TWR = {specs['launch_twr_sl']:.2f}, Δv = {specs['total_dv_vac_ms']:.0f} м/с"
                ).replace(".", ","),
            ],
        )
        total_frames += write_hold(writer, card1, 4.0)

        # 2. Strictly chronological KSP flight sequence (LaunchPad -> ascent -> orbit -> TLI -> Mun impact)
        p_pad = project_dir / "screenshots" / "stage_01_launchpad.png"
        if p_pad.exists():
            total_frames += write_hold(
                writer,
                fit_image_with_banner(
                    p_pad,
                    "Этап 1. РН «Восток-Л» с АМС «Луна-2» на стартовом столе KSC (T+00:00:00)",
                    dark_bg=True,
                ),
                2.5,
            )

        frames_dir = project_dir / "screenshots" / "video_frames"
        vframes = sorted(frames_dir.glob("frame_*.jpg")) if frames_dir.exists() else []
        logger.info("Found %d live KSP flight frames for strictly chronological montage", len(vframes))

        tag_labels = {
            "ascent": "Этап 2. Активный участок выведения, Max-Q и разделение ступеней",
            "circularize": "Этап 3. Округление опорной орбиты Кербина (~85 × 85 км)",
            "map_tli": "Этап 4. Расчёт узла отлёта к Муне (TLI) на карте орбит KSP",
            "tli_block_e": "Этап 5. Разгон 3-й ступени «Блок Е» (LV-909 Terrier) к Муне",
            "mun_approach": "Этап 7. Финальное сближение и прямое соударение с поверхностью Муны",
            "mun_descent": "Этап 7. Финальное сближение и прямое соударение с поверхностью Муны",
        }
        milestone_substitutes = {
            "map_tli": (project_dir / "screenshots" / "stage_07_map_tli_trajectory.png", 2.8),
        }

        t_tr_str = f"{imp.get('transfer_time_hours', 23.78):.2f}".replace(".", ",")
        v_inf_str = f"{imp.get('v_inf_measured_ms', 276.4):.1f}".replace(".", ",")
        card_transfer = make_interlude_card(
            "Этап 6. Перелёт к Муне и отделение АМС «Луна-2»",
            [
                f"Перелёт к Муне: {t_tr_str} ч (1,5 витка),",
                f"вход в СОИ Муны (v_{{∞}} = {v_inf_str} м/с)",
                "и отделение АМС «Луна-2»",
            ],
        )
        transfer_card_inserted = False

        for vf in vframes:
            parts = vf.stem.split("_", 2)
            tag = parts[2] if len(parts) > 2 else "ascent"
            if tag == "launchpad":
                continue  # Already shown cleanly from stage_01_launchpad.png without time jump
            if tag in ("mun_approach", "mun_descent") and not transfer_card_inserted:
                total_frames += write_hold(writer, card_transfer, 2.0)
                transfer_card_inserted = True
            banner = tag_labels.get(tag, "Автопилот kRPC — хроника полёта «Луна-2»")
            if tag in milestone_substitutes:
                sub_path, hold_s = milestone_substitutes[tag]
                img_src = sub_path if sub_path.exists() else vf
                frame_arr = fit_image_with_banner(img_src, banner, dark_bg=True)
                total_frames += write_hold(writer, frame_arr, hold_s)
            else:
                frame_arr = fit_image_with_banner(vf, banner, dark_bg=True)
                total_frames += write_hold(writer, frame_arr, 0.167)

        # 3. Physics Model & Verification Plots
        card2 = make_title_card(
            "Физико-математическая модель и сравнение с KSP",
            "Система ОДУ в криволинейных координатах вращающегося Кербина (метод RK4)",
            [
                "Уравнение Мещерского с кусочным сбросом сухой массы 1-й ступени (−5,16 т)",
                "Высотная тяга ЖРД F(h) и стандартная атмосфера Кербина 0–70 км (ГОСТ 4401-81)",
                (
                    f"Погрешность по высоте на MECO: {asc['altitude_m']['rel_end_err_pct']:.2f}% "
                    f"(NRMSE {asc['altitude_m']['nrmse_pct']:.2f}%)"
                ).replace(".", ","),
                (
                    f"Погрешность по скорости на MECO: {asc['surface_speed_ms']['rel_end_err_pct']:.2f}% "
                    f"(NRMSE {asc['surface_speed_ms']['nrmse_pct']:.2f}%)"
                ).replace(".", ","),
                f"Погрешность по массе на MECO: {asc['mass_kg']['rel_end_err_pct']:.2f}%".replace(".", ","),
            ],
        )
        total_frames += write_hold(writer, card2, 4.5)

        plot_slides = [
            ("fig0_forces_diagram.png", "Физическая модель: расчётная схема сил в криволинейных координатах", 3.5),
            ("fig1_overview_6panel.png", "Сводное сравнение 6 параметров: Математическая модель vs KSP", 5.5),
            ("fig4_mass_thrust.png", "Масса m(t) со сбросом 1-й ступени и высотная тяга ЖРД F(t)", 4.0),
            ("fig5_drag_atmosphere.png", "Плотность атмосферы ρ(h) на 0–42 км и аэродинамическое сопротивление", 4.0),
            ("fig6_trajectory_errors.png", "Траектория выведения h(s) и профиль относительной погрешности δ(t)", 4.5),
            ("fig7_mun_transfer_orbit.png", "Баллистика перелёта АМС «Луна-2» к Муне и скорость соударения", 4.0),
            ("fig8_numerical_verification.png", "Верификация кода: сходимость Эйлера O(Δt) vs RK4 O(Δt⁴) (~3 мм)", 4.0),
        ]
        for fname, label, dur in plot_slides:
            p = project_dir / "plots" / fname
            if p.exists():
                total_frames += write_hold(writer, fit_image_with_banner(p, label, dark_bg=False), dur)

        # 4. Closing Summary Card
        v_imp_ksp = imp.get("impact_orbital_speed_ms") or imp.get("impact_surface_speed_ms") or 0.0
        card3 = make_title_card(
            "Итоги миссии «Луна-2» — 3 модели сопоставлены",
            "Историческая миссия (1959)  ↔  Математическая модель (Python)  ↔  KSP (kRPC)",
            [
                "Историческая «Луна-2» (Земля→Луна): перелёт 33,5 ч, удар ~3300 м/с",
                f"Мат. модель (Кербин→Муна): Δv_TLI = {bal['dv_tli_ms']:.1f} м/с, удар {bal['v_impact_mun_ms']:.1f} м/с".replace(".", ","),
                f"Симуляция KSP: прямое попадание в Муну, орб. скорость удара {v_imp_ksp:.1f} м/с".replace(".", ","),
                "Сходимость модели и KSP на активном участке — 1–4% (без подгонки коэффициентов)",
                "Спасибо за внимание!  |  Команда «Луна-2», М8О-114БВ-26",
            ],
        )
        total_frames += write_hold(writer, card3, 4.5)
    finally:
        writer.close()

    dur_s = total_frames / FPS
    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    logger.info(
        "Compiled video report %s: %d frames (%.1f s), %.2f MB in %.2f s",
        out_mp4,
        total_frames,
        dur_s,
        size_mb,
        time.perf_counter() - t0,
    )


if __name__ == "__main__":
    main()
