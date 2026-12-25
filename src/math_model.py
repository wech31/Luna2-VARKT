"""Физико-математическая модель выведения и перелёта «Луна-2» (ИСО, Эйлер)."""

import json
import logging
import math
import pathlib
import statistics
import time

import numpy as np
import pandas as pd

R_K, H0, MU_K = 600_000.0, 78.5, 3.5316e12
T_ROT = 21549.425
OMEGA_K = 2.0 * math.pi / T_ROT
P0, RHO0, H_SCALE, H_ATMO_MAX = 101_325.0, 1.225, 5_600.0, 70_000.0
G0, CD, S_AREA = 9.80665, 0.50, math.pi * (2.5 ** 2) / 4.0

M0, F1_VAC, F1_SL, ISP1, M1_FUEL, M1_DRY = 35_140.0, 650_000.0, 568_750.0, 320.0, 16_000.0, 5_160.0
T_PAUSE, F2_VAC, F2_SL, ISP2, M2_FUEL = 0.5, 250_000.0, 64_285.71428571428, 350.0, 8_000.0
MDOT1 = F1_VAC / (ISP1 * G0)
T1_BURN = M1_FUEL / MDOT1
T2_START = T1_BURN + T_PAUSE
MDOT2 = F2_VAC / (ISP2 * G0)

R_MUN_ORB, MU_MUN, R_MUN, R_SOI_MUN = 12_000_000.0, 6.5138398e10, 200_000.0, 2_429_559.1


def atmo(h: float) -> tuple[float, float]:
    """Барометрическая модель атмосферы Кербина с границей 70 км."""
    if h >= H_ATMO_MAX:
        return 0.0, 0.0
    k = math.exp(-max(0.0, h) / H_SCALE)
    return P0 * k, RHO0 * k


def pitch_rad(h: float) -> float:
    """Программный угол тангажа theta(h) к местному горизонту (рад)."""
    if h <= 500.0:
        deg = 90.0
    elif h >= 48_000.0:
        deg = 0.0
    else:
        deg = 90.0 * (1.0 - ((h - 500.0) / 47_500.0) ** 0.85)
    return math.radians(deg)


def apoapsis_alt(x: float, y: float, vx: float, vy: float) -> float:
    """Высота кеплерова апоцентра из интеграла энергии и момента импульса."""
    r = math.hypot(x, y)
    energy = 0.5 * (vx * vx + vy * vy) - MU_K / r
    if energy >= 0.0:
        return 1e9
    a = -MU_K / (2.0 * energy)
    ang_mom = abs(x * vy - y * vx)
    e = math.sqrt(max(0.0, 1.0 + 2.0 * energy * ang_mom * ang_mom / (MU_K * MU_K)))
    return a * (1.0 + e) - R_K


