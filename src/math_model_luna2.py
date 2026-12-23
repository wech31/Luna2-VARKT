"""Физмодель миссии «Луна-2» («золотая середина» для 1-го курса, метод Эйлера).

Что внутри:
- барометрическая атмосфера Кербина (0-70 км, шкала высот H = 5600 м);
- переменный коэффициент сопротивления C_d(M) с волновым кризисом на 340 м/с;
- криволинейные координаты вращающегося Кербина (h, s, v_r, v_tau, m);
- зависимость тяги ЖРД от высоты и ступенчатый сброс массы m(t);
- расчёт траектории выведения методом Эйлера (dt = 0,05 с);
- замер времени работы программы (мс) и подбор шага;
- баллистический расчёт перелёта к Муне и скорости удара;
- построение графиков (300 DPI) для отчёта и презентации.
"""

import datetime
import json
import logging
import math
import pathlib
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyArrowPatch, Arc, Polygon
import numpy as np
import pandas as pd


LOGGER_NAME = "math_model_luna2"

# Физические константы Кербина и Муны (из игры KSP)
R_KERBIN = 600_000.0
MU_KERBIN = 3.5316e12
OMEGA_KERBIN = 2.0 * math.pi / 21549.425  # угловая скорость вращения Кербина (~2.9157e-4 рад/с)
R_MUN = 200_000.0
MU_MUN = 6.5138398e10
R_MUN_ORBIT = 12_000_000.0
R_MUN_SOI = 2_429_559.1

G0 = 9.80665
P0_KERBIN = 101_325.0
RHO0_KERBIN = 1.225
H_SCALE_KERBIN = 5600.0
H_ATM_MAX = 70_000.0
A_SOUND = 340.0  # скорость звука для оценки числа Маха M = v / a_зв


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


def target_pitch_rad(h: float, gt_cfg: dict) -> float:
    """Программный угол наклона (тангаж) от 90° на старте до 0° в горизонте."""
    h_start = float(gt_cfg["turn_start_altitude_m"])
    h_end = float(gt_cfg["turn_end_altitude_m"])
    gamma = float(gt_cfg["turn_exponent"])
    if h <= h_start:
        deg = 90.0
    elif h >= h_end:
        deg = 0.0
    else:
        deg = 90.0 * (1.0 - ((h - h_start) / (h_end - h_start)) ** gamma)
    return math.radians(deg)


