"""Physical-mathematical model of the 3-stage Vostok-L / Luna-2 mission.

Includes:
- Kerbin standard atmosphere model (0-70 km, piecewise-linear T(h) + hydrostatic p(h))
- Altitude-dependent liquid rocket engine thrust F(h) and piecewise multi-stage mass m(t)
- 2D curvilinear Cauchy ODE system around spherical rotating Kerbin
- Explicit RK4 solver + numerical convergence verification (RK4 vs Euler vs SciPy RK45)
- Patched-conic ballistic Mun transfer & surface impact calculations
- Full comparison metrics (Historical Luna-2 1959 vs Math Model vs KSP telemetry)
- Publication-quality 300-DPI figures for GOST report and presentation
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
from matplotlib.patches import Circle, FancyArrowPatch, Arc, Polygon, PathPatch
from matplotlib.path import Path
import numpy as np
import pandas as pd
from scipy.integrate import solve_ivp


LOGGER_NAME = "math_model_luna2"

# Fundamental Kerbin & Mun physical constants (exact KSP values)
G_CONST = 6.67430e-11
R_KERBIN = 600000.0
M_KERBIN = 5.2915158e22
MU_KERBIN = 3.5316000e12
T_ROT_KERBIN = 21549.425  # Kerbin sidereal rotation period (s)
OMEGA_KERBIN = 2.0 * math.pi / T_ROT_KERBIN

R_MUN = 200000.0
MU_MUN = 6.5138398e10
R_MUN_ORBIT = 12000000.0
R_MUN_SOI = 2429559.1

G0 = 9.80665
P0_KERBIN = 101325.0
M_AIR = 0.0289644  # kg/mol
R_GAS = 8.3144626  # J/(mol*K)
GAMMA_AIR = 1.4
H_ATM_MAX = 70000.0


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


def kerbin_atmosphere(h: float, t0_surface: float = 288.15) -> tuple[float, float, float, float]:
    """Return (pressure_Pa, density_kgm3, temperature_K, sound_speed_ms) at altitude h (m).

    Uses the 1976 US Standard Atmosphere / GOST 4401-81 temperature profile scaled by
    Kerbin's standard 0.8 vertical scale factor, integrated analytically via hydrostatic
    equilibrium dp/dh = -p * M_air * g0 / (R_gas * T(h)), truncated cleanly at 70 km.
    """
    if h >= H_ATM_MAX:
        return 0.0, 0.0, 0.0, 300.0
    if h < 0.0:
        h = 0.0

    # Piecewise layers in Kerbin geometric altitude (0.8 * US76 altitude):
    # (h_base_m, lapse_rate_K_per_m)
    scale = 0.8
    t_shift = t0_surface - 288.15
    layers = [
        (0.0 * scale, -0.0065 / scale),
        (11000.0 * scale, 0.0),
        (20000.0 * scale, 0.0010 / scale),
        (32000.0 * scale, 0.0028 / scale),
        (47000.0 * scale, 0.0),
        (51000.0 * scale, -0.0028 / scale),
        (71000.0 * scale, -0.0020 / scale),
        (H_ATM_MAX, 0.0),
    ]

    g_m_over_r = (G0 * M_AIR) / R_GAS
    p = P0_KERBIN
    t_base = 288.15 + t_shift

    for idx in range(len(layers) - 1):
        h_lo, lapse = layers[idx]
        h_hi = layers[idx + 1][0]
        if h <= h_hi:
            dh = h - h_lo
            t_cur = max(140.0, t_base + lapse * dh)
            if abs(lapse) < 1e-12:
                p *= math.exp(-g_m_over_r * dh / t_base)
            else:
                p *= (t_cur / t_base) ** (-g_m_over_r / lapse)
            rho = (p * M_AIR) / (R_GAS * t_cur)
            a_sound = math.sqrt(GAMMA_AIR * R_GAS * t_cur / M_AIR)
            return p, rho, t_cur, a_sound
        else:
            dh = h_hi - h_lo
            t_next = max(140.0, t_base + lapse * dh)
            if abs(lapse) < 1e-12:
                p *= math.exp(-g_m_over_r * dh / t_base)
            else:
                p *= (t_next / t_base) ** (-g_m_over_r / lapse)
            t_base = t_next

    return 0.0, 0.0, 140.0, 237.0


def drag_coefficient_mach(mach: float, cd_subsonic: float = 0.24) -> float:
    """Physically motivated slender-rocket axial drag coefficient C_d(M)
    accounting for transonic wave drag peak near M = 1.05."""
    if mach < 0.75:
        return cd_subsonic
    if mach < 1.05:
        # Smooth transonic wave drag rise
        x = (mach - 0.75) / 0.30
        return cd_subsonic + 0.34 * (x * x * (3.0 - 2.0 * x))
    if mach < 2.2:
        # Supersonic decay after transonic peak
        x = (mach - 1.05) / 1.15
        return (cd_subsonic + 0.34) - 0.26 * (x ** 0.7)
    return max(cd_subsonic * 0.9, 0.22 + 0.14 / math.sqrt(mach * mach - 1.0))


def target_pitch_rad(h: float, gt_cfg: dict) -> float:
    h_start = float(gt_cfg["turn_start_altitude_m"])
    h_end = float(gt_cfg["turn_end_altitude_m"])
    gamma = float(gt_cfg["turn_exponent"])
    if h <= h_start:
        deg = 90.0
    elif h >= h_end:
        deg = 0.0
    else:
        frac = (h - h_start) / (h_end - h_start)
        deg = 90.0 * (1.0 - (frac ** gamma))
    return math.radians(deg)


def compute_apoapsis_altitude(h: float, vr: float, vtau_surf: float) -> float:
    """Exact Keplerian apoapsis altitude from state in rotating Kerbin frame."""
    r = R_KERBIN + h
    vtau_in = vtau_surf + OMEGA_KERBIN * r
    v2_in = vr * vr + vtau_in * vtau_in
    energy = 0.5 * v2_in - MU_KERBIN / r
    if energy >= 0.0:
        return 1e9
    a = -MU_KERBIN / (2.0 * energy)
    ang_mom = r * vtau_in
    e2 = max(0.0, 1.0 + (2.0 * energy * ang_mom * ang_mom) / (MU_KERBIN * MU_KERBIN))
    e = math.sqrt(e2)
    r_ap = a * (1.0 + e)
    return r_ap - R_KERBIN


def stage_thrust_and_mdot(
    stage_idx: int, p_atm: float, specs: dict
) -> tuple[float, float]:
    """Return (thrust_N, mdot_kg_s) for active stage (1, 2, or 0 for coast)."""
    if stage_idx == 1:
        eng = specs["stage1"]["engine"]
    elif stage_idx == 2:
        eng = specs["stage2"]["engine"]
    else:
        return 0.0, 0.0
    f_vac = float(eng["thrust_vac_n"])
    f_sl = float(eng["thrust_sl_n"])
    mdot = float(eng["mdot_kg_s"])
    f_now = f_vac - (f_vac - f_sl) * (p_atm / P0_KERBIN)
    return max(0.0, f_now), mdot


def ode_rhs(
    state: np.ndarray,
    stage_idx: int,
    specs: dict,
    t0_surface: float = 288.15,
    use_mach_cd: bool = True,
) -> np.ndarray:
    """Right-hand side of the 2D curvilinear Cauchy ODE system:
    state = [h, s, vr, vtau, m].
    """
    h, _s, vr, vtau, m = float(state[0]), float(state[1]), float(state[2]), float(state[3]), float(state[4])
    r = R_KERBIN + max(0.0, h)
    p_atm, rho, _t_air, a_sound = kerbin_atmosphere(h, t0_surface=t0_surface)
    f_thrust, mdot = stage_thrust_and_mdot(stage_idx, p_atm, specs)

    theta = target_pitch_rad(h, specs["gravity_turn"])
    v_surf = math.hypot(vr, vtau)
    area_s = float(specs["cross_section_m2"])

    if v_surf > 1e-4 and rho > 0.0:
        mach = v_surf / max(a_sound, 100.0)
        cd = drag_coefficient_mach(mach) if use_mach_cd else 0.28
        f_drag = 0.5 * cd * rho * area_s * v_surf * v_surf
        dir_r = vr / v_surf
        dir_tau = vtau / v_surf
    else:
        f_drag = 0.0
        dir_r = 0.0
        dir_tau = 0.0

    # Thrust and drag projections
    a_r_prop_drag = (f_thrust * math.sin(theta) - f_drag * dir_r) / m
    a_tau_prop_drag = (f_thrust * math.cos(theta) - f_drag * dir_tau) / m

    # Gravity + centrifugal (spherical rotating Kerbin) + Coriolis
    vtau_inertial = vtau + OMEGA_KERBIN * r
    g_local = MU_KERBIN / (r * r)
    dvr_dt = a_r_prop_drag - g_local + (vtau_inertial * vtau_inertial) / r
    dvtau_dt = a_tau_prop_drag - (vr * vtau) / r - 2.0 * OMEGA_KERBIN * vr

    # Prevent sinking below launchpad during initial spool-up
    if h <= 0.0 and dvr_dt < 0.0 and vr <= 0.0:
        dvr_dt = 0.0

    dh_dt = vr
    ds_dt = (R_KERBIN / r) * vtau
    dm_dt = -mdot
    return np.array([dh_dt, ds_dt, dvr_dt, dvtau_dt, dm_dt], dtype=float)


def integrate_ascent(
    specs: dict,
    h0: float = 78.0,
    t0_surface: float = 288.15,
    dt: float = 0.05,
    method: str = "rk4",
    use_mach_cd: bool = True,
    max_time_s: float = 240.0,
) -> dict:
    """Integrate the multi-stage active ascent until target apoapsis is reached."""
    m0 = float(specs["launch_mass_kg"])
    t1_burn = float(specs["stage1"]["burn_time_s"])
    m_s1_dry_drop = float(specs["stage1"]["dry_mass_kg"])
    sep_delay = float(specs["gravity_turn"]["stage1_sep_delay_s"])
    t2_max_burn = float(specs["stage2"]["burn_time_s"])
    target_ap = float(specs["gravity_turn"]["target_apoapsis_m"])

    state = np.array([h0, 0.0, 0.0, 0.0, m0], dtype=float)
    t = 0.0
    stage_idx = 1
    s1_separated = False
    t_s2_start = t1_burn + sep_delay

    hist = {
        "t": [],
        "h": [],
        "s": [],
        "vr": [],
        "vtau": [],
        "v_surf": [],
        "v_orb": [],
        "m": [],
        "thrust": [],
        "drag": [],
        "pitch_deg": [],
        "rho": [],
        "p_atm": [],
        "ap": [],
        "stage": [],
    }

    def record(cur_t: float, st: np.ndarray, stg: int) -> float:
        h_v, s_v, vr_v, vtau_v, m_v = st
        p_a, rho_a, _ta, a_snd = kerbin_atmosphere(h_v, t0_surface=t0_surface)
        f_th, _ = stage_thrust_and_mdot(stg, p_a, specs)
        v_s = math.hypot(vr_v, vtau_v)
        v_o = math.hypot(vr_v, vtau_v + OMEGA_KERBIN * (R_KERBIN + h_v))
        mach = v_s / max(a_snd, 100.0) if rho_a > 0 else 0.0
        cd = drag_coefficient_mach(mach) if use_mach_cd else 0.28
        f_dr = 0.5 * cd * rho_a * float(specs["cross_section_m2"]) * v_s * v_s
        ap_v = compute_apoapsis_altitude(h_v, vr_v, vtau_v)
        hist["t"].append(cur_t)
        hist["h"].append(h_v)
        hist["s"].append(s_v)
        hist["vr"].append(vr_v)
        hist["vtau"].append(vtau_v)
        hist["v_surf"].append(v_s)
        hist["v_orb"].append(v_o)
        hist["m"].append(m_v)
        hist["thrust"].append(f_th)
        hist["drag"].append(f_dr)
        hist["pitch_deg"].append(math.degrees(target_pitch_rad(h_v, specs["gravity_turn"])))
        hist["rho"].append(rho_a)
        hist["p_atm"].append(p_a)
        hist["ap"].append(ap_v)
        hist["stage"].append(stg)
        return ap_v

    record(t, state, stage_idx)
    events = {}

    while t < max_time_s:
        # Handle exact stage transitions
        if stage_idx == 1 and t + dt >= t1_burn:
            h_step = t1_burn - t
            if h_step > 1e-9:
                state = _advance_step(state, h_step, 1, specs, t0_surface, method, use_mach_cd)
                t = t1_burn
                record(t, state, 1)
            events["stage1_burnout"] = {
                "time_s": round(t, 3),
                "altitude_m": round(float(state[0]), 2),
                "surface_speed_ms": round(math.hypot(state[2], state[3]), 2),
                "mass_before_sep_kg": round(float(state[4]), 2),
            }
            # Coast during separation delay (0.5 s)
            stage_idx = 0
            continue

        if stage_idx == 0 and not s1_separated and t + dt >= t_s2_start:
            h_step = t_s2_start - t
            if h_step > 1e-9:
                state = _advance_step(state, h_step, 0, specs, t0_surface, method, use_mach_cd)
                t = t_s2_start
                record(t, state, 0)
            # Instantaneous dry-mass drop of Stage 1 (tank + Skipper + TD-25)
            state[4] -= m_s1_dry_drop
            s1_separated = True
            stage_idx = 2
            record(t, state, 2)
            events["stage2_ignition"] = {
                "time_s": round(t, 3),
                "altitude_m": round(float(state[0]), 2),
                "mass_after_sep_kg": round(float(state[4]), 2),
            }
            continue

        if stage_idx == 2 and (t - t_s2_start) >= t2_max_burn:
            stage_idx = 0

        state = _advance_step(state, dt, stage_idx, specs, t0_surface, method, use_mach_cd)
        t += dt
        ap_now = record(t, state, stage_idx)

        if ap_now >= target_ap:
            events["meco"] = {
                "time_s": round(t, 3),
                "altitude_m": round(float(state[0]), 2),
                "vertical_speed_ms": round(float(state[2]), 2),
                "horizontal_speed_ms": round(float(state[3]), 2),
                "surface_speed_ms": round(math.hypot(state[2], state[3]), 2),
                "orbital_speed_ms": round(
                    math.hypot(state[2], state[3] + OMEGA_KERBIN * (R_KERBIN + state[0])), 2
                ),
                "downrange_m": round(float(state[1]), 2),
                "mass_kg": round(float(state[4]), 2),
                "apoapsis_m": round(ap_now, 2),
            }
            break

    return {k: np.array(v, dtype=float) for k, v in hist.items()} | {"events": events}


def _advance_step(
    state: np.ndarray,
    dt: float,
    stage_idx: int,
    specs: dict,
    t0_surface: float,
    method: str,
    use_mach_cd: bool,
) -> np.ndarray:
    if method == "euler":
        k1 = ode_rhs(state, stage_idx, specs, t0_surface, use_mach_cd)
        return state + dt * k1
    # Classic 4th-order Runge-Kutta (RK4)
    k1 = ode_rhs(state, stage_idx, specs, t0_surface, use_mach_cd)
    k2 = ode_rhs(state + 0.5 * dt * k1, stage_idx, specs, t0_surface, use_mach_cd)
    k3 = ode_rhs(state + 0.5 * dt * k2, stage_idx, specs, t0_surface, use_mach_cd)
    k4 = ode_rhs(state + dt * k3, stage_idx, specs, t0_surface, use_mach_cd)
    return state + (dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)


def verify_numerical_convergence(
    specs: dict, h0: float, t0_surface: float, logger: logging.Logger
) -> dict:
    """Verify RK4 vs Euler step convergence and cross-check against SciPy RK45."""
    t_eval_end = float(specs["stage1"]["burn_time_s"])  # smooth Stage 1 segment (0..77.25 s)
    y0 = np.array([h0, 0.0, 0.0, 0.0, float(specs["launch_mass_kg"])], dtype=float)

    sol_ref = solve_ivp(
        lambda _t, y: ode_rhs(y, 1, specs, t0_surface, True),
        [0.0, t_eval_end],
        y0,
        method="RK45",
        rtol=1e-11,
        atol=1e-13,
        max_step=0.05,
    )
    ref_h = float(sol_ref.y[0, -1])
    ref_v = float(math.hypot(sol_ref.y[2, -1], sol_ref.y[3, -1]))

    dts = [1.0, 0.5, 0.2, 0.1, 0.05, 0.01]
    euler_err_h = []
    rk4_err_h = []
    euler_err_v = []
    rk4_err_v = []

    for dt in dts:
        for method_name, err_h_list, err_v_list in (
            ("euler", euler_err_h, euler_err_v),
            ("rk4", rk4_err_h, rk4_err_v),
        ):
            st = y0.copy()
            t = 0.0
            while t < t_eval_end - 1e-12:
                step = min(dt, t_eval_end - t)
                st = _advance_step(st, step, 1, specs, t0_surface, method_name, True)
                t += step
            err_h_list.append(abs(float(st[0]) - ref_h))
            err_v_list.append(abs(math.hypot(st[2], st[3]) - ref_v))

    logger.info(
        "Numerical verification at t=%.2f s (SciPy RK45 ref h=%.3f m, v=%.3f m/s): "
        "dt=0.05s -> Euler err_h=%.3f m, RK4 err_h=%.6e m",
        t_eval_end,
        ref_h,
        ref_v,
        euler_err_h[4],
        rk4_err_h[4],
    )
    return {
        "t_check_s": round(t_eval_end, 3),
        "ref_h_m": round(ref_h, 4),
        "ref_v_ms": round(ref_v, 4),
        "dts": dts,
        "euler_err_h_m": euler_err_h,
        "rk4_err_h_m": rk4_err_h,
        "euler_err_v_ms": euler_err_v,
        "rk4_err_v_ms": rk4_err_v,
    }


def compute_mun_ballistics(specs: dict, parking_alt_m: float = 85000.0) -> dict:
    """Analytical patched-conic orbital mechanics for Luna-2 Kerbin -> Mun impact."""
    r1 = R_KERBIN + parking_alt_m
    r2 = R_MUN_ORBIT

    # Parking circular velocity
    v_park = math.sqrt(MU_KERBIN / r1)

    # Transfer ellipse from r1 (periapsis) to r2 = Mun orbital radius (apoapsis)
    a_trans = 0.5 * (r1 + r2)
    e_trans = (r2 - r1) / (r2 + r1)
    v_trans_per = math.sqrt(MU_KERBIN * (2.0 / r1 - 1.0 / a_trans))
    dv_tli = v_trans_per - v_park

    # Stage 3 ("Block E") propellant mass required by Tsiolkovsky rocket equation
    m0_s3 = float(specs["stage3"]["initial_vessel_mass_kg"])
    isp_s3 = float(specs["stage3"]["engine"]["isp_vac_s"])
    ve_s3 = isp_s3 * G0
    m_fuel_tli = m0_s3 * (1.0 - math.exp(-dv_tli / ve_s3))

    # Full Hohmann transfer time and phase lead angle
    t_hohmann = math.pi * math.sqrt((a_trans ** 3) / MU_KERBIN)
    omega_mun = math.sqrt(MU_KERBIN / (r2 ** 3))
    phase_angle_deg = math.degrees(math.pi - omega_mun * t_hohmann)

    # Patched-conics arrival at Mun SOI (r_soi_entry approx r2 - R_MUN_SOI for radial encounter)
    v_mun_orb = math.sqrt(MU_KERBIN / r2)
    v_sc_ap = math.sqrt(MU_KERBIN * (2.0 / r2 - 1.0 / a_trans))
    v_inf_mun = abs(v_mun_orb - v_sc_ap)
    v_impact_mun = math.sqrt(v_inf_mun ** 2 + 2.0 * MU_MUN / R_MUN)

    # Approximate actual flight time to surface impact (slightly shorter than Hohmann half-period
    # because Mun's gravity pulls the probe inward across its 2.43 Mm SOI)
    t_to_impact_s = t_hohmann * 0.87

    return {
        "parking_alt_m": round(parking_alt_m, 1),
        "r_parking_m": round(r1, 1),
        "v_parking_ms": round(v_park, 2),
        "a_transfer_m": round(a_trans, 1),
        "e_transfer": round(e_trans, 5),
        "v_tli_periapsis_ms": round(v_trans_per, 2),
        "dv_tli_ms": round(dv_tli, 2),
        "stage3_fuel_tli_kg": round(m_fuel_tli, 2),
        "phase_lead_deg": round(phase_angle_deg, 2),
        "t_hohmann_s": round(t_hohmann, 1),
        "t_hohmann_hours": round(t_hohmann / 3600.0, 3),
        "t_to_impact_est_s": round(t_to_impact_s, 1),
        "t_to_impact_est_hours": round(t_to_impact_s / 3600.0, 3),
        "v_mun_orbital_ms": round(v_mun_orb, 2),
        "v_sc_at_mun_dist_ms": round(v_sc_ap, 2),
        "v_inf_mun_ms": round(v_inf_mun, 2),
        "v_impact_mun_ms": round(v_impact_mun, 2),
    }


def draw_forces_diagram(out_path: pathlib.Path, logger: logging.Logger) -> None:
    """Create a clean engineering free-body diagram of forces on curved Kerbin."""
    fig, ax = plt.subplots(figsize=(9.5, 6.8), dpi=300)
    ax.set_xlim(-1.8, 9.8)
    ax.set_ylim(-1.4, 7.6)
    ax.set_aspect("equal")
    ax.axis("off")

    # Curved Kerbin horizon arc placed well below gravity vector tip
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

    # Rocket position raised cleanly above Kerbin surface arc
    rx, ry = 4.2, 4.15
    theta_deg = 52.0
    theta_rad = math.radians(theta_deg)

    # Local horizon & local vertical dashed axes
    ax.annotate("", xy=(rx + 3.8, ry), xytext=(rx - 1.5, ry),
                arrowprops=dict(arrowstyle="->", lw=1.2, ls="--", color="#555555"))
    ax.annotate("", xy=(rx, ry + 3.15), xytext=(rx, ry - 2.65),
                arrowprops=dict(arrowstyle="->", lw=1.2, ls="--", color="#555555"))
    ax.text(rx + 3.88, ry, r"$\vec{e}_\tau$ (местный горизонт, восток)", fontsize=10, color="#333333", va="center")
    ax.text(rx + 0.16, ry + 3.0, r"$\vec{e}_r$ (местная вертикаль, $h$)", fontsize=10, color="#333333")

    # Rocket body polygon rotated by theta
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
    rocket = Polygon(pts, closed=True, facecolor="#dce6f2", edgecolor="#1b365d", lw=2.0, zorder=4)
    ax.add_patch(rocket)
    ax.scatter([rx], [ry], color="#1b365d", s=35, zorder=5)

    # Thrust vector F_thrust
    tx, ty = rx + 2.95 * ux, ry + 2.95 * uy
    ax.add_patch(FancyArrowPatch((rx, ry), (tx, ty), arrowstyle="-|>", mutation_scale=18, lw=2.5, color="#d62728", zorder=6))
    ax.text(tx + 0.15, ty + 0.08, r"$\vec{F}_{\mathrm{тяг}}(h)$", fontsize=13, color="#d62728", fontweight="bold")

    # Velocity vector v (slight angle of attack)
    gamma_rad = math.radians(theta_deg - 6.0)
    vx_e, vy_e = rx + 2.3 * math.cos(gamma_rad), ry + 2.3 * math.sin(gamma_rad)
    ax.add_patch(FancyArrowPatch((rx, ry), (vx_e, vy_e), arrowstyle="-|>", mutation_scale=15, lw=1.8, color="#2ca02c", zorder=6))
    ax.text(vx_e + 0.14, vy_e - 0.15, r"$\vec{v}$", fontsize=13, color="#2ca02c", fontweight="bold")

    # Drag vector F_drag (opposite velocity) placed cleanly above Kerbin arc
    dx_e, dy_e = rx - 1.85 * math.cos(gamma_rad), ry - 1.85 * math.sin(gamma_rad)
    ax.add_patch(FancyArrowPatch((rx, ry), (dx_e, dy_e), arrowstyle="-|>", mutation_scale=16, lw=2.2, color="#ff7f0e", zorder=6))
    ax.text(
        dx_e - 0.15,
        dy_e + 0.35,
        r"$\vec{F}_{\mathrm{аэро}}(h, v)$",
        fontsize=12,
        color="#d95f02",
        fontweight="bold",
        ha="right",
        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8),
    )

    # Gravity vector F_gravity ending clearly above Kerbin arc (y = 2.0 > arc y ~ 1.0)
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

    # Centrifugal / inertial term annotation
    ax.add_patch(FancyArrowPatch((rx - 0.12, ry), (rx - 0.12, ry + 1.35), arrowstyle="-|>", mutation_scale=14, lw=1.8, ls=":", color="#9467bd", zorder=5))
    ax.text(rx - 0.35, ry + 1.25, r"$\vec{a}_{\mathrm{цб}} = \frac{(v_\tau + \omega_K r)^2}{r}\vec{e}_r$", fontsize=10.5, color="#6a3d9a", ha="right")

    # Pitch angle arc theta
    arc_theta = Arc((rx, ry), 2.2, 2.2, angle=0, theta1=0, theta2=theta_deg, lw=1.6, color="#d62728")
    ax.add_patch(arc_theta)
    ax.text(rx + 1.22, ry + 0.48, r"$\theta(h)$", fontsize=12, color="#d62728", fontweight="bold")

    ax.set_title("Расчётная схема сил в криволинейных координатах вращающегося Кербина", fontsize=13, fontweight="bold", pad=10)
    plt.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    logger.info("Saved forces diagram to %s", out_path)


def draw_ode_system_diagram(out_path: pathlib.Path, logger: logging.Logger) -> None:
    """Render clean 300-DPI LaTeX-style Cauchy ODE system image for Presentation Slide 6."""
    with plt.rc_context(
        {
            "font.family": "DejaVu Sans",
            "mathtext.fontset": "dejavusans",
        }
    ):
        fig, ax = plt.subplots(figsize=(10.5, 3.55), dpi=300)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, 1.0)
        ax.axis("off")

        # Top header: state vector
        ax.text(
            0.50,
            0.915,
            r"Вектор состояния:   $\mathbf{y}(t) = \left[\,h(t),\ \ s(t),\ \ v_r(t),\ \ v_\tau(t),\ \ m(t)\,\right]^{\mathrm{T}}$",
            ha="center",
            va="center",
            fontsize=15.5,
            fontweight="bold",
            color="#0f2041",
        )
        ax.plot([0.05, 0.95], [0.835, 0.835], color="#dce6f2", lw=1.4)

        # Smooth vector left curly brace spanning all 5 ODE equations cleanly
        y_top, y_bot = 0.775, 0.055
        y_mid = 0.5 * (y_top + y_bot)
        x_tip = 0.072
        x_stem = 0.088
        x_edge = 0.104
        # Draw smooth brace using quadratic Bezier rounded corners
        verts = [
            (x_edge, y_top),
            (x_stem, y_top),
            (x_stem, y_top - 0.055),
            (x_stem, y_mid + 0.045),
            (x_stem, y_mid + 0.008),
            (x_tip, y_mid),
            (x_stem, y_mid - 0.008),
            (x_stem, y_mid - 0.045),
            (x_stem, y_bot + 0.055),
            (x_stem, y_bot),
            (x_edge, y_bot),
        ]
        codes = [
            Path.MOVETO,
            Path.CURVE3,
            Path.CURVE3,
            Path.LINETO,
            Path.CURVE3,
            Path.CURVE3,
            Path.CURVE3,
            Path.CURVE3,
            Path.LINETO,
            Path.CURVE3,
            Path.CURVE3,
        ]
        brace_patch = PathPatch(
            Path(verts, codes),
            facecolor="none",
            edgecolor="#1b365d",
            lw=2.5,
            capstyle="round",
            joinstyle="round",
        )
        ax.add_patch(brace_patch)

        # 5 ODE rows: aligned equals column so equations fill frame cleanly at high readability
        x_eq_lhs = 0.165
        x_eq_rhs = 0.175
        rows = [
            (
                0.73,
                r"$\frac{dh}{dt}$",
                r"$=\ v_r$",
                15.0,
            ),
            (
                0.585,
                r"$\frac{ds}{dt}$",
                r"$=\ \frac{R_K}{R_K + h}\,v_\tau$",
                15.0,
            ),
            (
                0.415,
                r"$\frac{dv_r}{dt}$",
                r"$=\ \frac{F_{\mathrm{тяг}}(h)\,\sin\theta(h) - F_{\mathrm{аэро}}\,(v_r / v)}{m}\ -\ \frac{\mu_K}{(R_K + h)^2}\ +\ \frac{\left[\,v_\tau + \omega_K(R_K + h)\,\right]^2}{R_K + h}$",
                15.0,
            ),
            (
                0.23,
                r"$\frac{dv_\tau}{dt}$",
                r"$=\ \frac{F_{\mathrm{тяг}}(h)\,\cos\theta(h) - F_{\mathrm{аэро}}\,(v_\tau / v)}{m}\ -\ \frac{v_r\,v_\tau}{R_K + h}\ -\ 2\,\omega_K\,v_r$",
                15.0,
            ),
            (
                0.08,
                r"$\frac{dm}{dt}$",
                r"$=\ -\dot{m}_i(t),\qquad m(t_1^+) = m(t_1^-) - m_{\mathrm{сух},1}$   (сброс 1-й ступени)",
                14.4,
            ),
        ]
        for y_pos, lhs, rhs, fsz in rows:
            ax.text(
                x_eq_lhs,
                y_pos,
                lhs,
                ha="right",
                va="center",
                fontsize=fsz,
                color="#19202c",
            )
            ax.text(
                x_eq_rhs,
                y_pos,
                rhs,
                ha="left",
                va="center",
                fontsize=fsz,
                color="#19202c",
            )

        plt.subplots_adjust(left=0.01, right=0.99, top=0.98, bottom=0.02)
        fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.06, facecolor="white")
        plt.close(fig)
    logger.info("Saved Slide 6 ODE diagram to %s", out_path)


def generate_all_plots(
    model: dict,
    model_const_cd: dict,
    df_ksp: pd.DataFrame,
    ballistics: dict,
    conv: dict,
    metrics: dict,
    plots_dir: pathlib.Path,
    logger: logging.Logger,
) -> None:
    """Generate all 300-DPI publication plots for the GOST report and presentation."""
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 10.5,
            "axes.titlesize": 12,
            "axes.labelsize": 11,
            "legend.fontsize": 9.5,
            "grid.alpha": 0.35,
        }
    )

    draw_forces_diagram(plots_dir / "fig0_forces_diagram.png", logger)
    draw_ode_system_diagram(plots_dir / "slide6_ode_system.png", logger)

    tk = df_ksp["time_s"].values
    tm = model["t"]
    t_max = max(float(tk[-1]), float(tm[-1])) * 1.03

    # --- Fig 1: 6-panel Master Overview ---
    fig, axes = plt.subplots(2, 3, figsize=(16, 9.5), dpi=300)

    # 1. Altitude
    ax = axes[0, 0]
    ax.plot(tk, df_ksp["altitude_m"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["h"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (RK4)")
    ax.set_title("Высота полёта $h(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Высота $h$, км")
    ax.set_xlim(0, t_max)
    ax.grid(True)
    ax.legend()

    # 2. Surface Velocity
    ax = axes[0, 1]
    ax.plot(tk, df_ksp["surface_speed_ms"], color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["v_surf"], color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (RK4)")
    ax.set_title("Поверхностная скорость $v(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Скорость $v$, м/с")
    ax.set_xlim(0, t_max)
    ax.grid(True)
    ax.legend()

    # 3. Mass
    ax = axes[0, 2]
    ax.plot(tk, df_ksp["mass_kg"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["m"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (RK4)")
    ax.set_title("Масса ракеты $m(t)$ (сброс 1-й ст.)")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Масса $m$, т")
    ax.set_xlim(0, t_max)
    ax.grid(True)
    ax.legend()

    # 4. Pitch angle
    ax = axes[1, 0]
    ax.plot(tk, df_ksp["pitch_deg"], color="#e6550d", lw=2.2, label="Факт. тангаж KSP")
    ax.plot(tm, model["pitch_deg"], color="#1f77b4", lw=2.0, ls="--", label="Программный $\\theta(h)$")
    ax.set_title("Угол тангажа $\\theta(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Тангаж $\\theta$, град")
    ax.set_xlim(0, t_max)
    ax.set_ylim(-5, 95)
    ax.grid(True)
    ax.legend()

    # 5. Trajectory h(s)
    ax = axes[1, 1]
    ax.plot(df_ksp["downrange_m"] / 1000.0, df_ksp["altitude_m"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(model["s"] / 1000.0, model["h"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Мат. модель (RK4)")
    ax.set_title("Траектория выведения $h(s)$")
    ax.set_xlabel("Дальность по дуге $s$, км")
    ax.set_ylabel("Высота $h$, км")
    ax.grid(True)
    ax.legend()

    # 6. Drag force
    ax = axes[1, 2]
    ax.plot(tk, df_ksp["drag_n"] / 1000.0, color="#e6550d", lw=2.2, label="Эксперимент KSP")
    ax.plot(tm, model["drag"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Модель $C_d(M)$")
    ax.plot(model_const_cd["t"], model_const_cd["drag"] / 1000.0, color="#2ca02c", lw=1.4, ls=":", label="Модель $C_d = 0.28$")
    ax.set_title("Аэродинамическое сопротивление $F_{\\mathrm{аэро}}(t)$")
    ax.set_xlabel("Время $t$, с")
    ax.set_ylabel("Сила сопротивления, кН")
    ax.set_xlim(0, min(105.0, t_max))
    ax.grid(True)
    ax.legend()

    fig.suptitle(
        "Сравнение физико-математической модели и телеметрии KSP — активный участок РН «Восток-Л / Луна-2»",
        fontsize=14,
        fontweight="bold",
    )
    plt.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(plots_dir / "fig1_overview_6panel.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 2: Altitude with stage annotations ---
    fig, ax = plt.subplots(figsize=(9.5, 5.5), dpi=300)
    ax.plot(tk, df_ksp["altitude_m"] / 1000.0, color="#e6550d", lw=2.5, label="Телеметрия KSP")
    ax.plot(tm, model["h"] / 1000.0, color="#1f77b4", lw=2.2, ls="--", label="Математическая модель (RK4)")
    t_sep = model["events"]["stage1_burnout"]["time_s"]
    h_sep = model["events"]["stage1_burnout"]["altitude_m"] / 1000.0
    ax.axvline(t_sep, color="#666666", ls=":", lw=1.4, label=f"Отделение 1-й ст. ($t={t_sep:.1f}$ с)")
    ax.scatter([t_sep], [h_sep], color="#d62728", s=50, zorder=5)
    ax.annotate(
        f"Отделение 1-й ст.\n$t={t_sep:.1f}$ с, $h={h_sep:.1f}$ км",
        xy=(t_sep, h_sep),
        xytext=(t_sep - 35, h_sep + 14),
        arrowprops=dict(arrowstyle="->", color="#333333"),
        bbox=dict(boxstyle="round,pad=0.3", fc="#fff8e7", ec="#cc8800"),
    )
    ax.set_title("Зависимость высоты полёта ракеты-носителя от времени $h(t)$", fontweight="bold")
    ax.set_xlabel("Время от старта $t$, с")
    ax.set_ylabel("Высота $h$, км")
    ax.grid(True)
    ax.legend()
    plt.tight_layout()
    fig.savefig(plots_dir / "fig2_altitude.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 3: Velocity components ---
    fig, ax = plt.subplots(figsize=(9.5, 5.5), dpi=300)
    ax.plot(tk, df_ksp["surface_speed_ms"], color="#e6550d", lw=2.4, label="$v_{\\mathrm{пов}}$ (KSP)")
    ax.plot(tm, model["v_surf"], color="#1f77b4", lw=2.2, ls="--", label="$v_{\\mathrm{пов}}$ (Модель)")
    ax.plot(tk, df_ksp["horizontal_speed_ms"], color="#fdae6b", lw=1.8, label="$v_\\tau$ горизонтальная (KSP)")
    ax.plot(tm, model["vtau"], color="#6baed6", lw=1.8, ls="--", label="$v_\\tau$ горизонтальная (Модель)")
    ax.plot(tk, df_ksp["vertical_speed_ms"], color="#31a354", lw=1.8, label="$v_r$ вертикальная (KSP)")
    ax.plot(tm, model["vr"], color="#006d2c", lw=1.8, ls=":", label="$v_r$ вертикальная (Модель)")
    ax.axvline(t_sep, color="#777777", ls=":", lw=1.2)
    ax.set_title("Полная скорость и проекции скорости $v(t), v_r(t), v_\\tau(t)$", fontweight="bold")
    ax.set_xlabel("Время от старта $t$, с")
    ax.set_ylabel("Скорость, м/с")
    ax.grid(True)
    ax.legend(ncol=2)
    plt.tight_layout()
    fig.savefig(plots_dir / "fig3_velocity_components.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 4: Mass & Thrust ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), dpi=300)
    ax1.plot(tk, df_ksp["mass_kg"] / 1000.0, color="#e6550d", lw=2.5, label="Телеметрия KSP")
    ax1.plot(tm, model["m"] / 1000.0, color="#1f77b4", lw=2.2, ls="--", label="Мат. модель (кусочная)")
    ax1.set_title("Масса ракеты-носителя $m(t)$", fontweight="bold")
    ax1.set_xlabel("Время $t$, с")
    ax1.set_ylabel("Масса $m$, т")
    ax1.grid(True)
    ax1.legend()

    ax2.plot(tk, df_ksp["thrust_n"] / 1000.0, color="#e6550d", lw=2.5, label="Телеметрия KSP")
    ax2.plot(tm, model["thrust"] / 1000.0, color="#1f77b4", lw=2.2, ls="--", label="Модель $F(h) = F_{\\mathrm{вак}} - \\Delta F \\cdot p(h)/p_0$")
    ax2.set_title("Высотная характеристика тяги ЖРД $F_{\\mathrm{тяг}}(t)$", fontweight="bold")
    ax2.set_xlabel("Время $t$, с")
    ax2.set_ylabel("Тяга $F_{\\mathrm{тяг}}$, кН")
    ax2.grid(True)
    ax2.legend()
    plt.tight_layout()
    fig.savefig(plots_dir / "fig4_mass_thrust.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 5: Atmosphere density & Drag ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), dpi=300)
    mask_atm = df_ksp["altitude_m"] < 69000.0
    ax1.semilogy(df_ksp.loc[mask_atm, "altitude_m"] / 1000.0, df_ksp.loc[mask_atm, "air_density_kgm3"].clip(lower=1e-7),
                 color="#e6550d", lw=2.4, label="Плотность KSP $\\rho(h)$")
    h_grid = np.linspace(0.0, 68000.0, 200)
    rho_grid = [max(1e-7, kerbin_atmosphere(float(hh))[1]) for hh in h_grid]
    ax1.semilogy(h_grid / 1000.0, rho_grid, color="#1f77b4", lw=2.0, ls="--", label="Стандартная атмосфера Кербина")
    ax1.set_title("Профиль плотности атмосферы $\\rho(h)$", fontweight="bold")
    ax1.set_xlabel("Высота $h$, км")
    ax1.set_ylabel("Плотность $\\rho$, кг/м³ (лог. шкала)")
    ax1.grid(True, which="both")
    ax1.legend()

    ax2.plot(tk, df_ksp["drag_n"] / 1000.0, color="#e6550d", lw=2.4, label="Сопротивление KSP (Drag Cubes)")
    ax2.plot(tm, model["drag"] / 1000.0, color="#1f77b4", lw=2.0, ls="--", label="Модель с $C_d(M)$")
    ax2.plot(model_const_cd["t"], model_const_cd["drag"] / 1000.0, color="#2ca02c", lw=1.6, ls=":", label="Модель с $C_d = \\mathrm{const} = 0.28$")
    idx_q = int(np.argmax(df_ksp["drag_n"].values))
    ax2.annotate(
        f"Max-Q (KSP)\n$t={tk[idx_q]:.1f}$ с, $F={df_ksp['drag_n'].values[idx_q]/1000:.1f}$ кН",
        xy=(tk[idx_q], df_ksp["drag_n"].values[idx_q] / 1000.0),
        xytext=(tk[idx_q] + 14, df_ksp["drag_n"].values[idx_q] / 1000.0 * 0.92),
        arrowprops=dict(arrowstyle="->", color="#333333"),
        bbox=dict(boxstyle="round,pad=0.3", fc="#fff8e7", ec="#cc8800"),
    )
    ax2.set_title("Аэродинамическое сопротивление $F_{\\mathrm{аэро}}(t)$", fontweight="bold")
    ax2.set_xlabel("Время $t$, с")
    ax2.set_ylabel("Сила сопротивления, кН")
    ax2.set_xlim(0, 100)
    ax2.grid(True)
    ax2.legend()
    plt.tight_layout()
    fig.savefig(plots_dir / "fig5_drag_atmosphere.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 6: Trajectory & Relative Error profile ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), dpi=300)
    ax1.plot(df_ksp["downrange_m"] / 1000.0, df_ksp["altitude_m"] / 1000.0, color="#e6550d", lw=2.4, label="Телеметрия KSP")
    ax1.plot(model["s"] / 1000.0, model["h"] / 1000.0, color="#1f77b4", lw=2.2, ls="--", label="Мат. модель (RK4)")
    ax1.set_title("Траектория выведения в координатах $(s, h)$", fontweight="bold")
    ax1.set_xlabel("Горизонтальная дальность $s$, км")
    ax1.set_ylabel("Высота $h$, км")
    ax1.grid(True)
    ax1.legend()

    t_common = np.linspace(5.0, min(float(tk[-1]), float(tm[-1])), 300)
    h_k_i = np.interp(t_common, tk, df_ksp["altitude_m"].values)
    h_m_i = np.interp(t_common, tm, model["h"])
    v_k_i = np.interp(t_common, tk, df_ksp["surface_speed_ms"].values)
    v_m_i = np.interp(t_common, tm, model["v_surf"])
    m_k_i = np.interp(t_common, tk, df_ksp["mass_kg"].values)
    m_m_i = np.interp(t_common, tm, model["m"])

    rel_h = np.abs(h_m_i - h_k_i) / np.maximum(h_k_i, 100.0) * 100.0
    rel_v = np.abs(v_m_i - v_k_i) / np.maximum(v_k_i, 10.0) * 100.0
    rel_m = np.abs(m_m_i - m_k_i) / np.maximum(m_k_i, 100.0) * 100.0

    ax2.plot(t_common, rel_h, color="#1f77b4", lw=2.0, label="Погрешность по высоте $\\delta_h(t)$")
    ax2.plot(t_common, rel_v, color="#d62728", lw=2.0, label="Погрешность по скорости $\\delta_v(t)$")
    ax2.plot(t_common, rel_m, color="#2ca02c", lw=2.0, label="Погрешность по массе $\\delta_m(t)$")
    ax2.axhline(5.0, color="#888888", ls="--", lw=1.2, label="Инженерный порог 5%")
    ax2.annotate(
        "Сдвиг сброса 1-й ст.\n(−5,16 т на Δt ≈ 0,8 с)",
        xy=(78.0, 6.2),
        xytext=(41.0, 6.3),
        arrowprops=dict(arrowstyle="->", color="#2ca02c"),
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.25", fc="#f4fbf4", ec="#2ca02c"),
    )
    ax2.set_title("Относительное расхождение модели и KSP $\\delta(t)$", fontweight="bold")
    ax2.set_xlabel("Время $t$, с")
    ax2.set_ylabel("Относительная погрешность $\\delta$, %")
    ax2.set_ylim(0, max(8.0, float(np.percentile(np.concatenate([rel_h, rel_v]), 98)) * 1.25))
    ax2.grid(True)
    ax2.legend()
    plt.tight_layout()
    fig.savefig(plots_dir / "fig6_trajectory_errors.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 7: 2D Mun Transfer Orbit Diagram ---
    fig, ax = plt.subplots(figsize=(8.4, 8.2), dpi=300)
    r_k_mm = R_KERBIN / 1e6
    r_park_mm = (R_KERBIN + ballistics["parking_alt_m"]) / 1e6
    r_mun_orb_mm = R_MUN_ORBIT / 1e6
    r_soi_mm = R_MUN_SOI / 1e6
    r_mun_mm = R_MUN / 1e6

    # Kerbin + Parking Orbit
    ax.add_patch(Circle((0, 0), r_k_mm * 1.4, facecolor="#2b8cbe", edgecolor="#084081", lw=1.5, zorder=4))
    ax.text(0, -1.7, "Кербин\n($R_K=600$ км)", ha="center", va="top", fontsize=9.5, color="#084081", fontweight="bold")
    ax.add_patch(Circle((0, 0), r_park_mm * 1.8, fill=False, edgecolor="#1b9e77", lw=1.5, ls="--", label="Опорная орбита 85 км (масштаб увеличен)"))

    # Mun's circular orbit
    ax.add_patch(Circle((0, 0), r_mun_orb_mm, fill=False, edgecolor="#888888", lw=1.3, ls=":", label="Орбита Муны ($r = 12\\,000$ км)"))

    # Transfer ellipse from periapsis at (-r_park, 0) to apoapsis at (+r_mun_orb, 0)
    a_mm = ballistics["a_transfer_m"] / 1e6
    e_tr = ballistics["e_transfer"]
    nu = np.linspace(0.0, math.pi, 300)
    r_nu = (a_mm * (1.0 - e_tr * e_tr)) / (1.0 + e_tr * np.cos(nu))
    x_tr = -r_nu * np.cos(nu)
    y_tr = -r_nu * np.sin(nu)
    ax.plot(x_tr, y_tr, color="#d62728", lw=2.4, label=f"Траектория перелёта «Луны-2» ($\\Delta v_{{\\mathrm{{TLI}}}}={ballistics['dv_tli_ms']:.1f}$ м/с)")

    # Mun at arrival (x = +12 Mm, y = 0) + SOI
    ax.add_patch(Circle((r_mun_orb_mm, 0), r_soi_mm, facecolor="#f0f0f0", edgecolor="#7570b3", lw=1.4, ls="--", alpha=0.65, label="Сфера действия Муны ($R_{\\mathrm{СОИ}}=2430$ км)"))
    ax.add_patch(Circle((r_mun_orb_mm, 0), r_mun_mm * 2.2, facecolor="#737373", edgecolor="#252525", lw=1.5, zorder=5))
    ax.annotate(
        "Муна\n(точка соударения)",
        xy=(r_mun_orb_mm + 0.12, -0.46),
        xytext=(r_mun_orb_mm + 1.5, -3.55),
        ha="center",
        va="top",
        fontsize=9.5,
        fontweight="bold",
        arrowprops=dict(arrowstyle="->", color="#252525", lw=1.2),
        bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#aaaaaa", alpha=0.92),
    )

    # Mun position at TLI burn (phase lead)
    phi_rad = math.radians(ballistics["phase_lead_deg"])
    # Arrival is at angle 0, so at TLI burn Mun is at angle - (pi - phi) in CCW motion:
    mun_start_ang = -(math.pi - phi_rad)
    mx0 = r_mun_orb_mm * math.cos(mun_start_ang)
    my0 = r_mun_orb_mm * math.sin(mun_start_ang)
    ax.scatter([mx0], [my0], color="#636363", s=70, zorder=5)
    ax.annotate(
        f"Положение Муны при TLI\n(упреждение $\\varphi={ballistics['phase_lead_deg']:.1f}^\\circ$)",
        xy=(mx0, my0),
        xytext=(mx0 - 5.5, my0 - 2.3),
        arrowprops=dict(arrowstyle="->", color="#444444"),
        fontsize=9,
    )

    ax.scatter([-r_park_mm * 1.8], [0], color="#d62728", s=65, zorder=6)
    ax.annotate("Импульс TLI\n(3-я ст. «Блок Е»)", xy=(-r_park_mm * 1.8, 0), xytext=(-9.5, 2.5),
                arrowprops=dict(arrowstyle="->", color="#d62728"), fontsize=9.5, color="#d62728", fontweight="bold")

    ax.set_xlim(-14.5, 16.5)
    ax.set_ylim(-14.5, 14.5)
    ax.set_aspect("equal")
    ax.set_xlabel("Координата $X$, тыс. км (Мм)")
    ax.set_ylabel("Координата $Y$, тыс. км (Мм)")
    ax.set_title("Схема баллистического перелёта АМС «Луна-2» к Муне", fontweight="bold")
    ax.grid(True)
    ax.legend(loc="upper left", fontsize=8.8)
    plt.tight_layout()
    fig.savefig(plots_dir / "fig7_mun_transfer_orbit.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Fig 8: Numerical Convergence Verification ---
    fig, ax = plt.subplots(figsize=(8.8, 5.2), dpi=300)
    dts = np.array(conv["dts"])
    ax.loglog(dts, conv["euler_err_h_m"], "o-", color="#e6550d", lw=2.2, markersize=7, label="Метод Эйлера (1-й порядок, $O(\\Delta t)$)")
    ax.loglog(dts, np.maximum(conv["rk4_err_h_m"], 1e-10), "s-", color="#1f77b4", lw=2.2, markersize=7, label="Метод Рунге–Кутты 4-го порядка ($O(\\Delta t^4)$)")
    # Reference slope lines
    ax.loglog(dts, conv["euler_err_h_m"][0] * (dts / dts[0]) ** 1.0, "--", color="#e6550d", alpha=0.4, label="Эталонный наклон $\\propto \\Delta t^1$")
    ax.loglog(dts, max(conv["rk4_err_h_m"][0], 1e-9) * (dts / dts[0]) ** 4.0, "--", color="#1f77b4", alpha=0.4, label="Эталонный наклон $\\propto \\Delta t^4$")
    ax.axvline(0.05, color="#2ca02c", ls=":", lw=1.6, label="Рабочий шаг $\\Delta t = 0.05$ с")
    ax.set_title("Верификация численного метода: сходимость по шагу $\\Delta t$ (относительно RK45)", fontweight="bold")
    ax.set_xlabel("Шаг интегрирования $\\Delta t$, с")
    ax.set_ylabel("Абсолютная ошибка по высоте $|h - h_{\\mathrm{ref}}|$, м")
    ax.grid(True, which="both")
    ax.legend(fontsize=9)
    plt.tight_layout()
    fig.savefig(plots_dir / "fig8_numerical_verification.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    logger.info("Generated all 9 publication figures in %s", plots_dir)


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Starting math_model_luna2 in %s", project_dir)

    specs = json.loads((project_dir / "data" / "rocket_specs.json").read_text(encoding="utf-8"))
    summary = json.loads((project_dir / "data" / "mission_summary.json").read_text(encoding="utf-8"))
    df_ksp = pd.read_csv(project_dir / "data" / "telemetry_ascent.csv")
    logger.info("Loaded KSP ascent telemetry: %d rows, t_end=%.2f s", len(df_ksp), float(df_ksp["time_s"].iloc[-1]))

    h0 = float(df_ksp["altitude_m"].iloc[0])
    t0_air = float(df_ksp["air_temp_k"].iloc[0])
    logger.info("Initial launchpad state from telemetry: h0=%.2f m, T0=%.2f K", h0, t0_air)

    # Integrate main RK4 model (dt = 0.05 s) and constant-Cd sensitivity model
    model = integrate_ascent(specs, h0=h0, t0_surface=t0_air, dt=0.05, method="rk4", use_mach_cd=True)
    model_const_cd = integrate_ascent(specs, h0=h0, t0_surface=t0_air, dt=0.05, method="rk4", use_mach_cd=False)

    # Numerical convergence verification
    conv = verify_numerical_convergence(specs, h0=h0, t0_surface=t0_air, logger=logger)

    # Ballistic Mun transfer calculation using actual parking orbit altitude
    park_ev = summary["events"].get("parking_orbit", {})
    park_alt = 0.5 * (park_ev.get("apoapsis_m", 85000.0) + park_ev.get("periapsis_m", 85000.0))
    ballistics = compute_mun_ballistics(specs, parking_alt_m=park_alt)

    # Compute exact error metrics on common active-ascent time window
    tk = df_ksp["time_s"].values
    tm = model["t"]
    t_overlap_end = min(float(tk[-1]), float(tm[-1]))
    t_grid = np.linspace(0.0, t_overlap_end, 500)

    def calc_metrics(y_mod_raw: np.ndarray, y_ksp_raw: np.ndarray) -> dict:
        ym = np.interp(t_grid, tm, y_mod_raw)
        yk = np.interp(t_grid, tk, y_ksp_raw)
        rmse = float(np.sqrt(np.mean((ym - yk) ** 2)))
        end_m = float(y_mod_raw[-1])
        end_k = float(y_ksp_raw[-1])
        rel_end_pct = abs(end_m - end_k) / max(abs(end_k), 1e-9) * 100.0
        nrmse_pct = rmse / max(float(np.max(np.abs(yk))), 1e-9) * 100.0
        return {
            "model_end": round(end_m, 3),
            "ksp_end": round(end_k, 3),
            "rel_end_err_pct": round(rel_end_pct, 3),
            "rmse": round(rmse, 3),
            "nrmse_pct": round(nrmse_pct, 3),
        }

    m_alt = calc_metrics(model["h"], df_ksp["altitude_m"].values)
    m_vel = calc_metrics(model["v_surf"], df_ksp["surface_speed_ms"].values)
    m_vorb = calc_metrics(model["v_orb"], df_ksp["orbital_speed_ms"].values)
    m_mass = calc_metrics(model["m"], df_ksp["mass_kg"].values)
    m_dr = calc_metrics(model["s"], df_ksp["downrange_m"].values)

    meco_m = model["events"].get("meco", {})
    meco_k = summary["events"].get("meco", {})
    t_meco_err_pct = (
        abs(meco_m.get("time_s", 0) - meco_k.get("time_s", 1))
        / max(meco_k.get("time_s", 1), 1e-9)
        * 100.0
    )

    tli_k = summary["events"].get("tli_burn", {}).get("burn", {})
    imp_k = summary["events"].get("mun_impact", {})

    transfer_csv = project_dir / "data" / "telemetry_transfer.csv"
    t_soi_entry_h = None
    if transfer_csv.exists():
        df_tr = pd.read_csv(transfer_csv)
        if len(df_tr) > 0:
            t_soi_entry_h = round(float(df_tr["flight_time_since_tli_s"].iloc[0]) / 3600.0, 3)

    dv_tli_k = tli_k.get("dv_planned_ms")
    dv_tli_err_pct = (
        round(abs(ballistics["dv_tli_ms"] - dv_tli_k) / dv_tli_k * 100.0, 2)
        if dv_tli_k
        else None
    )
    v_imp_k = imp_k.get("impact_orbital_speed_ms") or imp_k.get("impact_surface_speed_ms")
    v_imp_err_pct = (
        round(abs(ballistics["v_impact_mun_ms"] - v_imp_k) / v_imp_k * 100.0, 2)
        if v_imp_k
        else None
    )

    metrics = {
        "ascent_comparison": {
            "meco_time_s": {
                "model": meco_m.get("time_s"),
                "ksp": meco_k.get("time_s"),
                "rel_err_pct": round(t_meco_err_pct, 3),
            },
            "altitude_m": m_alt,
            "surface_speed_ms": m_vel,
            "orbital_speed_ms": m_vorb,
            "mass_kg": m_mass,
            "downrange_m": m_dr,
        },
        "stage1_burnout": {
            "model": model["events"].get("stage1_burnout", {}),
            "ksp": summary["events"].get("stage1_burnout", {}),
        },
        "ballistics_mun": ballistics,
        "ksp_mun_results": {
            "parking_orbit": park_ev,
            "tli_burn": summary["events"].get("tli_burn", {}),
            "mun_impact": imp_k,
            "t_soi_entry_hours": t_soi_entry_h,
            "t_transfer_ellipse_period_hours": round(2.0 * ballistics["t_hohmann_hours"], 3),
            "dv_tli_rel_err_pct": dv_tli_err_pct,
            "v_impact_rel_err_pct": v_imp_err_pct,
        },
        "historical_luna2_1959": {
            "launch_date": "12 сентября 1959 г. (Байконур)",
            "impact_date": "14 сентября 1959 г., 00:02:24 МСК (Море Дождей / Болото Гниения)",
            "rocket": "РН «Восток-Л» (8К72), 3 ступени",
            "launch_mass_kg": 279000.0,
            "probe_mass_kg": 390.2,
            "escape_speed_ms": 11200.0,
            "transfer_time_hours": 33.5,
            "impact_speed_ms": 3300.0,
            "earth_moon_distance_km": 384400.0,
            "scale_note": "Масштаб системы Кербин–Муна ~1:10.6 по радиусу и ~1:3.5 по скоростям относительно Земля–Луна",
        },
        "numerical_verification": conv,
    }

    metrics_path = project_dir / "data" / "comparison_metrics.json"
    metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved comparison metrics to %s", metrics_path)

    logger.info(
        "CONVERGENCE SUMMARY: d_h=%.2f%% (NRMSE=%.2f%%), d_v=%.2f%% (NRMSE=%.2f%%), "
        "d_m=%.2f%% (NRMSE=%.2f%%), d_t_meco=%.2f%%",
        m_alt["rel_end_err_pct"],
        m_alt["nrmse_pct"],
        m_vel["rel_end_err_pct"],
        m_vel["nrmse_pct"],
        m_mass["rel_end_err_pct"],
        m_mass["nrmse_pct"],
        t_meco_err_pct,
    )

    generate_all_plots(
        model=model,
        model_const_cd=model_const_cd,
        df_ksp=df_ksp,
        ballistics=ballistics,
        conv=conv,
        metrics=metrics,
        plots_dir=project_dir / "plots",
        logger=logger,
    )
    logger.info("Finished math_model_luna2 in %.2f s", time.perf_counter() - t0)


if __name__ == "__main__":
    main()