def simulate_ascent(
    dt: float = 0.05, t_limit: float | None = None, stop_at_meco: bool = True, record: bool = True
) -> dict:
    """Интегрирование активного участка в декартовой ИСО явным методом Эйлера."""
    t, x, y, vx, vy, m = 0.0, 0.0, R_K + H0, OMEGA_K * (R_K + H0), 0.0, M0
    dropped, steps = False, 0
    hist = {k: [] for k in ("t", "h", "v_surf", "v_orb", "m", "thrust", "drag", "apoapsis")}

    while True:
        r = math.hypot(x, y)
        h = r - R_K
        p, rho = atmo(h)
        er_x, er_y = x / r, y / r
        et_x, et_y = y / r, -x / r

        if t < T1_BURN - 1e-12:
            f_vac, f_sl, mdot = F1_VAC, F1_SL, MDOT1
        elif t < T2_START - 1e-12 or m <= M0 - M1_FUEL - M1_DRY - M2_FUEL + 1e-6:
            f_vac, f_sl, mdot = 0.0, 0.0, 0.0
        else:
            f_vac, f_sl, mdot = F2_VAC, F2_SL, MDOT2

        f_thrust = f_vac - (f_vac - f_sl) * (p / P0) if f_vac > 0.0 else 0.0
        th = pitch_rad(h)
        ft_x = f_thrust * (math.sin(th) * er_x + math.cos(th) * et_x)
        ft_y = f_thrust * (math.sin(th) * er_y + math.cos(th) * et_y)

        v_rel_x, v_rel_y = vx - OMEGA_K * y, vy + OMEGA_K * x
        v_rel = math.hypot(v_rel_x, v_rel_y)
        f_drag = 0.5 * CD * rho * S_AREA * v_rel * v_rel
        fd_x = -f_drag * v_rel_x / v_rel if v_rel > 1e-6 else 0.0
        fd_y = -f_drag * v_rel_y / v_rel if v_rel > 1e-6 else 0.0

        fg_coef = -m * MU_K / (r ** 3)
        fg_x, fg_y = fg_coef * x, fg_coef * y
        h_ap = apoapsis_alt(x, y, vx, vy)

        if record:
            for k, val in zip(hist, (t, h, v_rel, math.hypot(vx, vy), m, f_thrust, f_drag, h_ap)):
                hist[k].append(val)

        if t_limit is not None and t >= t_limit - 1e-12:
            break
        if stop_at_meco and h_ap >= 85_000.0:
            break
        if t >= 200.0:
            break

        next_ev = min([ev for ev in (T1_BURN, T2_START, t_limit) if ev is not None and ev > t + 1e-12], default=200.0)
        step = min(dt, next_ev - t)
        x += vx * step
        y += vy * step
        vx += ((ft_x + fd_x + fg_x) / m) * step
        vy += ((ft_y + fd_y + fg_y) / m) * step
        m -= mdot * step
        t += step
        steps += 1
        if not dropped and t >= T2_START - 1e-12:
            m -= M1_DRY
            dropped = True

    r = math.hypot(x, y)
    v_surf_end = math.hypot(vx - OMEGA_K * y, vy + OMEGA_K * x)
    res = {
        "t_end": t, "h_end": r - R_K, "v_surf_end": v_surf_end,
        "v_orb_end": math.hypot(vx, vy), "m_end": m,
        "apoapsis_end": apoapsis_alt(x, y, vx, vy), "steps": steps,
    }
    if record:
        res.update({k: np.array(v, dtype=float) for k, v in hist.items()})
    return res


def verify_euler() -> dict:
    """Сходимость метода Эйлера на участке 1-й ступени (0..t1_burn), эталон dt = 0.001 с."""
    dts = [0.50, 0.20, 0.10, 0.05, 0.01, 0.001]
    ref = simulate_ascent(dt=0.001, t_limit=T1_BURN, stop_at_meco=False, record=False)
    h_ref, v_ref = ref["h_end"], ref["v_surf_end"]
    rows = []
    for dt in dts:
        times_ms = []
        last = None
        for _ in range(7):
            t0 = time.perf_counter()
            last = simulate_ascent(dt=dt, t_limit=T1_BURN, stop_at_meco=False, record=False)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
        err_h = abs(last["h_end"] - h_ref)
        rows.append({
            "dt_s": dt, "steps": last["steps"], "runtime_ms": round(statistics.median(times_ms), 3),
            "err_h_m": round(err_h, 3), "err_h_pct": round(err_h / h_ref * 100.0, 4),
            "err_v_ms": round(abs(last["v_surf_end"] - v_ref), 4),
        })
    return {"t_check_s": round(T1_BURN, 3), "ref_h_m": round(h_ref, 3), "ref_v_ms": round(v_ref, 3), "rows": rows}


