"""Построение 7 инженерных графиков 300 DPI в каталог plots/."""

import json
import logging
import math
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Arc, Circle, Polygon
import numpy as np
import pandas as pd

from math_model import T1_BURN, atmo, simulate_ascent

C_KSP = "#2C3E50"
C_MOD = "#B83A2D"
C_AUX = "#4A7C7E"
C_MUTED = "#7F8C8D"
C_GRID = "#E2E5E9"


def fmt_tex(val: float, digits: int = 1) -> str:
    return f"{val:.{digits}f}".replace(".", "{,}")


def fmt_ru(val: float, digits: int = 1) -> str:
    return f"{val:.{digits}f}".replace(".", ",")


def apply_style() -> None:
    plt.rcParams.update({
        "figure.facecolor": "#FFFFFF",
        "axes.facecolor": "#FFFFFF",
        "axes.edgecolor": "#4D565E",
        "axes.linewidth": 0.9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": C_GRID,
        "grid.linestyle": "-",
        "grid.linewidth": 0.7,
        "font.family": "DejaVu Sans",
        "mathtext.fontset": "dejavusans",
        "font.size": 11,
        "axes.titlesize": 12.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 11.5,
        "legend.fontsize": 10,
        "legend.frameon": True,
        "legend.facecolor": "#FFFFFF",
        "legend.edgecolor": "#D5D9DF",
    })


