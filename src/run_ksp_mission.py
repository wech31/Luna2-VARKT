"""End-to-end KSP 1.12.3 launcher and mission runner using krpctools TestingTools."""

import datetime
import logging
import os
import pathlib
import re
import shutil
import subprocess
import time

import krpc
from krpctools.game.ksp import KSP
from PIL import Image

import autopilot_luna2
import window_capture


LOGGER_NAME = "run_ksp_mission"
KSP_DIR = pathlib.Path(r"C:\Games\Kerbal Space Program")
KRPC_ZIP = pathlib.Path(
    r"C:\Users\User\.gemini\antigravity\brain\e58f565b-3422-4386-ac04-d9f9e7677d2b\scratch\downloads\krpc-0.8.0.zip"
)


def setup_logging(project_dir: pathlib.Path) -> logging.Logger:
    logs_dir = project_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    log_path = logs_dir / f"{LOGGER_NAME}_{today_str}.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
    )
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(formatter)
    root_logger.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(formatter)
    root_logger.addHandler(sh)
    return logging.getLogger(LOGGER_NAME)


def configure_ksp_settings(ksp_dir: pathlib.Path, logger: logging.Logger) -> None:
    """Ensure KSP runs windowed 1280x720 and never pauses when unfocused."""
    settings_path = ksp_dir / "settings.cfg"
    if settings_path.exists():
        txt = settings_path.read_text(encoding="utf-8", errors="replace")
        replacements = {
            "FULLSCREEN": "False",
            "SCREEN_RESOLUTION_WIDTH": "1280",
            "SCREEN_RESOLUTION_HEIGHT": "720",
            "SIMULATE_IN_BACKGROUND": "True",
            "SHOW_WHATSNEW_DIALOG": "False",
            "SHOW_WHATSNEW_DIALOG_SettingExists": "True",
            "SHOW_WHATSNEW_DIALOG_VersionsShown": "1.12.3;1.12.2;1.12.1;1.12.0;1.12;1.7.1",
            "SHOW_ANALYTICS_DIALOG": "False",
            "SHOW_ANALYTICS_DIALOG_SettingExists": "True",
        }
        for key, val in replacements.items():
            pattern = re.compile(rf"^\s*{re.escape(key)}\s*=.*$", re.MULTILINE)
            if pattern.search(txt):
                txt = pattern.sub(f"{key} = {val}", txt)
            else:
                # Insert top-level KSP settings right after SETTINGS_FILE_VERSION (before nested {} blocks)
                if re.search(r"(?m)^SETTINGS_FILE_VERSION\s*=.*$", txt):
                    txt = re.sub(
                        r"(?m)^(SETTINGS_FILE_VERSION\s*=.*)$",
                        rf"\g<1>\n{key} = {val}",
                        txt,
                        count=1,
                    )
                else:
                    txt = f"{key} = {val}\n" + txt
        settings_path.write_text(txt, encoding="utf-8")
        logger.info("Updated existing %s for 1280x720 windowed + background simulation", settings_path)
    else:
        minimal = (
            "SETTINGS_FILE_VERSION = 1.12.3\n"
            "FULLSCREEN = False\n"
            "SCREEN_RESOLUTION_WIDTH = 1280\n"
            "SCREEN_RESOLUTION_HEIGHT = 720\n"
            "SIMULATE_IN_BACKGROUND = True\n"
            "UI_SCALE = 1\n"
        )
        settings_path.write_text(minimal, encoding="utf-8")
        logger.info("Created %s for 1280x720 windowed + background simulation", settings_path)


def wait_for_krpc_flight(proc: subprocess.Popen, timeout_s: float, logger: logging.Logger):
    """Poll kRPC TCP server until KSP reaches Flight scene with an active vessel."""
    deadline = time.perf_counter() + timeout_s
    last_err = ""
    while time.perf_counter() < deadline:
        rc = proc.poll()
        if rc is not None:
            raise RuntimeError(f"KSP_x64.exe exited prematurely with return code {rc}")
        try:
            conn = krpc.connect(name="Luna-2 Runner")
            scene = conn.krpc.game_scene
            if scene == conn.krpc.GameScene.flight:
                vessel = conn.space_center.active_vessel
                if vessel is not None:
                    logger.info(
                        "Connected to kRPC in Flight scene! Vessel='%s', parts=%d",
                        vessel.name,
                        len(vessel.parts.all),
                    )
                    return conn
            logger.info("kRPC online, waiting for Flight scene (current=%s)...", scene)
            conn.close()
        except Exception as exc:
            msg = str(exc)
            if msg != last_err:
                logger.info("Waiting for kRPC server on 127.0.0.1:50000 (%s)...", msg[:120])
                last_err = msg
        time.sleep(2.0)
    raise TimeoutError(f"Timed out after {timeout_s} s waiting for KSP kRPC Flight scene")