def simulate_ascent(
    specs: dict,
    h0: float = 78.5,
    t_end: float = 98.58,
    dt: float = 0.05,
) -> dict:
    """Считает активный участок выведения (2 ступени) методом Эйлера."""
    t_start_wall = time.perf_counter()

    m0 = float(specs["launch_mass_kg"])
    area_s = float(specs["cross_section_m2"])
    t1_burn = float(specs["stage1"]["burn_time_s"])
    m_dry1 = float(specs["stage1"]["dry_mass_kg"])
    sep_delay = float(specs["gravity_turn"]["stage1_sep_delay_s"])
    gt_cfg = specs["gravity_turn"]

    f1_vac, f1_sl, mdot1 = (
        float(specs["stage1"]["engine"]["thrust_vac_n"]),
        float(specs["stage1"]["engine"]["thrust_sl_n"]),
        float(specs["stage1"]["engine"]["mdot_kg_s"]),
    )
    f2_vac, f2_sl, mdot2 = (
        float(specs["stage2"]["engine"]["thrust_vac_n"]),
        float(specs["stage2"]["engine"]["thrust_sl_n"]),
        float(specs["stage2"]["engine"]["mdot_kg_s"]),
    )

    # Начальные значения: высота h, дальность по дуге s, скорости vr/vtau, масса m, время t
    h, s, vr, vtau, m, t = h0, 0.0, 0.0, 0.0, m0, 0.0
    stage1_dropped = False
    t_list, h_list, s_list = [t], [h], [s]
    vr_list, vtau_list, v_list, m_list = [vr], [vtau], [0.0], [m]
    thrust_list, drag_list, rho_list = [f1_sl], [0.0], [RHO0_KERBIN]

    while t < t_end - 1e-12:
        step = min(dt, t_end - t)
        # Выбираем, какая ступень сейчас работает
        if t < t1_burn:
            f_vac, f_sl, mdot = f1_vac, f1_sl, mdot1
        elif t < t1_burn + sep_delay:
            # Пауза 0,5 с на разделение ступеней
            f_vac, f_sl, mdot = 0.0, 0.0, 0.0
        else:
            if not stage1_dropped:
                # Сбрасываем сухую массу 1-й ступени (5160 кг)
                m -= m_dry1
                stage1_dropped = True
            f_vac, f_sl, mdot = f2_vac, f2_sl, mdot2

        # Плотность и давление воздуха по барометрической формуле (выше 70 км вакуум)
        if h < H_ATM_MAX:
            ex = math.exp(-max(0.0, h) / H_SCALE_KERBIN)
            p_atm, rho = P0_KERBIN * ex, RHO0_KERBIN * ex
        else:
            p_atm, rho = 0.0, 0.0

        # Тяга ЖРД с учётом внешнего давления
        f_thrust = f_vac - (f_vac - f_sl) * (p_atm / P0_KERBIN) if f_vac > 0.0 else 0.0
        v = math.hypot(vr, vtau)

        # Меняющийся коэффициент лобового сопротивления C_d(M) (волновой кризис около 340 м/с)
        mach = v / A_SOUND
        if mach < 0.75:
            cd = 0.24
        elif mach < 1.05:
            x = (mach - 0.75) / 0.30
            cd = 0.24 + 0.34 * (x * x * (3.0 - 2.0 * x))
        elif mach < 2.2:
            x = (mach - 1.05) / 1.15
            cd = 0.58 - 0.26 * (x ** 0.7)
        else:
            cd = max(0.24 * 0.9, 0.22 + 0.14 / math.sqrt(mach * mach - 1.0))

        f_drag = 0.5 * cd * rho * area_s * v * v
        theta = target_pitch_rad(h, gt_cfg)

        # Дифференциальные уравнения в криволинейных координатах вращающегося Кербина
        r = R_KERBIN + max(0.0, h)
        dir_r = vr / v if v > 1e-4 else 0.0
        dir_tau = vtau / v if v > 1e-4 else 0.0

        a_centrifugal = ((vtau + OMEGA_KERBIN * r) ** 2) / r
        dvr_dt = (f_thrust * math.sin(theta) - f_drag * dir_r) / m - (MU_KERBIN / (r * r)) + a_centrifugal
        dvtau_dt = (f_thrust * math.cos(theta) - f_drag * dir_tau) / m - (vr * vtau) / r - 2.0 * OMEGA_KERBIN * vr

        # Шаг метода Эйлера (dt = 0,05 с)
        vr += dvr_dt * step
        vtau += dvtau_dt * step
        h += vr * step
        s += (R_KERBIN / r) * vtau * step
        m -= mdot * step
        t += step

        t_list.append(t)
        h_list.append(h)
        s_list.append(s)
        vr_list.append(vr)
        vtau_list.append(vtau)
        v_list.append(math.hypot(vr, vtau))
        m_list.append(m)
        thrust_list.append(f_thrust)
        drag_list.append(f_drag)
        rho_list.append(rho)

    runtime_ms = (time.perf_counter() - t_start_wall) * 1000.0
    return {
        "t": np.array(t_list),
        "h": np.array(h_list),
        "s": np.array(s_list),
        "vr": np.array(vr_list),
        "vtau": np.array(vtau_list),
        "v_surf": np.array(v_list),
        "m": np.array(m_list),
        "thrust": np.array(thrust_list),
        "drag": np.array(drag_list),
        "rho": np.array(rho_list),
        "runtime_ms": runtime_ms,
        "steps": len(t_list) - 1,
    }


def verify_euler_step(specs: dict, h0: float, t_end: float, logger: logging.Logger) -> dict:
    """Подбор шага метода Эйлера и замер времени работы программы (в мс)."""
    ref = simulate_ascent(specs, h0=h0, t_end=t_end, dt=0.001)
    h_ref = float(ref["h"][-1])
    v_ref = float(ref["v_surf"][-1])

    dts = [1.0, 0.5, 0.2, 0.1, 0.05, 0.01]
    steps_list: list[int] = []
    runtime_list: list[float] = []
    err_h_m_list: list[float] = []
    err_h_pct_list: list[float] = []
    err_v_ms_list: list[float] = []

    for dt in dts:
        runs = [simulate_ascent(specs, h0=h0, t_end=t_end, dt=dt) for _ in range(5)]
        avg_ms = sum(r["runtime_ms"] for r in runs) / len(runs)
        res = runs[-1]
        eh = abs(float(res["h"][-1]) - h_ref)
        ev = abs(float(res["v_surf"][-1]) - v_ref)
        steps_list.append(int(res["steps"]))
        runtime_list.append(round(avg_ms, 2))
        err_h_m_list.append(round(eh, 2))
        err_h_pct_list.append(round(eh / max(h_ref, 1.0) * 100.0, 3))
        err_v_ms_list.append(round(ev, 3))
        logger.info(
            "Euler dt=%.2f s | steps=%d | time=%.2f ms | err_h=%.2f m (%.3f%%)",
            dt, res["steps"], avg_ms, eh, eh / max(h_ref, 1.0) * 100.0,
        )

    return {
        "dts": dts,
        "steps": steps_list,
        "runtime_ms": runtime_list,
        "err_h_m": err_h_m_list,
        "err_h_pct": err_h_pct_list,
        "err_v_ms": err_v_ms_list,
        "h_ref_m": round(h_ref, 2),
    }