def plot_forces_xy(out_path: pathlib.Path) -> None:
    """1) Расчётная схема сил в декартовой ИСО (x, y) с началом в центре Кербина."""
    fig, ax = plt.subplots(figsize=(8.6, 7.2), dpi=300)
    ax.set_aspect("equal")
    ax.grid(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    ax.scatter([0.0], [0.0], color=C_KSP, s=45, zorder=6)
    ax.annotate("", xy=(3.8, 0.0), xytext=(-0.4, 0.0), arrowprops=dict(arrowstyle="->", lw=1.2, color=C_MUTED))
    ax.annotate("", xy=(0.0, 5.15), xytext=(0.0, -0.4), arrowprops=dict(arrowstyle="->", lw=1.2, color=C_MUTED))
    ax.text(3.85, -0.15, "$x$ (ИСО)", fontsize=11.5, color="#333333", ha="left", va="top")
    ax.text(0.12, 5.10, "$y$ (ИСО)", fontsize=11.5, color="#333333", ha="left", va="center")
    ax.text(-0.12, -0.18, "$O(0, 0)$", fontsize=11, color="#333333", ha="right", va="top")

    r_arc = 2.65
    ang = np.linspace(math.radians(32), math.radians(102), 200)
    ax.plot(r_arc * np.cos(ang), r_arc * np.sin(ang), color=C_KSP, lw=2.4)
    ax.fill_between(r_arc * np.cos(ang), 0.0, r_arc * np.sin(ang), color="#F2F4F6", alpha=0.55, zorder=0)
    ax.text(1.62, 1.02, "Кербин\n$R_K = 600$ км", fontsize=11, color=C_KSP, fontweight="bold", ha="center")

    rot_arc = Arc((0.0, 0.0), 3.3, 3.3, angle=0, theta1=48, theta2=76, color=C_AUX, lw=1.8)
    ax.add_patch(rot_arc)
    a_end = math.radians(48)
    ax.annotate(
        "", xy=(1.65 * math.cos(a_end), 1.65 * math.sin(a_end)),
        xytext=(1.65 * math.cos(a_end + 0.08), 1.65 * math.sin(a_end + 0.08)),
        arrowprops=dict(arrowstyle="->", lw=1.8, color=C_AUX),
    )
    ax.text(0.50, 1.98, r"$\omega_K$", fontsize=12.5, color=C_AUX, fontweight="bold")

    phi = math.radians(58)
    r_pos = 3.55
    rx, ry = r_pos * math.cos(phi), r_pos * math.sin(phi)
    er = np.array([math.cos(phi), math.sin(phi)])
    et = np.array([math.sin(phi), -math.cos(phi)])
    ax.plot([0.0, rx], [0.0, ry], ls=":", lw=1.2, color=C_MUTED)
    ax.text(0.62, 1.15, "$r$", fontsize=11.5, color=C_MUTED)

    ax.annotate("", xy=(rx + 0.95 * er[0], ry + 0.95 * er[1]), xytext=(rx, ry),
                arrowprops=dict(arrowstyle="->", lw=1.5, color="#4D565E", ls="--"))
    ax.text(rx + 1.02 * er[0] - 0.12, ry + 1.02 * er[1] + 0.05, r"$\vec{e}_r$", fontsize=12, color="#333333")

    ax.annotate("", xy=(rx + 1.25 * et[0], ry + 1.25 * et[1]), xytext=(rx, ry),
                arrowprops=dict(arrowstyle="->", lw=1.5, color="#4D565E", ls="--"))
    ax.text(rx + 1.30 * et[0] + 0.06, ry + 1.30 * et[1] - 0.05, r"$\vec{e}_\tau$", fontsize=12, color="#333333")

    theta = math.radians(48)
    u_body = math.sin(theta) * er + math.cos(theta) * et
    u_perp = np.array([-u_body[1], u_body[0]])
    p_tail = np.array([rx, ry]) - 0.24 * u_body
    p_nose = np.array([rx, ry]) + 0.34 * u_body
    poly = np.array([
        p_tail - 0.07 * u_perp,
        p_tail + 0.07 * u_perp,
        p_nose - 0.08 * u_body + 0.07 * u_perp,
        p_nose + 0.07 * u_body,
        p_nose - 0.08 * u_body - 0.07 * u_perp,
    ])
    ax.add_patch(Polygon(poly, closed=True, facecolor="#EBF0F5", edgecolor=C_KSP, lw=1.7, zorder=5))
    ax.scatter([rx], [ry], color=C_KSP, s=28, zorder=7)

    ang_et = math.degrees(math.atan2(et[1], et[0]))
    ang_ub = math.degrees(math.atan2(u_body[1], u_body[0]))
    ax.add_patch(Arc((rx, ry), 0.95, 0.95, angle=0, theta1=ang_et, theta2=ang_ub, color=C_MOD, lw=1.5))
    mid_ang = math.radians(0.5 * (ang_et + ang_ub))
    ax.text(rx + 0.64 * math.cos(mid_ang), ry + 0.64 * math.sin(mid_ang), r"$\theta(h)$", fontsize=11.5, color=C_MOD)

    f_t_end = np.array([rx, ry]) + 1.35 * u_body
    ax.annotate("", xy=f_t_end, xytext=(rx, ry), arrowprops=dict(arrowstyle="-|>", lw=2.5, color=C_MOD, mutation_scale=15))
    ax.text(f_t_end[0] + 0.08, f_t_end[1] + 0.08, r"$\vec{F}_{\mathrm{тяг}}(h)$", fontsize=12.5, color=C_MOD, fontweight="bold")

    u_v = math.sin(theta - 0.14) * er + math.cos(theta - 0.14) * et
    f_d_end = np.array([rx, ry]) - 1.05 * u_v
    ax.annotate("", xy=f_d_end, xytext=(rx, ry), arrowprops=dict(arrowstyle="-|>", lw=2.2, color="#D4741B", mutation_scale=14))
    ax.text(f_d_end[0] - 0.05, f_d_end[1] + 0.16, r"$\vec{F}_{\mathrm{аэро}}(\vec{v}_{\mathrm{отн}})$", fontsize=12, color="#D4741B", fontweight="bold", ha="right", va="bottom")

    f_g_end = np.array([rx, ry]) - 1.15 * er
    ax.annotate("", xy=f_g_end, xytext=(rx, ry), arrowprops=dict(arrowstyle="-|>", lw=2.4, color=C_KSP, mutation_scale=15))
    ax.text(f_g_end[0] + 0.14, ry - 0.56, r"$\vec{F}_{\mathrm{тяж}} = -m\frac{\mu_K}{r^3}\vec{r}$", fontsize=11.5, color=C_KSP, fontweight="bold", ha="left", va="bottom")

    ax.set_xlim(-0.75, 4.35)
    ax.set_ylim(-0.55, 5.35)
    ax.set_title("Расчётная схема сил в декартовой инерциальной системе отсчёта $(x, y)$", pad=10)
    plt.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_transfer(out_path: pathlib.Path, bal: dict) -> None:
    """2) Схема гомановского перелёта АМС «Луна-2» к Муне."""
    fig, ax = plt.subplots(figsize=(8.6, 6.4), dpi=300)
    ax.set_aspect("equal")
    ax.grid(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    r_k_vis, r_park_vis, r_mun_orb, r_soi = 0.72, 1.25, 12.0, 2.43
    ang = np.linspace(0, 2 * math.pi, 360)
    ax.plot(r_mun_orb * np.cos(ang), r_mun_orb * np.sin(ang), color=C_MUTED, lw=1.2, ls=":", label="Орбита Муны ($r = 12\\,000$ км)")

    a_vis = 0.5 * (r_park_vis + r_mun_orb)
    e_vis = (r_mun_orb - r_park_vis) / (r_mun_orb + r_park_vis)
    nu_full = np.linspace(0, 2 * math.pi, 360)
    r_el = a_vis * (1 - e_vis ** 2) / (1 + e_vis * np.cos(nu_full))
    ax.plot(-r_el * np.cos(nu_full), r_el * np.sin(nu_full), color=C_MUTED, lw=1.0, ls="--", alpha=0.45)

    nu_half = np.linspace(0, math.pi, 220)
    r_half = a_vis * (1 - e_vis ** 2) / (1 + e_vis * np.cos(nu_half))
    ax.plot(-r_half * np.cos(nu_half), r_half * np.sin(nu_half), color=C_MOD, lw=2.5, label="Траектория перелёта (TLI)")

    ax.add_patch(Circle((0, 0), r_park_vis, fill=False, edgecolor=C_AUX, lw=1.8, label=f"Опорная орбита ({fmt_ru(bal['parking_alt_m']/1000, 2)} км)"))
    ax.add_patch(Circle((0, 0), r_k_vis, facecolor=C_AUX, edgecolor=C_KSP, lw=1.5, alpha=0.85, zorder=5))
    ax.text(0.0, -1.55, "Кербин\n($R_K = 600$ км)", ha="center", va="top", fontsize=10.5, color=C_KSP, fontweight="bold")

    ax.scatter([-r_park_vis], [0.0], color=C_MOD, s=65, zorder=7)
    ax.annotate(
        f"Импульс TLI\n$\\Delta v = {fmt_tex(bal['dv_tli_ms'], 1)}$ м/с",
        xy=(-r_park_vis, 0.0), xytext=(-4.6, -3.5),
        arrowprops=dict(arrowstyle="->", color=C_MOD, lw=1.4),
        fontsize=10.5, color=C_MOD, fontweight="bold", ha="center",
    )

    ax.add_patch(Circle((r_mun_orb, 0), r_soi, facecolor="#EAF1F2", edgecolor=C_AUX, ls="--", lw=1.4, alpha=0.65))
    ax.add_patch(Circle((r_mun_orb, 0), 0.42, facecolor="#7F8C8D", edgecolor=C_KSP, lw=1.3, zorder=6))
    ax.scatter([r_mun_orb - 0.42], [0.0], color=C_MOD, s=55, marker="X", zorder=8)
    lbl_box = dict(boxstyle="round,pad=0.22", fc="#FFFFFF", ec="none", alpha=0.88)
    ax.text(
        r_mun_orb + 0.3, -r_soi - 0.55, "СОИ Муны\n($R_{\\mathrm{СОИ}} = 2430$ км)",
        ha="center", va="top", fontsize=10, color=C_AUX, bbox=lbl_box, zorder=9,
    )
    ax.annotate(
        f"Муна и соударение\n$v_{{\\mathrm{{уд}}}} = {fmt_tex(bal['v_impact_ideal_ms'], 1)}$ м/с",
        xy=(r_mun_orb - 0.42, 0.0), xytext=(r_mun_orb - 2.3, 4.3),
        arrowprops=dict(arrowstyle="->", color=C_KSP, lw=1.3),
        fontsize=10.5, color=C_KSP, fontweight="bold", ha="center", bbox=lbl_box, zorder=9,
    )
    ax.text(5.0, 5.45, f"Полупериод перелёта: $T/2 \\approx {fmt_tex(bal['t_half_hours'], 2)}$ ч",
            fontsize=11, color=C_MOD, fontweight="bold", ha="center")

    ax.set_xlim(-6.8, 15.2)
    ax.set_ylim(-6.2, 7.2)
    ax.legend(loc="upper left")
    ax.set_title("Баллистическая схема перелёта к Муне (метод склеенных конических сечений)", pad=10)
    plt.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_euler_conv(out_path: pathlib.Path, conv: dict) -> None:
    """3) Сходимость явного метода Эйлера O(dt) и время работы программы."""
    rows = conv["rows"]
    dts = np.array([r["dt_s"] for r in rows[:-1]])
    errs = np.array([r["err_h_m"] for r in rows[:-1]])
    dts_all = np.array([r["dt_s"] for r in rows])
    rt_all = np.array([r["runtime_ms"] for r in rows])
    rt_05 = next(r["runtime_ms"] for r in rows if abs(r["dt_s"] - 0.05) < 1e-6)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 4.9), dpi=300)
    ax1.loglog(dts, errs, "o-", color=C_MOD, lw=2.2, ms=6.5, label="Ошибка высоты $|h - h_{\\mathrm{эт}}|$")
    ax1.loglog(dts, errs[0] * (dts / dts[0]), "--", color=C_MUTED, lw=1.6, label=r"Эталонный наклон $\propto \Delta t^1$")
    ax1.axvline(0.05, color=C_AUX, ls=":", lw=2.0, label=r"Рабочий шаг $\Delta t = 0{,}05$ с")
    ax1.set_title("Точность по высоте (эталон $\\Delta t = 0{,}001$ с)")
    ax1.set_xlabel("Шаг интегрирования $\\Delta t$, с")
    ax1.set_ylabel("Ошибка высоты на $t_1 = 77{,}25$ с, м")
    ax1.legend(loc="lower right")

    ax2.loglog(dts_all, rt_all, "s-", color=C_KSP, lw=2.2, ms=6.0, label="Медиана времени (7 прогонов)")
    ax2.axvline(0.05, color=C_AUX, ls=":", lw=2.0, label=f"Шаг 0,05 с ({fmt_ru(rt_05, 2)} мс)")
    ax2.set_title("Время расчёта участка 1-й ступени")
    ax2.set_xlabel("Шаг интегрирования $\\Delta t$, с")
    ax2.set_ylabel("Время выполнения, мс")
    ax2.legend(loc="upper right")

    fig.suptitle("Верификация явного метода Эйлера: порядок сходимости и быстродействие", fontsize=13.5, fontweight="bold")
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_ascent_hv(out_path: pathlib.Path, sim: dict, df_ksp: pd.DataFrame) -> None:
    """4) Высота h(t) и поверхностная скорость v(t): KSP vs модель."""
    tk, tm = df_ksp["time_s"].to_numpy(), sim["t"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 4.9), dpi=300)

    ax1.plot(tk, df_ksp["altitude_m"] / 1000.0, color=C_KSP, lw=2.2, label="KSP (эксперимент)")
    ax1.plot(tm, sim["h"] / 1000.0, color=C_MOD, lw=2.2, ls="--", label="Мат. модель (Эйлер)")
    ax1.axvline(T1_BURN, color=C_MUTED, ls=":", lw=1.5, label=f"Выгорание 1-й ст. ({fmt_ru(T1_BURN, 2)} с)")
    ax1.set_title("Высота полёта $h(t)$")
    ax1.set_xlabel("Время от старта $t$, с")
    ax1.set_ylabel("Высота $h$, км")
    ax1.legend(loc="upper left")

    ax2.plot(tk, df_ksp["surface_speed_ms"], color=C_KSP, lw=2.2, label="KSP (эксперимент)")
    ax2.plot(tm, sim["v_surf"], color=C_MOD, lw=2.2, ls="--", label="Мат. модель (Эйлер)")
    ax2.axvline(T1_BURN, color=C_MUTED, ls=":", lw=1.5, label=f"Выгорание 1-й ст. ({fmt_ru(T1_BURN, 2)} с)")
    ax2.set_title("Поверхностная скорость $v(t)$")
    ax2.set_xlabel("Время от старта $t$, с")
    ax2.set_ylabel("Скорость $v$, м/с")
    ax2.legend(loc="upper left")

    fig.suptitle("Сравнение высоты и скорости на активном участке выведения", fontsize=13.5, fontweight="bold")
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_mass_thrust(out_path: pathlib.Path, sim: dict, df_ksp: pd.DataFrame) -> None:
    """5) Масса m(t) со сбросом 1-й ступени и тяга ЖРД F_тяг(t)."""
    tk, tm = df_ksp["time_s"].to_numpy(), sim["t"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 4.9), dpi=300)

    ax1.plot(tk, df_ksp["mass_kg"] / 1000.0, color=C_KSP, lw=2.2, label="KSP (эксперимент)")
    ax1.plot(tm, sim["m"] / 1000.0, color=C_MOD, lw=2.2, ls="--", label="Мат. модель (Эйлер)")
    ax1.annotate("Сброс 1-й ст.\n(−5,16 т)", xy=(77.75, 16.5), xytext=(45.0, 14.5),
                 arrowprops=dict(arrowstyle="->", color=C_MUTED, lw=1.3), fontsize=10, color="#333333")
    ax1.set_title("Масса ракеты $m(t)$")
    ax1.set_xlabel("Время $t$, с")
    ax1.set_ylabel("Масса $m$, т")
    ax1.legend(loc="upper right")

    ax2.plot(tk, df_ksp["thrust_n"] / 1000.0, color=C_KSP, lw=2.2, label="KSP (эксперимент)")
    ax2.plot(tm, sim["thrust"] / 1000.0, color=C_MOD, lw=2.2, ls="--", label="Мат. модель (Эйлер)")
    ax2.set_title("Высотная тяга ЖРД $F_{\\mathrm{тяг}}(t)$")
    ax2.set_xlabel("Время $t$, с")
    ax2.set_ylabel("Тяга $F_{\\mathrm{тяг}}$, кН")
    ax2.legend(loc="lower left")

    fig.suptitle("Сравнение расхода массы и тяги двигательных установок", fontsize=13.5, fontweight="bold")
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_atmo_drag(out_path: pathlib.Path, sim: dict, df_ksp: pd.DataFrame, metrics: dict) -> None:
    """6) Барометрическая плотность rho(h) и аэродинамическое сопротивление F_аэро(t)."""
    tk, tm = df_ksp["time_s"].to_numpy(), sim["t"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 4.9), dpi=300)

    h_grid = np.linspace(0.0, 45_000.0, 200)
    rho_mod = [atmo(float(hh))[1] for hh in h_grid]
    ax1.semilogy(df_ksp["altitude_m"] / 1000.0, df_ksp["air_density_kgm3"].clip(lower=1e-6),
                 color=C_KSP, lw=2.2, label="Плотность KSP")
    ax1.semilogy(h_grid / 1000.0, rho_mod, color=C_MOD, lw=2.2, ls="--", label=r"Модель $1{,}225\,e^{-h/5600}$")
    ax1.set_title("Плотность атмосферы $\\rho(h)$ (0–45 км)")
    ax1.set_xlabel("Высота $h$, км")
    ax1.set_ylabel("Плотность $\\rho$, кг/м³")
    ax1.set_xlim(0, 45)
    ax1.legend(loc="upper right")

    ax2.plot(tk, df_ksp["drag_n"] / 1000.0, color=C_KSP, lw=2.2, label="KSP (волновой кризис)")
    ax2.plot(tm, sim["drag"] / 1000.0, color=C_MOD, lw=2.2, ls="--", label="Модель ($C_d = 0{,}50$)")
    idx_q = int(np.argmax(df_ksp["drag_n"].values))
    ax2.annotate(
        f"Пик KSP: {fmt_ru(metrics['max_drag_ksp_kn'], 1)} кН\nМодель ($C_d=0{{,}}50$): {fmt_ru(metrics['max_drag_model_kn'], 1)} кН",
        xy=(tk[idx_q], metrics["max_drag_ksp_kn"]), xytext=(2.5, 92.0),
        arrowprops=dict(arrowstyle="->", color=C_KSP, lw=1.2), fontsize=9.3, color="#222222", ha="left",
    )
    ax2.set_title("Сила сопротивления $F_{\\mathrm{аэро}}(t)$")
    ax2.set_xlabel("Время $t$, с")
    ax2.set_ylabel("Сила сопротивления, кН")
    ax2.set_xlim(0, 100)
    ax2.set_ylim(-2, 125)
    ax2.legend(loc="upper right")

    fig.suptitle("Атмосфера и аэродинамическое сопротивление на активном участке", fontsize=13.5, fontweight="bold")
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_errors(out_path: pathlib.Path, sim: dict, df_ksp: pd.DataFrame, t_common_end: float) -> None:
    """7) Поточечная относительная погрешность delta(t) на общем участке t <= t_common_end."""
    tk = df_ksp["time_s"].to_numpy()
    tc = np.linspace(float(tk[0]), t_common_end, 400)

    def rel_err(col: str, arr: np.ndarray) -> np.ndarray:
        k_i = np.interp(tc, tk, df_ksp[col].to_numpy())
        m_i = np.interp(tc, sim["t"], arr)
        return np.abs(m_i - k_i) / np.maximum(np.abs(k_i), 1.0) * 100.0

    fig, ax = plt.subplots(figsize=(10.5, 4.8), dpi=300)
    ax.plot(tc, rel_err("altitude_m", sim["h"]), color=C_MOD, lw=2.2, label="Погрешность высоты $\\delta_h(t)$")
    ax.plot(tc, rel_err("surface_speed_ms", sim["v_surf"]), color=C_KSP, lw=2.2, ls="--", label="Погрешность скорости $\\delta_v(t)$")
    ax.plot(tc, rel_err("mass_kg", sim["m"]), color=C_AUX, lw=2.0, ls=":", label="Погрешность массы $\\delta_m(t)$")

    ax.axvspan(77.5, 78.7, color="#EAECEE", alpha=0.8, zorder=0)
    ax.annotate(
        "Сдвиг сброса 1-й ст.\nна ~0,8 с (77,75 vs 78,56 с)\n→ пик $\\delta_m = 27\\,\\%$",
        xy=(78.1, 24.0), xytext=(45.0, 21.5),
        arrowprops=dict(arrowstyle="->", color=C_AUX, lw=1.3),
        fontsize=10, color="#222222",
    )
    ax.set_title(f"Относительная погрешность модели относительно KSP ($t \\leq {fmt_tex(t_common_end, 2)}$ с)")
    ax.set_xlabel("Время от старта $t$, с")
    ax.set_ylabel("Относительная погрешность $\\delta$, %")
    ax.set_xlim(0, t_common_end + 1.5)
    ax.set_ylim(-0.5, 29.0)
    ax.legend(loc="upper left")
    plt.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s")
    log = logging.getLogger("plot_results")
    apply_style()

    proj = pathlib.Path(__file__).resolve().parent.parent
    metrics = json.loads((proj / "data" / "metrics.json").read_text(encoding="utf-8"))
    df_ksp = pd.read_csv(proj / "data" / "telemetry_ascent.csv")
    sim = simulate_ascent(dt=0.05, stop_at_meco=True, record=True)

    out_dir = proj / "plots"
    out_dir.mkdir(exist_ok=True)
    plot_forces_xy(out_dir / "fig_forces_xy.png")
    plot_transfer(out_dir / "fig_transfer.png", metrics["ballistics"])
    plot_euler_conv(out_dir / "fig_euler_conv.png", metrics["euler_convergence"])
    plot_ascent_hv(out_dir / "fig_ascent_hv.png", sim, df_ksp)
    plot_mass_thrust(out_dir / "fig_mass_thrust.png", sim, df_ksp)
    plot_atmo_drag(out_dir / "fig_atmo_drag.png", sim, df_ksp, metrics)
    plot_errors(out_dir / "fig_errors.png", sim, df_ksp, metrics["ascent"]["t_common_end_s"])
    log.info("Generated all 7 figures in %s", out_dir)


if __name__ == "__main__":
    main()
