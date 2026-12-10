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
                "Команда «Луна-2», группа М8О-114БВ-26 (МАИ, Институт №8)",
                "Участники: Сероштан Г. П., Атмаджев К. Н., Шаповалов Н. Ю., Карпухин К. С.",
                "Руководитель: Тимохин Максим Юрьевич",
                f"РН «Восток-Л»: M₀ = {specs['launch_mass_kg']/1000:.2f} т, TWR = {specs['launch_twr_sl']:.2f}, Δv = {specs['total_dv_vac_ms']:.0f} м/с",
            ],
        )
        total_frames += write_hold(writer, card1, 4.5)

        # 2. Key KSP Milestones + Real Flight Timelapse
        milestones_pre = [
            ("stage_01_launchpad.png", "Этап 1. РН «Восток-Л» с АМС «Луна-2» на стартовом столе KSC", 3.0),
            ("stage_02_liftoff.png", "Этап 2. Старт 1-й ступени (RE-I5 Skipper) и начало гравитационного разворота", 2.8),
        ]
        for fname, label, dur in milestones_pre:
            p = project_dir / "screenshots" / fname
            if p.exists():
                total_frames += write_hold(writer, fit_image_with_banner(p, label, dark_bg=True), dur)

        # Real KSP captured flight video frames
        frames_dir = project_dir / "screenshots" / "video_frames"
        vframes = sorted(frames_dir.glob("frame_*.jpg")) if frames_dir.exists() else []
        logger.info("Found %d live KSP flight frames for video montage", len(vframes))

        tag_labels = {
            "launchpad": "Автопилот kRPC — предстартовая подготовка",
            "ascent": "Автопилот kRPC — активный участок выведения и гравитационный разворот",
            "circularize": "Автопилот kRPC — округление опорной орбиты Кербина 85 км",
            "map_tli": "Автопилот kRPC — расчёт окна перелёта к Муне (TLI)",
            "tli_block_e": "Автопилот kRPC — разгон 3-й ступени «Блок Е» к Муне",
            "mun_approach": "Автопилот kRPC — подлёт АМС «Луна-2» к поверхности Муны",
            "mun_descent": "Автопилот kRPC — финальное сближение и соударение с Муной",
        }
        # Downsample if too many frames so flight segment is ~35-55 seconds
        step = max(1, len(vframes) // 260) if vframes else 1
        for vf in vframes[::step]:
            parts = vf.stem.split("_", 2)
            tag = parts[2] if len(parts) > 2 else "ascent"
            banner = tag_labels.get(tag, "Автопилот kRPC — симуляция полёта «Луна-2»")
            frame_arr = fit_image_with_banner(vf, banner, dark_bg=True)
            total_frames += write_hold(writer, frame_arr, 0.22)

        # Post-flight / orbital milestone screenshots
        milestones_post = [
            ("stage_04_stage1_sep.png", "Отделение 1-й ступени и включение 2-й ступени (RE-L10 Poodle)", 3.0),
            ("stage_05_parking_orbit.png", "Выход на опорную орбиту Кербина (~85 × 85 км)", 3.0),
            ("stage_07_map_tli_trajectory.png", "Траектория перелёта к Муне с прямым попаданием в поверхность", 3.5),
            ("stage_06_tli_burn_block_e.png", "Работа 3-й ступени «Блок Е» (LV-909 Terrier) — импульс TLI", 3.0),
            ("stage_08_mun_approach.png", "Сферическая АМС «Луна-2» на финальном подлёте к поверхности Муны", 4.0),
        ]
        for fname, label, dur in milestones_post:
            p = project_dir / "screenshots" / fname
            if p.exists():
                total_frames += write_hold(writer, fit_image_with_banner(p, label, dark_bg=True), dur)

        # 3. Physics Model & Verification Plots
        card2 = make_title_card(
            "Физико-математическая модель и сравнение с KSP",
            "Система ОДУ в криволинейных координатах вращающегося Кербина (метод RK4)",
            [
                "Уравнение Мещерского с кусочным сбросом сухой массы 1-й ступени",
                "Высотная характеристика тяги ЖРД F(h) и стандартная атмосфера Кербина 0–70 км",
                f"Погрешность по высоте на MECO: {asc['altitude_m']['rel_end_err_pct']:.2f}% (NRMSE {asc['altitude_m']['nrmse_pct']:.2f}%)",
                f"Погрешность по скорости на MECO: {asc['surface_speed_ms']['rel_end_err_pct']:.2f}% (NRMSE {asc['surface_speed_ms']['nrmse_pct']:.2f}%)",
                f"Погрешность по массе на MECO: {asc['mass_kg']['rel_end_err_pct']:.2f}%",
            ],
        )
        total_frames += write_hold(writer, card2, 4.5)

        plot_slides = [
            ("fig0_forces_diagram.png", "Физическая модель: расчётная схема сил в криволинейных координатах", 3.5),
            ("fig1_overview_6panel.png", "Сводное сравнение 6 параметров: Математическая модель vs KSP", 5.5),
            ("fig4_mass_thrust.png", "Масса m(t) со сбросом 1-й ступени и высотная тяга ЖРД F(t)", 4.0),
            ("fig5_drag_atmosphere.png", "Профиль плотности атмосферы ρ(h) и аэродинамическое сопротивление", 4.0),
            ("fig6_trajectory_errors.png", "Траектория выведения h(s) и профиль относительной погрешности δ(t)", 4.5),
            ("fig7_mun_transfer_orbit.png", "Баллистика перелёта АМС «Луна-2» к Муне и скорость соударения", 4.0),
            ("fig8_numerical_verification.png", "Верификация численного кода: сходимость Эйлера O(Δt) vs RK4 O(Δt⁴)", 4.0),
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
                "Историческая «Луна-2» (Земля→Луна): перелёт 33.5 ч, удар 3300 м/с",
                f"Мат. модель (Кербин→Муна): Δv_TLI = {bal['dv_tli_ms']:.1f} м/с, удар {bal['v_impact_mun_ms']:.1f} м/с",
                f"Симуляция KSP: прямое попадание в Муну, скорость удара {v_imp_ksp:.1f} м/с",
                "Сходимость модели и KSP на активном участке — в пределах нескольких процентов!",
                "Спасибо за внимание!  |  Команда «Луна-2», М8О-114БВ-26",
            ],
        )
        total_frames += write_hold(writer, card3, 5.0)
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