def compute_mun_ballistics(summary: dict) -> dict:
    """Баллистика гомановского перелёта к Муне (patched conics) и сравнение с KSP."""
    po = summary["events"]["parking_orbit"]
    h_park = 0.5 * (po["apoapsis_m"] + po["periapsis_m"])
    r1 = R_K + h_park
    a_tr = 0.5 * (r1 + R_MUN_ORB)
    v_orb = math.sqrt(MU_K / r1)
    v_tli = math.sqrt(MU_K * (2.0 / r1 - 1.0 / a_tr))
    dv_tli = v_tli - v_orb
    t_half_h = math.pi * math.sqrt((a_tr ** 3) / MU_K) / 3600.0
    dm3 = 3090.0 * (1.0 - math.exp(-dv_tli / (345.0 * G0)))

    v_mun = math.sqrt(MU_K / R_MUN_ORB)
    v_sc_mun = math.sqrt(MU_K * (2.0 / R_MUN_ORB - 1.0 / a_tr))
    v_inf_ideal = abs(v_mun - v_sc_mun)
    v_imp_ideal = math.sqrt(v_inf_ideal ** 2 + 2.0 * MU_MUN / R_MUN)
    v_inf_ksp = float(summary["events"]["mun_impact"]["v_inf_measured_ms"])
    v_imp_from_soi = math.sqrt(v_inf_ksp ** 2 + 2.0 * MU_MUN / R_MUN)

    return {
        "parking_alt_m": round(h_park, 2), "r_parking_m": round(r1, 2), "a_transfer_m": round(a_tr, 2),
        "v_orb_ms": round(v_orb, 2), "v_tli_ms": round(v_tli, 2), "dv_tli_ms": round(dv_tli, 2),
        "t_half_hours": round(t_half_h, 2), "stage3_fuel_kg": round(dm3, 2),
        "v_inf_ideal_ms": round(v_inf_ideal, 2), "v_impact_ideal_ms": round(v_imp_ideal, 2),
        "v_inf_ksp_ms": round(v_inf_ksp, 2), "v_impact_from_soi_ms": round(v_imp_from_soi, 2),
    }


def compare_with_ksp(sim: dict, df_ksp: pd.DataFrame, summary: dict) -> dict:
    """Сравнение с KSP на MECO и на общем временном интервале t <= t_meco_mod."""
    meco = summary["events"]["meco"]
    meco_cmp = {}
    for name, m_val, k_val in [
        ("time_s", sim["t_end"], meco["time_s"]),
        ("altitude_m", sim["h_end"], meco["altitude_m"]),
        ("surface_speed_ms", sim["v_surf_end"], meco["surface_speed_ms"]),
        ("orbital_speed_ms", sim["v_orb_end"], meco["orbital_speed_ms"]),
        ("mass_kg", sim["m_end"], meco["mass_kg"]),
    ]:
        meco_cmp[name] = {"model": round(m_val, 2), "ksp": round(k_val, 2), "rel_err_pct": round(abs(m_val - k_val) / k_val * 100.0, 2)}

    tk = df_ksp["time_s"].to_numpy()
    mask = tk <= min(float(sim["t"][-1]), float(tk[-1]))
    tc = tk[mask]
    pt_err = {}
    for col, arr in [("altitude_m", sim["h"]), ("surface_speed_ms", sim["v_surf"]), ("mass_kg", sim["m"])]:
        m_i = np.interp(tc, sim["t"], arr)
        k_i = df_ksp.loc[mask, col].to_numpy()
        rel = np.abs(m_i - k_i) / np.maximum(np.abs(k_i), 1.0) * 100.0
        pt_err[col] = {"mean_pct": round(float(np.mean(rel)), 2), "max_pct": round(float(np.max(rel)), 2)}
    return {"meco": meco_cmp, "pointwise_common": pt_err, "t_common_end_s": round(float(tc[-1]), 2)}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s")
    log = logging.getLogger("math_model")
    proj = pathlib.Path(__file__).resolve().parent.parent
    summary = json.loads((proj / "data" / "mission_summary.json").read_text(encoding="utf-8"))
    df_ksp = pd.read_csv(proj / "data" / "telemetry_ascent.csv")

    sim = simulate_ascent(dt=0.05, stop_at_meco=True, record=True)
    conv = verify_euler()
    bal = compute_mun_ballistics(summary)
    cmp_res = compare_with_ksp(sim, df_ksp, summary)
    metrics = {
        "model_meco_steps": sim["steps"],
        "max_drag_model_kn": round(float(np.max(sim["drag"])) / 1000.0, 2),
        "max_drag_ksp_kn": round(float(df_ksp["drag_n"].max()) / 1000.0, 2),
        "ascent": cmp_res,
        "euler_convergence": conv,
        "ballistics": bal,
    }
    out_path = proj / "data" / "metrics.json"
    out_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Saved %s\n%s", out_path, json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
