"""Автоматическая проверка всех итоговых файлов проекта «Луна-2»."""

import datetime
import json
import logging
import pathlib
import re
import time
import xml.etree.ElementTree as ET
import zipfile

import imageio.v2 as imageio
import pandas as pd
from pptx import Presentation


LOGGER_NAME = "verify_artifacts"
KSP_DIR = pathlib.Path(r"C:\Games\Kerbal Space Program")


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


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting artifact verification in %s", project_dir)

    failures: list[str] = []

    # 1. Проверяем чистоту сборки KSP и kRPC
    ksp_checks = {
        "KSP_x64.exe": (KSP_DIR / "KSP_x64.exe").exists(),
        "KRPC.dll": (KSP_DIR / "GameData" / "kRPC" / "KRPC.dll").exists(),
        "Luna2_VostokL.craft in VAB": (KSP_DIR / "Ships" / "VAB" / "Luna2_VostokL.craft").exists(),
        "TestingTools.dll removed": not (KSP_DIR / "GameData" / "kRPC" / "TestingTools.dll").exists(),
    }
    for k, ok in ksp_checks.items():
        logger.info("KSP check [%s]: %s", k, ok)
        if not ok:
            failures.append(f"KSP check failed: {k}")

    # 2. Проверяем телеметрию и сходимость модели
    ascent_csv = project_dir / "data" / "telemetry_ascent.csv"
    if not ascent_csv.exists():
        failures.append("Missing data/telemetry_ascent.csv")
    else:
        df = pd.read_csv(ascent_csv)
        logger.info("Telemetry ascent rows: %d (t_end=%.2f s)", len(df), float(df["time_s"].iloc[-1]))
        if len(df) < 1000:
            failures.append(f"Expected > 1000 ascent telemetry rows, got {len(df)}")

    metrics_path = project_dir / "data" / "comparison_metrics.json"
    if not metrics_path.exists():
        failures.append("Missing data/comparison_metrics.json")
    else:
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        asc = metrics["ascent_comparison"]
        for key in ("altitude_m", "surface_speed_ms", "mass_kg"):
            err = asc[key]["rel_end_err_pct"]
            logger.info("Ascent metric [%s]: end_err=%.2f%%, NRMSE=%.2f%%", key, err, asc[key]["nrmse_pct"])
            if err > 10.5 or asc[key]["nrmse_pct"] > 3.0:
                failures.append(
                    f"Ascent metric {key} out of bounds: end_err={err:.2f}%, NRMSE={asc[key]['nrmse_pct']:.2f}%"
                )

        # Проверяем, что из mission_summary["events"] не пропали реальные значения KSP
        t1_k = float(metrics.get("stage1_burnout", {}).get("ksp", {}).get("time_s", 0.0))
        dv_tli_k = float(metrics.get("ksp_mun_results", {}).get("tli_burn", {}).get("burn", {}).get("dv_planned_ms", 0.0))
        mun_imp = metrics.get("ksp_mun_results", {}).get("mun_impact", {})
        v_imp_k = float(mun_imp.get("impact_orbital_speed_ms", 0.0))
        t_tr_k = float(mun_imp.get("transfer_time_hours", 0.0))
        if t1_k < 50.0:
            failures.append(f"Invalid KSP stage1 burnout time (expected ~77.26 s): {t1_k}")
        if dv_tli_k < 800.0 or v_imp_k < 800.0 or t_tr_k < 20.0:
            failures.append(
                f"Zero/missing KSP Mun metrics: dv_tli={dv_tli_k}, v_imp={v_imp_k}, t_transfer={t_tr_k}"
            )

    # 3. Проверяем отчёт DOCX по ГОСТ и PDF под печать
    docx_path = project_dir / "docs" / "Отчет_Луна2_ВАРКТ.docx"
    if not docx_path.exists():
        failures.append("Missing docs/Отчет_Луна2_ВАРКТ.docx")
    else:
        with zipfile.ZipFile(docx_path, "r") as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/")]
            root = ET.fromstring(zf.read("word/document.xml"))
            w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            m_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
            pg_mar = root.find(f".//{w}pgMar")
            margins = dict(pg_mar.attrib) if pg_mar is not None else {}
            tbl_count = len(list(root.iter(f"{w}tbl")))
            para_count = len(list(root.iter(f"{w}p")))
            omath_count = len(list(root.iter(f"{m_ns}oMath")))

            # Проверяем, что в обычном тексте и таблицах не осталось сырых подчёркиваний '_'
            protected_re = re.compile(
                r"(?:[A-Za-z0-9_\-./]+/)?[A-Za-z0-9_\-]+\.(?:py|csv|json|png|md|craft|cs|docx|pptx|mp4|pdf)"
                r"|\b(?:Luna2_VostokL|probeCoreSphere_v2|probeCoreHex_v2|fmt_ru|fmt_sci_ru|ejectionForce|AI_Usage_Log)\b"
            )
            math_sub_re = re.compile(
                r"(?<![A-Za-zА-Яа-яЁё0-9_])(Δ[vtm]|d[emv]\u20D7?|[A-Za-zА-Яа-яЁёμωφρθαṁ]\u20D7?)_([A-Za-zА-Яа-яЁё0-9∞Στ]+(?:[.,][A-Za-zА-Яа-яЁё0-9]+)*)"
            )
            raw_underscores: list[str] = []
            dangling_fig_re = re.compile(
                r"(?:рисун\w*|рис\.)\s+(?:4\.[4-6]|4\.1[–-]4\.6)",
                re.IGNORECASE,
            )
            dangling_figs: list[str] = []
            forbidden_solver_re = re.compile(r"\b(?:RK4|RK45|SciPy)\b")
            forbidden_docx: list[str] = []
            for p_el in root.iter(f"{w}p"):
                is_code = any(
                    rf.attrib.get(f"{w}ascii") == "Consolas"
                    for rf in p_el.iter(f"{w}rFonts")
                )
                if is_code:
                    continue
                p_txt = "".join(t.text or "" for t in p_el.iter(f"{w}t"))
                cleaned = protected_re.sub(" ", p_txt)
                for mm in math_sub_re.finditer(cleaned):
                    raw_underscores.append(mm.group(0))
                for dm in dangling_fig_re.finditer(p_txt):
                    dangling_figs.append(dm.group(0))
                for fm in forbidden_solver_re.finditer(p_txt):
                    forbidden_docx.append(fm.group(0))

            logger.info(
                "DOCX report check: size=%.1f KB, paragraphs=%d, tables=%d, oMath=%d, embedded_images=%d, raw_math_underscores=%d, dangling_fig_refs=%d, forbidden_solver_refs=%d, margins=%s",
                docx_path.stat().st_size / 1024.0,
                para_count,
                tbl_count,
                omath_count,
                len(media),
                len(raw_underscores),
                len(dangling_figs),
                len(forbidden_docx),
                margins,
            )
            if len(media) != 13:
                failures.append(f"Expected strictly 13 embedded images (1.1, 2.1-2.3, 3.1-3.6, 4.1-4.3) in DOCX, got {len(media)}")
            if omath_count < 10:
                failures.append(f"Expected >= 10 native OMML equations in DOCX, got {omath_count}")
            if raw_underscores:
                failures.append(f"Found raw math underscores in DOCX prose/tables: {raw_underscores[:10]}")
            if dangling_figs:
                failures.append(f"Found dangling figure references in DOCX: {dangling_figs[:10]}")
            if forbidden_docx:
                failures.append(f"Found forbidden RK4/SciPy references in DOCX: {forbidden_docx[:10]}")

    pdf_path = project_dir / "docs" / "Отчет_Луна2_ВАРКТ.pdf"
    if not pdf_path.exists():
        failures.append("Missing docs/Отчет_Луна2_ВАРКТ.pdf")
    else:
        pdf_kb = pdf_path.stat().st_size / 1024.0
        logger.info("PDF report check: size=%.1f KB", pdf_kb)
        if pdf_kb < 100.0:
            failures.append(f"PDF report unexpectedly small: {pdf_kb:.1f} KB")

    # 4. Проверяем презентацию (15 слайдов: 14 основных + 1 резервный)
    pptx_path = project_dir / "docs" / "Презентация_Луна2_ВАРКТ.pptx"
    if not pptx_path.exists():
        failures.append("Missing docs/Презентация_Луна2_ВАРКТ.pptx")
    else:
        prs = Presentation(str(pptx_path))
        pptx_raw_underscores: list[str] = []
        forbidden_pptx: list[str] = []
        for s_idx, slide in enumerate(prs.slides, start=1):
            for shp in slide.shapes:
                texts: list[str] = []
                if shp.has_text_frame:
                    texts.append(shp.text_frame.text)
                if shp.has_table:
                    for row in shp.table.rows:
                        for cell in row.cells:
                            texts.append(cell.text_frame.text)
                for txt in texts:
                    cleaned = protected_re.sub(" ", txt)
                    for mm in math_sub_re.finditer(cleaned):
                        pptx_raw_underscores.append(f"S{s_idx}:{mm.group(0)}")
                    for fm in forbidden_solver_re.finditer(txt):
                        forbidden_pptx.append(f"S{s_idx}:{fm.group(0)}")
        logger.info(
            "PPTX presentation check: slides=%d, size=%.1f KB, raw_math_underscores=%d, forbidden_solver_refs=%d",
            len(prs.slides),
            pptx_path.stat().st_size / 1024.0,
            len(pptx_raw_underscores),
            len(forbidden_pptx),
        )
        if len(prs.slides) != 15:
            failures.append(f"Expected 15 slides in PPTX, got {len(prs.slides)}")
        if pptx_raw_underscores:
            failures.append(f"Found raw math underscores in PPTX: {pptx_raw_underscores[:10]}")
        if forbidden_pptx:
            failures.append(f"Found forbidden RK4/SciPy references in PPTX: {forbidden_pptx[:10]}")

    # 5. Проверяем видеоотчёт MP4
    mp4_path = project_dir / "video" / "Luna2_Video_Report_MVP.mp4"
    if not mp4_path.exists():
        failures.append("Missing video/Luna2_Video_Report_MVP.mp4")
    else:
        reader = imageio.get_reader(str(mp4_path))
        meta = reader.get_meta_data()
        first_frame = reader.get_data(0)
        reader.close()
        logger.info(
            "MP4 video check: size=%.2f MB, duration=%.1f s, fps=%s, shape=%s",
            mp4_path.stat().st_size / (1024 * 1024),
            float(meta.get("duration", 0.0)),
            meta.get("fps"),
            first_frame.shape,
        )
        if mp4_path.stat().st_size < 100_000:
            failures.append("MP4 video file unexpectedly small")

    # 6. Проверяем лог ИИ
    ai_log_path = project_dir / "docs" / "AI_Usage_Log.md"
    logger.info("AI_Usage_Log.md exists: %s", ai_log_path.exists())
    if not ai_log_path.exists():
        failures.append("Missing docs/AI_Usage_Log.md")

    # 7. Проверяем, что пишутся файлы логов
    log_files = list((project_dir / "logs").glob("*.log"))
    logger.info("Log files present in logs/: %d", len(log_files))

    elapsed = time.perf_counter() - t0
    if failures:
        for fmsg in failures:
            logger.error("VERIFICATION FAILURE: %s", fmsg)
        logger.error("Verification finished with %d failure(s) in %.2f s", len(failures), elapsed)
        raise SystemExit(1)
    logger.info("ALL VERIFICATION CHECKS PASSED in %.2f s!", elapsed)


if __name__ == "__main__":
    main()