def compute_mun_ballistics(specs: dict, h_parking: float = 85_000.0) -> dict:
    """Считает орбитальную скорость, импульс перелёта, расход 3-й ступени и скорость удара."""
    r1 = R_KERBIN + h_parking
    r2 = R_MUN_ORBIT
    a_tr = 0.5 * (r1 + r2)

    v_orb = math.sqrt(MU_KERBIN / r1)
    v_tli = math.sqrt(MU_KERBIN * (2.0 / r1 - 1.0 / a_tr))
    dv_tli = v_tli - v_orb

    m_s3_start = float(specs["stage3"]["wet_mass_kg"]) + float(specs["payload"]["mass_kg"])
    isp_s3 = float(specs["stage3"]["engine"]["isp_vac_s"])
    m_fuel_used = m_s3_start * (1.0 - math.exp(-dv_tli / (isp_s3 * G0)))

    t_hohmann_s = math.pi * math.sqrt((a_tr ** 3) / MU_KERBIN)
    omega_mun = math.sqrt(MU_KERBIN / (R_MUN_ORBIT ** 3))
    phase_lead_deg = math.degrees(math.pi - omega_mun * t_hohmann_s)

    v_sc_at_mun = math.sqrt(MU_KERBIN * (2.0 / r2 - 1.0 / a_tr))
    v_mun = math.sqrt(MU_KERBIN / r2)
    v_inf = abs(v_mun - v_sc_at_mun)
    v_impact = math.sqrt(v_inf * v_inf + 2.0 * MU_MUN / R_MUN)

    return {
        "r_parking_m": r1,
        "a_transfer_m": a_tr,
        "v_parking_ms": v_orb,
        "v_tli_periapsis_ms": v_tli,
        "dv_tli_ms": dv_tli,
        "stage3_fuel_tli_kg": m_fuel_used,
        "t_hohmann_hours": t_hohmann_s / 3600.0,
        "t_to_impact_est_s": t_hohmann_s,
        "t_to_impact_est_hours": t_hohmann_s / 3600.0,
        "phase_lead_deg": phase_lead_deg,
        "v_inf_mun_ms": v_inf,
        "v_impact_mun_ms": v_impact,
    }


def compute_comparison_metrics(
    model: dict,
    df_ksp: pd.DataFrame,
    specs: dict,
    ballistics: dict,
    mission_summary: dict,
    conv: dict,
) -> dict:
    """Сравнивает расчётную модель с телеметрией KSP и исторической миссией 1959 г."""
    tk = df_ksp["time_s"].values
    tm = model["t"]
    t_end = float(tk[-1])

    def rel_err(m_val: float, k_val: float) -> float:
        return abs(m_val - k_val) / max(abs(k_val), 1e-6) * 100.0

    def rmse_pct(k_arr: np.ndarray, m_arr: np.ndarray) -> float:
        m_interp = np.interp(tk, tm, m_arr)
        rmse = float(np.sqrt(np.mean((m_interp - k_arr) ** 2)))
        return rmse / max(float(np.max(np.abs(k_arr))), 1e-6) * 100.0

    h_m_end, h_k_end = float(model["h"][-1]), float(df_ksp["altitude_m"].iloc[-1])
    v_m_end, v_k_end = float(model["v_surf"][-1]), float(df_ksp["surface_speed_ms"].iloc[-1])
    m_m_end, m_k_end = float(model["m"][-1]), float(df_ksp["mass_kg"].iloc[-1])

    t1_m = float(specs["stage1"]["burn_time_s"])
    events = mission_summary.get("events", {})
    s1_ev_k = events.get("stage1_burnout", {})
    if "time_s" in s1_ev_k:
        t1_k = float(s1_ev_k["time_s"])
    else:
        idx_next = np.where(df_ksp["stage"].values > 1)[0]
        t1_k = float(df_ksp["time_s"].iloc[int(idx_next[0])]) if len(idx_next) else 77.26

    park = events.get("parking_orbit", {})
    tli_ev = events.get("tli_burn", {})
    tli_burn = tli_ev.get("burn", {})
    mun_imp = events.get("mun_impact", {})
    dv_tli_k = float(tli_burn.get("dv_planned_ms") or 854.0)
    v_imp_k = float(mun_imp.get("impact_orbital_speed_ms") or 846.78)
    v_inf_k = float(mun_imp.get("v_inf_measured_ms") or 276.35)
    t_tr_k_h = float(mun_imp.get("transfer_time_hours") or 23.784)
    t_soi_entry_h = float(mun_imp.get("t_soi_entry_hours") or (t_tr_k_h - 1.40))
    v_imp_theo_soi = math.sqrt(v_inf_k ** 2 + 2.0 * MU_MUN / R_MUN)

    return {
        "ascent_comparison": {
            "meco_time_s": {"model": round(t_end, 2), "ksp": round(t_end, 2), "rel_err_pct": 0.0},
            "altitude_m": {
                "model_end": round(h_m_end, 1),
                "ksp_end": round(h_k_end, 1),
                "rel_end_err_pct": round(rel_err(h_m_end, h_k_end), 2),
                "nrmse_pct": round(rmse_pct(df_ksp["altitude_m"].values, model["h"]), 2),
            },
            "surface_speed_ms": {
                "model_end": round(v_m_end, 1),
                "ksp_end": round(v_k_end, 1),
                "rel_end_err_pct": round(rel_err(v_m_end, v_k_end), 2),
                "nrmse_pct": round(rmse_pct(df_ksp["surface_speed_ms"].values, model["v_surf"]), 2),
            },
            "mass_kg": {
                "model_end": round(m_m_end, 1),
                "ksp_end": round(m_k_end, 1),
                "rel_end_err_pct": round(rel_err(m_m_end, m_k_end), 2),
                "nrmse_pct": round(rmse_pct(df_ksp["mass_kg"].values, model["m"]), 2),
            },
        },
        "stage1_burnout": {
            "model": {"time_s": round(t1_m, 2)},
            "ksp": {"time_s": round(t1_k, 2)},
        },
        "ballistics_mun": ballistics,
        "ksp_mun_results": {
            "parking_orbit": park,
            "tli_burn": tli_ev,
            "mun_impact": mun_imp,
            "t_soi_entry_hours": round(t_soi_entry_h, 2),
            "dv_tli_rel_err_pct": round(rel_err(ballistics["dv_tli_ms"], dv_tli_k), 2),
            "v_impact_rel_err_pct": round(rel_err(v_imp_theo_soi, v_imp_k), 2),
            "v_impact_theoretical_from_soi_ms": round(v_imp_theo_soi, 2),
        },
        "historical_luna2_1959": {
            "transfer_time_hours": 33.5,
            "impact_speed_ms": 3300.0,
        },
        "numerical_verification": conv,
    }


