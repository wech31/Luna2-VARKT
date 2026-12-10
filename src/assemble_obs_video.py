"""Assemble a smooth 30 fps final video report from an OBS Studio capture plus project plots."""

import argparse
import datetime
import json
import logging
import pathlib
import subprocess
import tempfile
import time

import imageio.v2 as imageio
import imageio_ffmpeg

from generate_video_mvp import fit_image_with_banner, make_title_card


LOGGER_NAME = "assemble_obs_video"
TARGET_W = 1280
TARGET_H = 720
TARGET_FPS = 30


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


def build_slides_clip(
    project_dir: pathlib.Path,
    out_intro: pathlib.Path,
    out_outro: pathlib.Path,
    logger: logging.Logger,
) -> None:
    """Render intro title card and closing model comparison slides at exact 1280x720@30fps."""
    specs = json.loads((project_dir / "data" / "rocket_specs.json").read_text(encoding="utf-8"))
    metrics = json.loads((project_dir / "data" / "comparison_metrics.json").read_text(encoding="utf-8"))
    asc = metrics["ascent_comparison"]
    bal = metrics["ballistics_mun"]
    imp = metrics["ksp_mun_results"].get("mun_impact", {})

    def write_sec(w, arr, sec: float) -> None:
        for _ in range(max(1, int(round(sec * TARGET_FPS)))):
            w.append_data(arr)

    w_in = imageio.get_writer(
        str(out_intro), fps=TARGET_FPS, codec="libx264", quality=8, pixelformat="yuv420p"
    )
    try:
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
        write_sec(w_in, card1, 4.0)
    finally:
        w_in.close()

    w_out = imageio.get_writer(
        str(out_outro), fps=TARGET_FPS, codec="libx264", quality=8, pixelformat="yuv420p"
    )
    try:
        card2 = make_title_card(
            "Физико-математическая модель и верификация с KSP",
            "Система ОДУ в криволинейных координатах вращающегося Кербина (метод RK4)",
            [
                (
                    f"MECO погрешность: высота {asc['altitude_m']['rel_end_err_pct']:.2f}%, "
                    f"скорость {asc['surface_speed_ms']['rel_end_err_pct']:.2f}%, "
                    f"масса {asc['mass_kg']['rel_end_err_pct']:.2f}%"
                ).replace(".", ","),
                "Численная точность RK4 при Δt = 0,05 с: 3,04·10⁻³ м (почти в 10⁴ раз точнее Эйлера)",
                "Сравнение трёх моделей: «Луна-2» (1959), математическая модель (RK4), KSP",
            ],
        )
        write_sec(w_out, card2, 4.0)
        for fname, title, sec in (
            ("fig0_forces_diagram.png", "Расчётная схема сил в криволинейных координатах", 3.5),
            ("fig1_overview_6panel.png", "Сводное сравнение 6 параметров: модель vs KSP", 5.0),
            ("fig5_drag_atmosphere.png", "Плотность атмосферы ρ(h) и аэродинамическое сопротивление", 4.0),
            ("fig6_trajectory_errors.png", "Траектория выведения и относительная погрешность δ(t)", 4.0),
            ("fig7_mun_transfer_orbit.png", "Баллистика перелёта АМС «Луна-2» к Муне", 4.0),
            ("fig8_numerical_verification.png", "Верификация кода: Эйлер O(Δt) vs RK4 O(Δt⁴)", 4.0),
        ):
            p = project_dir / "plots" / fname
            if p.exists():
                write_sec(w_out, fit_image_with_banner(p, title, dark_bg=False), sec)

        v_imp_ksp = imp.get("impact_orbital_speed_ms") or imp.get("impact_surface_speed_ms") or 0.0
        card3 = make_title_card(
            "Итоги миссии «Луна-2»",
            "Историческая миссия (1959)  ↔  Математическая модель  ↔  KSP (kRPC)",
            [
                f"Мат. модель: Δv_TLI = {bal['dv_tli_ms']:.1f} м/с, удар {bal['v_impact_mun_ms']:.1f} м/с".replace(".", ","),
                f"Симуляция KSP: прямое попадание в Муну ({v_imp_ksp:.1f} м/с)".replace(".", ","),
                "Спасибо за внимание!  |  Команда «Луна-2», М8О-114БВ-26",
            ],
        )
        write_sec(w_out, card3, 4.0)
    finally:
        w_out.close()
    logger.info("Rendered 30 fps intro/outro plot segments successfully")


def assemble_video(
    obs_input: pathlib.Path,
    output_mp4: pathlib.Path,
    speed: float,
    project_dir: pathlib.Path,
    logger: logging.Logger,
) -> None:
    if not obs_input.exists():
        raise FileNotFoundError(f"OBS recording not found: {obs_input}")
    if speed <= 0:
        raise ValueError(f"Speed multiplier must be positive, got {speed}")

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="luna2_obs_") as tmp_dir_str:
        tmp_dir = pathlib.Path(tmp_dir_str)
        intro_mp4 = tmp_dir / "intro.mp4"
        flight_mp4 = tmp_dir / "flight_norm.mp4"
        outro_mp4 = tmp_dir / "outro.mp4"

        build_slides_clip(project_dir, intro_mp4, outro_mp4, logger)

        # Normalize & speed up OBS capture cleanly at 1280x720@30fps (video-only for clean concat)
        vf = (
            f"setpts=PTS/{speed:.4f},"
            f"scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=decrease,"
            f"pad={TARGET_W}:{TARGET_H}:(ow-iw)/2:(oh-ih)/2:color=0c121e,"
            f"fps={TARGET_FPS},format=yuv420p"
        )
        cmd_norm = [
            ffmpeg_exe,
            "-y",
            "-i",
            str(obs_input),
            "-an",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            str(flight_mp4),
        ]
        logger.info("Speeding up OBS footage (%.1fx) via ffmpeg: %s", speed, " ".join(cmd_norm))
        subprocess.run(cmd_norm, check=True)

        concat_txt = tmp_dir / "concat.txt"
        concat_txt.write_text(
            f"file '{intro_mp4.as_posix()}'\n"
            f"file '{flight_mp4.as_posix()}'\n"
            f"file '{outro_mp4.as_posix()}'\n",
            encoding="utf-8",
        )
        cmd_concat = [
            ffmpeg_exe,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c",
            "copy",
            str(output_mp4),
        ]
        logger.info("Concatenating final OBS video report -> %s", output_mp4)
        subprocess.run(cmd_concat, check=True)


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)

    parser = argparse.ArgumentParser(
        description="Склейка плавного видеоотчёта ВАРКТ из записи OBS Studio (30-60 fps) и графиков"
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Путь к исходной видеозаписи из OBS Studio (.mp4 или .mkv)",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=6.0,
        help="Ускорение полётного видео из OBS (по умолчанию 6.0x)",
    )
    parser.add_argument(
        "--output",
        default=str(project_dir / "video" / "Luna2_Video_Final_OBS.mp4"),
        help="Путь к итоговому MP4-файлу",
    )
    args = parser.parse_args()

    logger.info("Starting assemble_obs_video: input=%s, speed=%.1fx", args.input, args.speed)
    assemble_video(
        obs_input=pathlib.Path(args.input),
        output_mp4=pathlib.Path(args.output),
        speed=args.speed,
        project_dir=project_dir,
        logger=logger,
    )
    out_p = pathlib.Path(args.output)
    logger.info(
        "Finished assemble_obs_video in %.2f s -> %s (%.2f MB)",
        time.perf_counter() - t0,
        out_p,
        out_p.stat().st_size / (1024 * 1024),
    )


if __name__ == "__main__":
    main()