def cleanup_testing_tools(ksp_dir: pathlib.Path, project_dir: pathlib.Path, logger: logging.Logger) -> None:
    """Remove temporary TestingTools test DLLs while keeping clean kRPC + user craft ready."""
    krpc_dir = ksp_dir / "GameData" / "kRPC"
    for fname in ("TestingTools.dll", "TestingTools.xml", "KRPC.Benchmark.dll", "KRPC.Benchmark.xml", "SuppressWhatsNew.dll"):
        fpath = krpc_dir / fname
        if fpath.exists():
            fpath.unlink()
            logger.info("Removed temporary test addon file: %s", fpath)

    # Also stage Luna2_VostokL.craft into a clean user sandbox save
    user_save_vab = ksp_dir / "saves" / "Luna2_VARKT" / "Ships" / "VAB"
    user_save_vab.mkdir(parents=True, exist_ok=True)
    shutil.copy2(project_dir / "ksp" / "Luna2_VostokL.craft", user_save_vab / "Luna2_VostokL.craft")
    krpc_save = ksp_dir / "saves" / "krpctest" / "persistent.sfs"
    if krpc_save.exists():
        shutil.copy2(krpc_save, ksp_dir / "saves" / "Luna2_VARKT" / "persistent.sfs")
    logger.info("Prepared clean user save 'Luna2_VARKT' with Luna2_VostokL.craft in VAB")


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting automated KSP mission run in %s", project_dir)

    configure_ksp_settings(KSP_DIR, logger)

    game = KSP(directory=str(KSP_DIR), krpc=str(KRPC_ZIP))
    game.kill_all()
    time.sleep(1.0)

    # Install TestingTools addon & auto-start kRPC settings.cfg
    game.install_addon()
    suppress_src = project_dir / "ksp" / "SuppressWhatsNew.dll"
    suppress_dst = KSP_DIR / "GameData" / "kRPC" / "SuppressWhatsNew.dll"
    shutil.copy2(suppress_src, suppress_dst)
    logger.info("Installed native WhatsNew suppressor addon: %s", suppress_dst)
    # Hide kRPC main server window so KSP screenshots are completely unobstructed
    krpc_cfg = KSP_DIR / "GameData" / "kRPC" / "PluginData" / "settings.cfg"
    if krpc_cfg.exists():
        ktxt = krpc_cfg.read_text(encoding="utf-8", errors="replace")
        ktxt = ktxt.replace("mainWindowVisible = True", "mainWindowVisible = False")
        krpc_cfg.write_text(ktxt, encoding="utf-8")
        logger.info("Set mainWindowVisible = False in %s", krpc_cfg)
    game.copy_blank_save("krpctest")
    # Patch bundled 1.12.5 save version down to installed 1.12.3 so KSPUpgradePipeline accepts it
    sfs_path = KSP_DIR / "saves" / "krpctest" / "persistent.sfs"
    if sfs_path.exists():
        sfs_txt = sfs_path.read_text(encoding="utf-8", errors="replace")
        sfs_txt = sfs_txt.replace("1.12.5", "1.12.3")
        sfs_path.write_text(sfs_txt, encoding="utf-8")
        logger.info("Patched %s save version 1.12.5 -> 1.12.3", sfs_path)
    logger.info("Installed TestingTools addon and blank save 'krpctest'")

    # Stage craft into both global VAB and krpctest save VAB
    craft_src = project_dir / "ksp" / "Luna2_VostokL.craft"
    for dst_dir in (
        KSP_DIR / "Ships" / "VAB",
        KSP_DIR / "saves" / "krpctest" / "Ships" / "VAB",
    ):
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(craft_src, dst_dir / "Luna2_VostokL.craft")

    # Clear old video frames
    frames_dir = project_dir / "screenshots" / "video_frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(KSP_DIR / "KSP_x64.exe"),
        "-popupwindow",
        "-screen-width",
        "1280",
        "-screen-height",
        "720",
        "--krpctest-load-game=krpctest",
        "--krpctest-load-craft=Luna2_VostokL",
        "--krpctest-load-craft-directory=VAB",
        f"--krpctest-load-craft-fixture-dir={project_dir / 'ksp'}",
        "--krpctest-load-launch-site=LaunchPad",
    ]
    logger.info("Launching KSP_x64.exe: %s", " ".join(cmd))
    proc = subprocess.Popen(cmd, cwd=str(KSP_DIR))

    frame_counter = 0

    def capture_milestone(name: str) -> None:
        out_png = project_dir / "screenshots" / f"{name}.png"
        window_capture.save_ksp_screenshot(out_png)
        if name == "stage_01_launchpad" and out_png.exists():
            with Image.open(out_png) as img:
                if window_capture.is_whatsnew_visible(img):
                    logger.error("FAIL-FAST: WhatsNewDialog is still visible in stage_01_launchpad.png!")
                    raise RuntimeError("WhatsNewDialog still visible in stage_01_launchpad.png")
                logger.info("VERIFIED: stage_01_launchpad.png is completely unobstructed!")

    def capture_video_frame(tag: str) -> None:
        nonlocal frame_counter
        frame_counter += 1
        out_jpg = frames_dir / f"frame_{frame_counter:04d}_{tag}.jpg"
        window_capture.save_ksp_screenshot(out_jpg, jpeg_quality=85)

    conn = None
    try:
        conn = wait_for_krpc_flight(proc=proc, timeout_s=240.0, logger=logger)
        window_capture.dismiss_whatsnew_dialog()
        time.sleep(0.5)
        summary = autopilot_luna2.run_mission(
            conn=conn,
            project_dir=project_dir,
            logger=logger,
            capture_milestone=capture_milestone,
            capture_video_frame=capture_video_frame,
        )
        logger.info("Mission completed successfully! Captured %d video frames.", frame_counter)
        logger.info("Key events: %s", list(summary.get("events", {}).keys()))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                logger.warning("Error closing kRPC connection", exc_info=True)
        logger.info("Stopping KSP process (pid=%d)...", proc.pid)
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            logger.warning("KSP did not exit cleanly in 15 s; killing process")
            proc.kill()
        game.kill_all()
        time.sleep(1.5)
        cleanup_testing_tools(KSP_DIR, project_dir, logger)
        logger.info("Total run_ksp_mission elapsed time: %.2f s", time.perf_counter() - t0)


if __name__ == "__main__":
    main()