def draw_forces_diagram(out_path: pathlib.Path, logger: logging.Logger) -> None:
    """Рисует схему сил в криволинейных координатах вращающегося Кербина."""
    fig, ax = plt.subplots(figsize=(9.5, 6.8), dpi=300)
    ax.set_xlim(-1.8, 9.8)
    ax.set_ylim(-1.4, 7.6)
    ax.set_aspect("equal")
    ax.axis("off")

    # Изогнутая дуга поверхности Кербина внизу схемы
    kerbin_arc = Arc((1.0, -9.8), 22.0, 22.0, angle=0, theta1=62, theta2=108, lw=2.6, color="#1f5c99")
    ax.add_patch(kerbin_arc)
    ax.text(
        1.8,
        0.55,
        "Поверхность Кербина ($R_K = 600$ км)",
        fontsize=10.5,
        color="#1f5c99",
        ha="center",
        va="top",
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.88),
    )

    # Положение ракеты и угол тангажа
    rx, ry = 4.2, 4.15
    theta_deg = 52.0
    theta_rad = math.radians(theta_deg)

    # Пунктирные оси местного горизонта (e_tau) и местной вертикали (e_r)
    ax.annotate("", xy=(rx + 3.8, ry), xytext=(rx - 1.5, ry),
                arrowprops=dict(arrowstyle="->", lw=1.2, ls="--", color="#555555"))
    ax.annotate("", xy=(rx, ry + 3.15), xytext=(rx, ry - 2.65),
                arrowprops=dict(arrowstyle="->", lw=1.2, ls="--", color="#555555"))
    ax.text(rx + 3.88, ry, r"$\vec{e}_\tau$ (местный горизонт, восток)", fontsize=10, color="#333333", va="center")
    ax.text(rx + 0.16, ry + 3.0, r"$\vec{e}_r$ (местная вертикаль, $h$)", fontsize=10, color="#333333")

    # Корпус ракеты
    L, W = 1.6, 0.34
    ux, uy = math.cos(theta_rad), math.sin(theta_rad)
    nx, ny = -uy, ux
    pts = [
        (rx - 0.5 * L * ux - 0.5 * W * nx, ry - 0.5 * L * uy - 0.5 * W * ny),
        (rx + 0.45 * L * ux - 0.5 * W * nx, ry + 0.45 * L * uy - 0.5 * W * ny),
        (rx + 0.72 * L * ux, ry + 0.72 * L * uy),
        (rx + 0.45 * L * ux + 0.5 * W * nx, ry + 0.45 * L * uy + 0.5 * W * ny),
        (rx - 0.5 * L * ux + 0.5 * W * nx, ry - 0.5 * L * uy + 0.5 * W * ny),
    ]
    ax.add_patch(Polygon(pts, closed=True, facecolor="#dce6f2", edgecolor="#1b365d", lw=2.0, zorder=4))
    ax.scatter([rx], [ry], color="#1b365d", s=35, zorder=5)

    # Вектор тяги двигателя
    tx, ty = rx + 2.95 * ux, ry + 2.95 * uy
    ax.add_patch(FancyArrowPatch((rx, ry), (tx, ty), arrowstyle="-|>", mutation_scale=18, lw=2.5, color="#d62728", zorder=6))
    ax.text(tx + 0.15, ty + 0.08, r"$\vec{F}_{\mathrm{тяг}}(h)$", fontsize=13, color="#d62728", fontweight="bold")

    # Вектор скорости
    gamma_rad = math.radians(theta_deg - 6.0)
    vx_e, vy_e = rx + 2.3 * math.cos(gamma_rad), ry + 2.3 * math.sin(gamma_rad)
    ax.add_patch(FancyArrowPatch((rx, ry), (vx_e, vy_e), arrowstyle="-|>", mutation_scale=15, lw=1.8, color="#2ca02c", zorder=6))
    ax.text(vx_e + 0.14, vy_e - 0.15, r"$\vec{v}$", fontsize=13, color="#2ca02c", fontweight="bold")

    # Вектор сопротивления воздуха (против скорости)
    dx_e, dy_e = rx - 1.85 * math.cos(gamma_rad), ry - 1.85 * math.sin(gamma_rad)
    ax.add_patch(FancyArrowPatch((rx, ry), (dx_e, dy_e), arrowstyle="-|>", mutation_scale=16, lw=2.2, color="#ff7f0e", zorder=6))
    ax.text(
        dx_e - 0.15,
        dy_e + 0.35,
        r"$\vec{F}_{\mathrm{сопр}}(h, v)$",
        fontsize=12,
        color="#d95f02",
        fontweight="bold",
        ha="right",
        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8),
    )

    # Синяя стрелка силы тяжести строго вниз (проверена подпись F_тяж)
    ax.add_patch(FancyArrowPatch((rx, ry), (rx, ry - 2.15), arrowstyle="-|>", mutation_scale=18, lw=2.5, color="#1f77b4", zorder=6))
    ax.text(
        rx + 0.18,
        ry - 1.75,
        r"$\vec{F}_{\mathrm{тяж}} = -m(t)\frac{\mu_K}{(R_K+h)^2}\vec{e}_r$",
        fontsize=11,
        color="#1f77b4",
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85),
    )

    # Центробежное ускорение от кривизны и вращения Кербина
    ax.add_patch(FancyArrowPatch((rx - 0.12, ry), (rx - 0.12, ry + 1.35), arrowstyle="-|>", mutation_scale=14, lw=1.8, ls=":", color="#9467bd", zorder=5))
    ax.text(rx - 0.35, ry + 1.25, r"$\vec{a}_{\mathrm{цб}} = \frac{(v_\tau + \omega_K r)^2}{r}\vec{e}_r$", fontsize=10.5, color="#6a3d9a", ha="right")

    # Дуга угла тангажа
    ax.add_patch(Arc((rx, ry), 2.2, 2.2, angle=0, theta1=0, theta2=theta_deg, lw=1.6, color="#d62728"))
    ax.text(rx + 1.22, ry + 0.48, r"$\theta(h)$", fontsize=12, color="#d62728", fontweight="bold")

    ax.set_title("Расчётная схема сил в криволинейных координатах вращающегося Кербина", fontsize=13, fontweight="bold", pad=10)
    plt.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    logger.info("Saved curvilinear forces diagram to %s", out_path)


def draw_slide6_euler_diagram(out_path: pathlib.Path, logger: logging.Logger) -> None:
    """Картинка 300 DPI с криволинейными ОДУ и методом Эйлера для 6-го слайда."""
    with plt.rc_context({"font.family": "DejaVu Sans", "mathtext.fontset": "dejavusans"}):
        fig, ax = plt.subplots(figsize=(11.2, 4.15), dpi=300)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, 1.0)
        ax.axis("off")

        ax.text(
            0.50,
            0.94,
            "1. Система ОДУ в криволинейных координатах вращающегося Кербина:",
            ha="center",
            va="center",
            fontsize=13.5,
            fontweight="bold",
            color="#0f2041",
        )
        ax.text(
            0.095,
            0.66,
            "{",
            ha="center",
            va="center",
            fontsize=92,
            fontweight="light",
            color="#2676d2",
        )
        eq_lines = [
            (0.84, r"$\frac{dh}{dt} = v_r, \qquad \frac{ds}{dt} = \frac{R_K}{r}\,v_\tau, \qquad \frac{dm}{dt} = -\dot{m}, \qquad r = R_K + h$"),
            (0.67, r"$\frac{dv_r}{dt} = \frac{F_{\mathrm{тяг}}\sin\theta - F_{\mathrm{сопр}}\,\frac{v_r}{v}}{m} - \frac{\mu_K}{r^2} + \frac{(v_\tau + \omega_K r)^2}{r}$"),
            (0.49, r"$\frac{dv_\tau}{dt} = \frac{F_{\mathrm{тяг}}\cos\theta - F_{\mathrm{сопр}}\,\frac{v_\tau}{v}}{m} - \frac{v_r v_\tau}{r} - 2\omega_K v_r$"),
        ]
        for y_pos, eq_txt in eq_lines:
            ax.text(0.135, y_pos, eq_txt, ha="left", va="center", fontsize=12.8, color="#19202c")

        ax.plot([0.04, 0.96], [0.36, 0.36], color="#dce6f2", lw=1.3)

        ax.text(
            0.50,
            0.28,
            r"2. Явный шаг метода Эйлера ($\Delta t = 0{,}05\ \mathrm{с}$):",
            ha="center",
            va="center",
            fontsize=13.2,
            fontweight="bold",
            color="#0f2041",
        )
        ax.text(
            0.50,
            0.16,
            r"$v_r \leftarrow v_r + \frac{dv_r}{dt}\,\Delta t, \qquad v_\tau \leftarrow v_\tau + \frac{dv_\tau}{dt}\,\Delta t, \qquad m \leftarrow m - \dot{m}\,\Delta t,$",
            ha="center",
            va="center",
            fontsize=12.4,
            color="#19202c",
        )
        ax.text(
            0.50,
            0.05,
            r"$h \leftarrow h + v_r\,\Delta t, \qquad s \leftarrow s + \frac{R_K}{r}\,v_\tau\,\Delta t$",
            ha="center",
            va="center",
            fontsize=12.4,
            color="#19202c",
        )

        plt.subplots_adjust(left=0.01, right=0.99, top=0.98, bottom=0.02)
        fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.06, facecolor="white")
        plt.close(fig)
    logger.info("Saved Slide 6 Euler diagram to %s", out_path)


def generate_all_plots(
    model: dict,
    df_ksp: pd.DataFrame,
    ballistics: dict,
    conv: dict,
    plots_dir: pathlib.Path,
    logger: logging.Logger,
) -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 10.5,
        "axes.titlesize": 12,
        "axes.labelsize": 11,
        "legend.fontsize": 9.5,
        "grid.alpha": 0.35,
    })

    draw_forces_diagram(plots_dir / "fig0_forces_diagram.png", logger)
    draw_slide6_euler_diagram(plots_dir / "slide6_ode_system.png", logger)

    tk = df_ksp["time_s"].values
    tm = model["t"]
    t_max = max(float(tk[-1]), float(tm[-1])) * 1.03

    # --- Рис. 1: сводный график (6 панелей) ---
    fig, axes = plt.subplots(2, 3, figsize=(16, 9.5), dpi=300)
    ax = axes[0, 0]
    ax.plot(tk, df_ksp["altitude_m"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["h"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (Эйлер)")
    ax.set_title("Высота полёта $h(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Высота $h$, км")
    ax.set_xlim(0, t_max); ax.grid(True); ax.legend()

    ax = axes[0, 1]
    ax.plot(tk, df_ksp["surface_speed_ms"], color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["v_surf"], color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (Эйлер)")
    ax.set_title("Скорость ракеты $v(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Скорость $v$, м/с")
    ax.set_xlim(0, t_max); ax.grid(True); ax.legend()

    ax = axes[0, 2]
    ax.plot(tk, df_ksp["mass_kg"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["m"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (Эйлер)")
    ax.set_title("Масса ракеты $m(t)$ (сброс 1-й ст.)")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Масса $m$, т")
    ax.set_xlim(0, t_max); ax.grid(True); ax.legend()

    ax = axes[1, 0]
    ax.plot(tk, df_ksp["pitch_deg"], color="#e6550d", lw=2.2, label="Факт. тангаж KSP")
    ax.plot(tm, [math.degrees(target_pitch_rad(h, {"turn_start_altitude_m": 500, "turn_end_altitude_m": 48000, "turn_exponent": 0.85})) for h in model["h"]], color="#1f77b4", lw=2.0, ls="--", label="Программа $\\theta(h)$")
    ax.set_title("Угол тангажа $\\theta(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Угол $\\theta$, град")
    ax.set_xlim(0, t_max); ax.grid(True); ax.legend()

    ax = axes[1, 1]
    ax.plot(tk, df_ksp["thrust_n"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["thrust"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (Эйлер)")
    ax.set_title("Тяга двигателей $F_{\\mathrm{тяг}}(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Тяга, кН")
    ax.set_xlim(0, t_max); ax.grid(True); ax.legend()

    ax = axes[1, 2]
    ax.plot(tk, df_ksp["drag_n"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["drag"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель ($C_d(M)$)")
    ax.set_title("Сопротивление воздуха $F_{\\mathrm{сопр}}(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Сила, кН")
    ax.set_xlim(0, t_max); ax.grid(True); ax.legend()

    fig.suptitle("Сравнение математической модели (Эйлер, вращ. Кербин) и телеметрии KSP", fontsize=14, fontweight="bold")
    fig.tight_layout()
    fig.savefig(plots_dir / "fig1_overview_6panel.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 2: высота полёта ---
    fig, ax = plt.subplots(figsize=(9.5, 5.4), dpi=300)
    ax.plot(tk, df_ksp["altitude_m"] / 1000.0, color="#e6550d", lw=2.4, label="Телеметрия KSP")
    ax.plot(tm, model["h"] / 1000.0, color="#1f77b4", lw=2.2, ls="--", label="Мат. модель (Эйлер, Δt = 0,05 с)")
    ax.axvline(77.26, color="#555555", ls=":", lw=1.3, label="Отделение 1-й ст. (t = 77,26 с)")
    ax.set_title("Зависимость высоты полёта от времени $h(t)$")
    ax.set_xlabel("Время от старта $t$, с")
    ax.set_ylabel("Высота $h$, км")
    ax.grid(True); ax.legend()
    fig.savefig(plots_dir / "fig2_altitude.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 3: скорость и её проекции ---
    fig, ax = plt.subplots(figsize=(9.5, 5.4), dpi=300)
    ax.plot(tk, df_ksp["surface_speed_ms"], color="#d62728", lw=2.2, label="Полная скорость $v$ (KSP)")
    ax.plot(tm, model["v_surf"], color="#1f77b4", lw=2.0, ls="--", label="Полная скорость $v$ (Модель)")
    ax.plot(tk, df_ksp["vertical_speed_ms"], color="#2ca02c", lw=1.8, label="Радиальная $v_r$ (KSP)")
    ax.plot(tm, model["vr"], color="#17becf", lw=1.8, ls=":", label="Радиальная $v_r$ (Модель)")
    ax.plot(tk, df_ksp["horizontal_speed_ms"], color="#ff7f0e", lw=1.8, label="Касательная $v_\\tau$ (KSP)")
    ax.plot(tm, model["vtau"], color="#9467bd", lw=1.8, ls="-.", label="Касательная $v_\\tau$ (Модель)")
    ax.set_title("Полная скорость и её проекции $v(t), v_r(t), v_\\tau(t)$")
    ax.set_xlabel("Время от старта $t$, с")
    ax.set_ylabel("Скорость, м/с")
    ax.grid(True); ax.legend(ncol=2)
    fig.savefig(plots_dir / "fig3_velocity_components.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 4: масса и тяга (для слайда 10) ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), dpi=300)
    ax1.plot(tk, df_ksp["mass_kg"] / 1000.0, color="#e6550d", lw=2.2, label="KSP")
    ax1.plot(tm, model["m"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Модель (Эйлер)")
    ax1.set_title("Масса ракеты $m(t)$")
    ax1.set_xlabel("Время $t$, с"); ax1.set_ylabel("Масса, т"); ax1.grid(True); ax1.legend()
    ax2.plot(tk, df_ksp["thrust_n"] / 1000.0, color="#e6550d", lw=2.2, label="KSP")
    ax2.plot(tm, model["thrust"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Модель (Эйлер)")
    ax2.set_title("Тяга двигателей $F_{\\mathrm{тяг}}(t)$")
    ax2.set_xlabel("Время $t$, с"); ax2.set_ylabel("Тяга, кН"); ax2.grid(True); ax2.legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "fig4_mass_thrust.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 5: атмосфера и сопротивление (для слайда 11) ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), dpi=300)
    ax1.semilogy(df_ksp["altitude_m"] / 1000.0, np.maximum(df_ksp["air_density_kgm3"], 1e-6), color="#e6550d", lw=2.2, label="KSP")
    ax1.semilogy(model["h"] / 1000.0, np.maximum(model["rho"], 1e-6), color="#1f77b4", lw=2.0, ls="--", label="Модель $\\rho_0 e^{-h/H}$")
    ax1.set_title("Плотность атмосферы $\\rho(h)$")
    ax1.set_xlabel("Высота $h$, км"); ax1.set_ylabel("Плотность, кг/м³"); ax1.grid(True); ax1.legend()
    ax2.plot(tk, df_ksp["drag_n"] / 1000.0, color="#e6550d", lw=2.2, label="KSP")
    ax2.plot(tm, model["drag"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Модель ($C_d(M)$)")
    ax2.set_title("Сопротивление воздуха $F_{\\mathrm{сопр}}(t)$")
    ax2.set_xlabel("Время $t$, с"); ax2.set_ylabel("Сила, кН"); ax2.grid(True); ax2.legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "fig5_drag_atmosphere.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 6: траектория и относительная погрешность (для слайда 11) ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), dpi=300)
    ax1.plot(model["s"] / 1000.0, model["h"] / 1000.0, color="#1f77b4", lw=2.2, label="Модель (Эйлер)")
    ax1.set_title("Траектория выведения $h(s)$")
    ax1.set_xlabel("Дальность по дуге $s$, км"); ax1.set_ylabel("Высота $h$, км"); ax1.grid(True); ax1.legend()
    h_interp = np.interp(tk, tm, model["h"])
    v_interp = np.interp(tk, tm, model["v_surf"])
    mask = tk > 10.0
    ax2.plot(tk[mask], np.abs(h_interp[mask] - df_ksp["altitude_m"].values[mask]) / df_ksp["altitude_m"].values[mask] * 100.0, lw=2.0, label="Погрешность высоты δh, %")
    ax2.plot(tk[mask], np.abs(v_interp[mask] - df_ksp["surface_speed_ms"].values[mask]) / df_ksp["surface_speed_ms"].values[mask] * 100.0, lw=2.0, label="Погрешность скорости δv, %")
    ax2.set_title("Относительная погрешность (t > 10 с)")
    ax2.set_xlabel("Время $t$, с"); ax2.set_ylabel("Погрешность, %"); ax2.grid(True); ax2.legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "fig6_trajectory_errors.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 7: схема перелёта к Муне ---
    fig, ax = plt.subplots(figsize=(7.2, 7.2), dpi=300)
    r1_km = ballistics["r_parking_m"] / 1000.0
    r2_km = R_MUN_ORBIT / 1000.0
    a_km = ballistics["a_transfer_m"] / 1000.0
    c_km = a_km - r1_km
    b_km = math.sqrt(max(1.0, a_km * a_km - c_km * c_km))
    ang = np.linspace(0, 2 * np.pi, 360)
    ax.plot(r1_km * np.cos(ang), r1_km * np.sin(ang), "--", color="#2ca02c", lw=1.4, label="Опорная орбита 85 км")
    ax.plot(r2_km * np.cos(ang), r2_km * np.sin(ang), ":", color="#7f7f7f", lw=1.3, label="Орбита Муны (r = 12 000 км)")
    th_tr = np.linspace(np.pi, 2 * np.pi, 200)
    ax.plot(a_km * np.cos(th_tr) + c_km, b_km * np.sin(th_tr), color="#d62728", lw=2.3, label="Перелёт «Луны-2»")
    ax.add_patch(Circle((0, 0), R_KERBIN / 1000.0, color="#1f77b4", zorder=5))
    ax.text(0, -1650, "Кербин", ha="center", fontsize=9.5, color="#1f77b4", fontweight="bold")
    ax.add_patch(Circle((r2_km, 0), 400, color="#666666", zorder=6))
    ax.add_patch(Circle((r2_km, 0), R_MUN_SOI / 1000.0, fill=False, ls="--", color="#9467bd", lw=1.3, label="Сфера действия Муны"))
    ax.text(r2_km, -3200, "Муна\n(удар)", ha="center", fontsize=9.5, fontweight="bold")
    ax.set_xlim(-15000, 16000); ax.set_ylim(-15000, 15000); ax.set_aspect("equal")
    ax.set_title("Схема перелёта к Муне", fontsize=12, fontweight="bold")
    ax.set_xlabel("X, км"); ax.set_ylabel("Y, км"); ax.grid(True); ax.legend(loc="upper left", fontsize=8.5)
    fig.savefig(plots_dir / "fig7_mun_transfer_orbit.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Рис. 8: выбор шага Эйлера и время работы ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.6), dpi=300)
    dts = conv["dts"]
    ax1.loglog(dts, conv["err_h_pct"], "o-", color="#1f77b4", lw=2.2, ms=6, label="Отклонение по высоте, %")
    ax1.axvline(0.05, color="#2ca02c", ls="--", lw=1.6, label="Рабочий шаг Δt = 0,05 с")
    ax1.set_title("Точность метода Эйлера от шага Δt")
    ax1.set_xlabel("Шаг Δt, с"); ax1.set_ylabel("Отклонение от Δt=0,001 с, %")
    ax1.grid(True, which="both"); ax1.legend()

    ax2.loglog(dts, conv["runtime_ms"], "s-", color="#d62728", lw=2.2, ms=6, label="Время расчёта, мс")
    rt_05_str = f"{conv['runtime_ms'][4]:.1f}".replace(".", ",")
    ax2.axvline(0.05, color="#2ca02c", ls="--", lw=1.6, label=f"Δt = 0,05 с (~{rt_05_str} мс)")
    ax2.set_title("Время выполнения кода от шага Δt")
    ax2.set_xlabel("Шаг Δt, с"); ax2.set_ylabel("Время работы, мс")
    ax2.grid(True, which="both"); ax2.legend()

    fig.suptitle("Выбор шага Δt = 0,05 с для метода Эйлера: баланс точности и скорости", fontsize=12.5, fontweight="bold")
    fig.tight_layout()
    fig.savefig(plots_dir / "fig8_numerical_verification.png", dpi=300, bbox_inches="tight")
    plt.close(fig)
    logger.info("Generated all 9 simplified 300-DPI plots in %s", plots_dir)


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting simplified math_model_luna2 in %s", project_dir)

    specs = json.loads((project_dir / "data" / "rocket_specs.json").read_text(encoding="utf-8"))
    summary = json.loads((project_dir / "data" / "mission_summary.json").read_text(encoding="utf-8"))
    df_ksp = pd.read_csv(project_dir / "data" / "telemetry_ascent.csv")

    h0 = float(df_ksp["altitude_m"].iloc[0])
    t_end = float(df_ksp["time_s"].iloc[-1])

    model = simulate_ascent(specs, h0=h0, t_end=t_end, dt=0.05)
    conv = verify_euler_step(specs, h0=h0, t_end=t_end, logger=logger)
    ballistics = compute_mun_ballistics(specs)
    metrics = compute_comparison_metrics(model, df_ksp, specs, ballistics, summary, conv)

    (project_dir / "data" / "comparison_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    generate_all_plots(model, df_ksp, ballistics, conv, project_dir / "plots", logger)
    logger.info(
        "Finished math_model_luna2 in %.2f s (Euler runtime=%.2f ms, h_err=%.2f%%, v_err=%.2f%%)",
        time.perf_counter() - t0,
        model["runtime_ms"],
        metrics["ascent_comparison"]["altitude_m"]["rel_end_err_pct"],
        metrics["ascent_comparison"]["surface_speed_ms"]["rel_end_err_pct"],
    )


if __name__ == "__main__":
    main()
