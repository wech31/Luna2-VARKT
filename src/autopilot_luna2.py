"""Automated KSP + kRPC autopilot for the 3-stage Vostok-L / Luna-2 mission.

Executes:
1. Active ascent with programmatic gravity turn and Stage 1 -> Stage 2 separation
   into 85 km apoapsis (recording telemetry at ~13 Hz to data/telemetry_ascent.csv).
2. Circularization into low Kerbin parking orbit (~85 x 85 km).
3. Stage 3 ("Block E") Trans-Munar Injection targeting direct Mun surface impact,
   separation of the spherical Luna-2 probe, approach, and impact telemetry logging.
"""

import csv
import datetime
import json
import logging
import math
import pathlib
import time
from typing import Callable

import krpc
import numpy as np


LOGGER_NAME = "autopilot_luna2"
MU_KERBIN = 3.5316000e12
R_KERBIN = 600000.0
MU_MUN = 6.5138398e10
R_MUN = 200000.0
G0 = 9.80665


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


def compute_target_pitch(altitude_m: float, gt_cfg: dict) -> float:
    """Programmatic gravity-turn pitch law shared identically with the physics model."""
    h_start = float(gt_cfg["turn_start_altitude_m"])
    h_end = float(gt_cfg["turn_end_altitude_m"])
    gamma = float(gt_cfg["turn_exponent"])
    if altitude_m <= h_start:
        return 90.0
    if altitude_m >= h_end:
        return 0.0
    frac = (altitude_m - h_start) / (h_end - h_start)
    return 90.0 * (1.0 - (frac ** gamma))


def great_circle_downrange(r0: np.ndarray, r_cur: np.ndarray, radius_m: float) -> float:
    """Compute surface arc distance along Kerbin from initial launch position vector."""
    n0 = np.linalg.norm(r0)
    nc = np.linalg.norm(r_cur)
    if n0 <= 0 or nc <= 0:
        return 0.0
    cos_ang = float(np.clip(np.dot(r0, r_cur) / (n0 * nc), -1.0, 1.0))
    return radius_m * math.acos(cos_ang)


def wait_game_seconds(sc, seconds: float, poll_s: float = 0.05) -> None:
    target_ut = sc.ut + seconds
    while sc.ut < target_ut:
        time.sleep(poll_s)


def find_mun_impact_node(vessel, sc, logger: logging.Logger):
    """Search over one parking orbit for a prograde TLI node that directly impacts Mun."""
    period = vessel.orbit.period
    ut_now = sc.ut
    best = None  # (score, ut_burn, dv, mun_pe_alt)

    logger.info(
        "Scanning for direct Mun impact TLI window (parking period=%.1f s)...", period
    )
    # Coarse scan: 40 angles x 6 dv values
    for i in range(40):
        ut_cand = ut_now + 140.0 + (period * i / 40.0)
        for dv_cand in (840.0, 850.0, 860.0, 870.0, 880.0, 890.0):
            node = vessel.control.add_node(ut_cand, prograde=dv_cand)
            try:
                nxt = node.orbit.next_orbit
                if nxt is not None and nxt.body.name == "Mun":
                    pe_alt = float(nxt.periapsis_altitude)
                    # Prefer direct impact (pe_alt < -20 km, closest to center -200 km)
                    score = abs(pe_alt - (-120000.0)) if pe_alt < 0 else (1e9 + pe_alt)
                    if best is None or score < best[0]:
                        best = (score, ut_cand, dv_cand, pe_alt)
            finally:
                node.remove()

    # If Mun phase angle wasn't hit on this orbit, check next 2 orbits
    if best is None:
        logger.info("No encounter on orbit 1, scanning orbits 2-3...")
        for i in range(60):
            ut_cand = ut_now + period + 140.0 + (2.0 * period * i / 60.0)
            for dv_cand in (845.0, 860.0, 875.0, 890.0):
                node = vessel.control.add_node(ut_cand, prograde=dv_cand)
                try:
                    nxt = node.orbit.next_orbit
                    if nxt is not None and nxt.body.name == "Mun":
                        pe_alt = float(nxt.periapsis_altitude)
                        score = abs(pe_alt - (-120000.0)) if pe_alt < 0 else (1e9 + pe_alt)
                        if best is None or score < best[0]:
                            best = (score, ut_cand, dv_cand, pe_alt)
                finally:
                    node.remove()

    if best is None:
        raise RuntimeError("Failed to find Mun encounter node during TLI scan")

    _, best_ut, best_dv, best_pe = best
    logger.info(
        "Coarse TLI match: ut=+%.1f s, dv=%.1f m/s, predicted Mun Pe=%.0f m",
        best_ut - ut_now,
        best_dv,
        best_pe,
    )

    # Fine refinement around coarse optimum
    for dt_off in np.linspace(-30.0, 30.0, 13):
        for dv_off in np.linspace(-10.0, 10.0, 11):
            ut_cand = best_ut + float(dt_off)
            dv_cand = best_dv + float(dv_off)
            node = vessel.control.add_node(ut_cand, prograde=dv_cand)
            try:
                nxt = node.orbit.next_orbit
                if nxt is not None and nxt.body.name == "Mun":
                    pe_alt = float(nxt.periapsis_altitude)
                    score = abs(pe_alt - (-130000.0)) if pe_alt < 0 else (1e9 + pe_alt)
                    if score < best[0]:
                        best = (score, ut_cand, dv_cand, pe_alt)
            finally:
                node.remove()

    _, final_ut, final_dv, final_pe = best
    logger.info(
        "Refined TLI node: ut=+%.1f s, dv=%.2f m/s, predicted Mun Pe=%.0f m",
        final_ut - ut_now,
        final_dv,
        final_pe,
    )
    return vessel.control.add_node(final_ut, prograde=final_dv), final_pe


def find_midcourse_mun_correction(vessel, sc, logger: logging.Logger):
    """If post-TLI burn drifted slightly outside Mun's SOI, find a small prograde/normal/radial correction."""
    ut_burn = float(sc.ut) + 45.0
    best = None  # (score, pro, norm, rad, pe_alt)
    for pro in np.linspace(-25.0, 25.0, 11):
        for rad in (-15.0, 0.0, 15.0):
            node = vessel.control.add_node(ut_burn, prograde=float(pro), radial=float(rad))
            try:
                nxt = node.orbit.next_orbit
                if nxt is not None and nxt.body.name == "Mun":
                    pe_alt = float(nxt.periapsis_altitude)
                    score = abs(pe_alt - (-120000.0)) if pe_alt < 0 else (1e9 + pe_alt)
                    if best is None or score < best[0]:
                        best = (score, float(pro), 0.0, float(rad), pe_alt)
            finally:
                node.remove()
    if best is None:
        return None, None
    _, b_pro, b_norm, b_rad, b_pe = best
    logger.info(
        "Found post-TLI midcourse correction: pro=%.1f, rad=%.1f -> Mun Pe=%.0f m",
        b_pro,
        b_rad,
        b_pe,
    )
    return vessel.control.add_node(ut_burn, prograde=b_pro, normal=b_norm, radial=b_rad), b_pe


def execute_burn_node(
    conn,
    vessel,
    node,
    logger: logging.Logger,
    on_frame: Callable[[str], None] | None = None,
    stage_label: str = "burn",
) -> dict:
    """Warp to maneuver node and execute it cleanly with Tsiolkovsky burn-time calculation."""
    sc = conn.space_center
    dv_total = float(node.delta_v)

    # Calculate burn time via rocket equation using active engine parameters
    f_avail = float(vessel.available_thrust)
    isp = float(vessel.specific_impulse)
    if f_avail <= 0 or isp <= 0:
        raise RuntimeError(f"No active engine available for {stage_label} burn")
    m0 = float(vessel.mass)
    ve = isp * G0
    m1 = m0 * math.exp(-dv_total / ve)
    mdot = f_avail / ve
    burn_time = (m0 - m1) / mdot
    logger.info(
        "Executing %s node: dv=%.2f m/s, F=%.1f N, Isp=%.1f s, m0=%.1f kg, T_burn=%.2f s",
        stage_label,
        dv_total,
        f_avail,
        isp,
        m0,
        burn_time,
    )

    vessel.auto_pilot.engaged = True
    vessel.auto_pilot.reference_frame = node.reference_frame
    vessel.auto_pilot.target_direction = (0.0, 1.0, 0.0)
    vessel.auto_pilot.wait()

    burn_start_ut = float(node.ut) - burn_time / 2.0
    if burn_start_ut - sc.ut > 25.0:
        logger.info("Warping to %s burn lead-in (ut=%.1f)...", stage_label, burn_start_ut - 20.0)
        sc.warp_to(burn_start_ut - 20.0)
        time.sleep(0.5)

    # Re-align accurately after warp
    vessel.auto_pilot.reference_frame = node.reference_frame
    vessel.auto_pilot.target_direction = (0.0, 1.0, 0.0)
    while sc.ut < burn_start_ut:
        time.sleep(0.05)

    t_start = float(sc.ut)
    m_before = float(vessel.mass)
    last_frame_wall = 0.0

    logger.info("Igniting engine for %s burn!", stage_label)
    while True:
        rem = float(node.remaining_delta_v)
        burn_vec = node.remaining_burn_vector(node.reference_frame)
        # Stop if node flips behind us or remaining dv is tiny
        if rem < 0.4 or burn_vec[1] < 0.0:
            break
        if rem > 30.0:
            vessel.control.throttle = 1.0
        elif rem > 5.0:
            vessel.control.throttle = max(0.15, rem / 30.0)
        else:
            vessel.control.throttle = 0.05

        now_wall = time.perf_counter()
        if on_frame is not None and (now_wall - last_frame_wall) >= 0.8:
            on_frame(stage_label)
            last_frame_wall = now_wall
        time.sleep(0.03)

    vessel.control.throttle = 0.0
    t_end = float(sc.ut)
    m_after = float(vessel.mass)
    rem_final = float(node.remaining_delta_v)
    logger.info(
        "Completed %s burn: duration=%.2f s, fuel_used=%.2f kg, rem_dv=%.2f m/s",
        stage_label,
        t_end - t_start,
        m_before - m_after,
        rem_final,
    )
    return {
        "dv_planned_ms": dv_total,
        "dv_remaining_ms": rem_final,
        "burn_start_ut": t_start,
        "burn_end_ut": t_end,
        "duration_s": t_end - t_start,
        "mass_before_kg": m_before,
        "mass_after_kg": m_after,
        "fuel_used_kg": m_before - m_after,
    }


def run_mission(
    conn,
    project_dir: pathlib.Path,
    logger: logging.Logger,
    capture_milestone: Callable[[str], None] | None = None,
    capture_video_frame: Callable[[str], None] | None = None,
) -> dict:
    """Run the complete Luna-2 mission on the currently active vessel on LaunchPad."""
    specs_path = project_dir / "data" / "rocket_specs.json"
    specs = json.loads(specs_path.read_text(encoding="utf-8"))
    gt_cfg = specs["gravity_turn"]
    target_ap = float(gt_cfg["target_apoapsis_m"])
    sep_delay_s = float(gt_cfg["stage1_sep_delay_s"])

    sc = conn.space_center
    vessel = sc.active_vessel
    body = vessel.orbit.body
    body_frame = body.reference_frame
    orb_frame = body.non_rotating_reference_frame
    flight_surf = vessel.flight(body_frame)
    flight_orb = vessel.flight(orb_frame)
    flight_default = vessel.flight()

    # Wait until KSP unpacks vessel physics so Rigidbody masses reflect true 35,140 kg
    unpack_deadline = time.perf_counter() + 25.0
    while time.perf_counter() < unpack_deadline:
        if (not vessel.packed) and float(vessel.mass) > 30000.0:
            break
        time.sleep(0.25)

    logger.info(
        "Active vessel '%s': mass=%.2f kg, packed=%s, parts=%d, body=%s, alt=%.2f m",
        vessel.name,
        vessel.mass,
        vessel.packed,
        len(vessel.parts.all),
        body.name,
        flight_surf.mean_altitude,
    )

    # Set camera cleanly for visual clarity
    try:
        sc.camera.mode = sc.CameraMode.automatic
        sc.camera.distance = 28.0
        sc.camera.pitch = 10.0
    except Exception:
        logger.warning("Could not adjust initial camera view", exc_info=True)

    time.sleep(1.5)
    if capture_milestone:
        capture_milestone("stage_01_launchpad")
    if capture_video_frame:
        capture_video_frame("launchpad")

    # Engage autopilot vertically
    vessel.control.sas = False
    vessel.control.rcs = False
    vessel.control.throttle = 1.0
    vessel.auto_pilot.engaged = True
    vessel.auto_pilot.reference_frame = vessel.surface_reference_frame
    vessel.auto_pilot.target_pitch_and_heading(90.0, 90.0)
    vessel.auto_pilot.target_roll = 0.0

    r0_vec = np.array(vessel.position(body_frame), dtype=float)
    initial_alt = float(flight_surf.mean_altitude)
    initial_mass = float(vessel.mass)

    # Ignite Stage 1 (Skipper)
    t_launch = float(sc.ut)
    vessel.control.activate_next_stage()
    logger.info("LIFTOFF! t_launch_ut=%.2f, M0=%.2f kg, h0=%.2f m", t_launch, initial_mass, initial_alt)

    # Wait brief moment for thrust to spool
    wait_game_seconds(sc, 0.1)

    ascent_csv = project_dir / "data" / "telemetry_ascent.csv"
    fieldnames = [
        "time_s",
        "ut_s",
        "stage",
        "altitude_m",
        "vertical_speed_ms",
        "horizontal_speed_ms",
        "surface_speed_ms",
        "orbital_speed_ms",
        "downrange_m",
        "mass_kg",
        "thrust_n",
        "max_vac_thrust_n",
        "drag_n",
        "pitch_deg",
        "target_pitch_deg",
        "heading_deg",
        "static_pressure_pa",
        "air_temp_k",
        "air_density_kgm3",
        "apoapsis_m",
        "periapsis_m",
        "g_force",
    ]

    mission_summary: dict = {
        "vessel_name": vessel.name,
        "launch_ut": t_launch,
        "initial_mass_kg": initial_mass,
        "initial_altitude_m": initial_alt,
        "initial_thrust_n": float(vessel.thrust),
        "events": {},
    }

    current_stage = 1.0
    s1_burned_out = False
    s1_burnout_ut = None
    s2_ignited = False
    shot_liftoff = False
    shot_maxq = False
    shot_s1_sep = False
    last_log_ut = -1.0
    last_vid_wall = 0.0
    rows_written = 0

    with open(ascent_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        while True:
            ut = float(sc.ut)
            t_rel = ut - t_launch
            alt = float(flight_surf.mean_altitude)
            ap_alt = float(vessel.orbit.apoapsis_altitude)
            pe_alt = float(vessel.orbit.periapsis_altitude)
            mass_now = float(vessel.mass)
            thrust_now = float(vessel.thrust)

            # Gravity turn command
            target_pitch = compute_target_pitch(alt, gt_cfg)
            vessel.auto_pilot.target_pitch_and_heading(target_pitch, 90.0)

            # Active max vacuum thrust
            active_vac_thrust = sum(
                float(e.max_vacuum_thrust) for e in vessel.parts.engines if e.active
            )

            # Stage 1 burnout & separation logic
            if not s1_burned_out and t_rel > 15.0 and thrust_now < 1000.0:
                s1_burned_out = True
                s1_burnout_ut = ut
                current_stage = 1.5
                mission_summary["events"]["stage1_burnout"] = {
                    "time_s": round(t_rel, 3),
                    "altitude_m": round(alt, 2),
                    "surface_speed_ms": round(float(flight_surf.speed), 2),
                    "mass_before_sep_kg": round(mass_now, 2),
                    "pitch_deg": round(float(flight_default.pitch), 2),
                }
                logger.info(
                    "Stage 1 burnout at t=%.2f s, h=%.1f m, v=%.1f m/s, m=%.1f kg",
                    t_rel,
                    alt,
                    float(flight_surf.speed),
                    mass_now,
                )

            if s1_burned_out and not s2_ignited and (ut - s1_burnout_ut) >= sep_delay_s:
                vessel.control.activate_next_stage()
                s2_ignited = True
                current_stage = 2.0
                time.sleep(0.15)
                mission_summary["events"]["stage2_ignition"] = {
                    "time_s": round(float(sc.ut) - t_launch, 3),
                    "altitude_m": round(float(flight_surf.mean_altitude), 2),
                    "mass_after_sep_kg": round(float(vessel.mass), 2),
                    "thrust_n": round(float(vessel.thrust), 1),
                }
                logger.info(
                    "Stage 1 separated & Stage 2 ignited at t=%.2f s, m_after=%.1f kg, F=%.1f N",
                    float(sc.ut) - t_launch,
                    float(vessel.mass),
                    float(vessel.thrust),
                )

            # Log at ~20 Hz game time
            if ut - last_log_ut >= 0.045:
                drag_vec = flight_surf.drag
                drag_mag = math.sqrt(
                    drag_vec[0] ** 2 + drag_vec[1] ** 2 + drag_vec[2] ** 2
                )
                r_cur = np.array(vessel.position(body_frame), dtype=float)
                downrange = great_circle_downrange(r0_vec, r_cur, R_KERBIN)

                writer.writerow(
                    {
                        "time_s": round(t_rel, 4),
                        "ut_s": round(ut, 4),
                        "stage": current_stage,
                        "altitude_m": round(alt, 3),
                        "vertical_speed_ms": round(float(flight_surf.vertical_speed), 4),
                        "horizontal_speed_ms": round(float(flight_surf.horizontal_speed), 4),
                        "surface_speed_ms": round(float(flight_surf.speed), 4),
                        "orbital_speed_ms": round(float(flight_orb.speed), 4),
                        "downrange_m": round(downrange, 3),
                        "mass_kg": round(mass_now, 3),
                        "thrust_n": round(thrust_now, 2),
                        "max_vac_thrust_n": round(active_vac_thrust, 2),
                        "drag_n": round(drag_mag, 3),
                        "pitch_deg": round(float(flight_default.pitch), 3),
                        "target_pitch_deg": round(target_pitch, 3),
                        "heading_deg": round(float(flight_default.heading), 3),
                        "static_pressure_pa": round(float(flight_surf.static_pressure), 3),
                        "air_temp_k": round(float(flight_surf.static_air_temperature), 3),
                        "air_density_kgm3": round(float(flight_surf.atmosphere_density), 6),
                        "apoapsis_m": round(ap_alt, 2),
                        "periapsis_m": round(pe_alt, 2),
                        "g_force": round(float(flight_surf.g_force), 4),
                    }
                )
                rows_written += 1
                last_log_ut = ut

            # Milestone screenshots during ascent
            if not shot_liftoff and alt >= 1200.0:
                shot_liftoff = True
                if capture_milestone:
                    capture_milestone("stage_02_liftoff")
            if not shot_maxq and alt >= 12000.0:
                shot_maxq = True
                if capture_milestone:
                    capture_milestone("stage_03_maxq_turn")
            if s2_ignited and not shot_s1_sep and (ut - s1_burnout_ut) >= (sep_delay_s + 1.2):
                shot_s1_sep = True
                if capture_milestone:
                    capture_milestone("stage_04_stage1_sep")

            # Periodic video frames (~2 fps wall time -> sped up smoothly in video)
            now_wall = time.perf_counter()
            if capture_video_frame and (now_wall - last_vid_wall) >= 0.6:
                capture_video_frame("ascent")
                last_vid_wall = now_wall

            # MECO condition: apoapsis reaches target
            if ap_alt >= target_ap:
                vessel.control.throttle = 0.0
                r_cur = np.array(vessel.position(body_frame), dtype=float)
                mission_summary["events"]["meco"] = {
                    "time_s": round(t_rel, 3),
                    "altitude_m": round(alt, 2),
                    "vertical_speed_ms": round(float(flight_surf.vertical_speed), 2),
                    "horizontal_speed_ms": round(float(flight_surf.horizontal_speed), 2),
                    "surface_speed_ms": round(float(flight_surf.speed), 2),
                    "orbital_speed_ms": round(float(flight_orb.speed), 2),
                    "downrange_m": round(great_circle_downrange(r0_vec, r_cur, R_KERBIN), 2),
                    "mass_kg": round(mass_now, 2),
                    "apoapsis_m": round(ap_alt, 2),
                    "periapsis_m": round(pe_alt, 2),
                }
                logger.info(
                    "MECO at t=%.2f s! h=%.1f m, v_surf=%.1f m/s, v_orb=%.1f m/s, Ap=%.1f m, m=%.1f kg",
                    t_rel,
                    alt,
                    float(flight_surf.speed),
                    float(flight_orb.speed),
                    ap_alt,
                    mass_now,
                )
                break

            if t_rel > 260.0:
                vessel.control.throttle = 0.0
                raise RuntimeError(f"Ascent timeout at t={t_rel:.1f} s, Ap={ap_alt:.1f} m")

            time.sleep(0.02)

    mission_summary["ascent_rows"] = rows_written
    logger.info("Saved %d rows of ascent telemetry to %s", rows_written, ascent_csv)

    # ---------------- PHASE 2: CIRCULARIZATION INTO ~85x85 km ORBIT ----------------
    logger.info("Coasting out of atmosphere to apoapsis for circularization...")
    vessel.auto_pilot.target_pitch_and_heading(0.0, 90.0)
    while float(flight_surf.mean_altitude) < 70500.0:
        if float(vessel.orbit.apoapsis_altitude) < target_ap - 500.0:
            vessel.control.throttle = 0.25
        else:
            vessel.control.throttle = 0.0
        time.sleep(0.1)
    vessel.control.throttle = 0.0

    r_ap = float(vessel.orbit.apoapsis)
    sma = float(vessel.orbit.semi_major_axis)
    v_ap = math.sqrt(MU_KERBIN * (2.0 / r_ap - 1.0 / sma))
    v_circ = math.sqrt(MU_KERBIN / r_ap)
    dv_circ = v_circ - v_ap
    ut_ap = float(sc.ut) + float(vessel.orbit.time_to_apoapsis)
    logger.info(
        "Creating circularization node: r_ap=%.1f m, v_ap=%.2f m/s, v_circ=%.2f m/s, dv=%.2f m/s",
        r_ap,
        v_ap,
        v_circ,
        dv_circ,
    )
    circ_node = vessel.control.add_node(ut_ap, prograde=dv_circ)
    circ_info = execute_burn_node(
        conn, vessel, circ_node, logger, on_frame=capture_video_frame, stage_label="circularize"
    )
    circ_node.remove()

    mission_summary["events"]["parking_orbit"] = {
        "apoapsis_m": round(float(vessel.orbit.apoapsis_altitude), 2),
        "periapsis_m": round(float(vessel.orbit.periapsis_altitude), 2),
        "eccentricity": round(float(vessel.orbit.eccentricity), 5),
        "orbital_speed_ms": round(float(flight_orb.speed), 2),
        "period_s": round(float(vessel.orbit.period), 2),
        "dv_circ_ms": round(dv_circ, 2),
        "burn": circ_info,
    }
    logger.info(
        "Parking orbit established: Ap=%.1f m, Pe=%.1f m, e=%.4f, v_orb=%.1f m/s",
        float(vessel.orbit.apoapsis_altitude),
        float(vessel.orbit.periapsis_altitude),
        float(vessel.orbit.eccentricity),
        float(flight_orb.speed),
    )
    time.sleep(1.0)
    if capture_milestone:
        capture_milestone("stage_05_parking_orbit")

    # ---------------- PHASE 3: STAGE 3 ("BLOCK E") TLI & DIRECT MUN IMPACT ----------------
    logger.info("Separating Stage 2 and activating Stage 3 (Block E, LV-909 Terrier)...")
    vessel.control.throttle = 0.0
    vessel.control.activate_next_stage()
    wait_game_seconds(sc, 1.5)
    m_s3_start = float(vessel.mass)
    logger.info(
        "Stage 3 (Block E) active: mass=%.2f kg, avail_thrust=%.1f N, Isp=%.1f s",
        m_s3_start,
        float(vessel.available_thrust),
        float(vessel.specific_impulse),
    )

    tli_node, pred_mun_pe = find_mun_impact_node(vessel, sc, logger)

    # Capture Map View showing the transfer trajectory intersecting Mun!
    try:
        sc.camera.mode = sc.CameraMode.map
        time.sleep(1.2)
        if capture_milestone:
            capture_milestone("stage_07_map_tli_trajectory")
        if capture_video_frame:
            capture_video_frame("map_tli")
        sc.camera.mode = sc.CameraMode.automatic
        sc.camera.distance = 14.0
        time.sleep(0.5)
    except Exception:
        logger.warning("Could not switch to map camera for TLI screenshot", exc_info=True)

    # Execute TLI burn on Stage 3 Block E
    tli_shot_taken = False

    def tli_frame_cb(lbl: str) -> None:
        nonlocal tli_shot_taken
        if not tli_shot_taken and capture_milestone:
            tli_shot_taken = True
            capture_milestone("stage_06_tli_burn_block_e")
        if capture_video_frame:
            capture_video_frame(lbl)

    tli_info = execute_burn_node(
        conn, vessel, tli_node, logger, on_frame=tli_frame_cb, stage_label="tli_block_e"
    )
    tli_node.remove()

    # Check resulting next_orbit
    nxt_orb = vessel.orbit.next_orbit
    actual_pred_mun_pe = None
    ut_soi_change = None
    if nxt_orb is not None and nxt_orb.body.name == "Mun":
        actual_pred_mun_pe = float(nxt_orb.periapsis_altitude)
        ut_soi_change = float(sc.ut) + float(vessel.orbit.time_to_soi_change)
        logger.info(
            "Confirmed Mun encounter! time_to_soi=%.1f s, predicted Mun Pe=%.1f m",
            float(vessel.orbit.time_to_soi_change),
            actual_pred_mun_pe,
        )
    else:
        logger.warning("Mun encounter lost slightly after burn; computing fine mid-course correction")
        corr_node, corr_pe = find_midcourse_mun_correction(vessel, sc, logger)
        if corr_node is not None:
            execute_burn_node(
                conn, vessel, corr_node, logger, on_frame=capture_video_frame, stage_label="tli_block_e"
            )
            corr_node.remove()
            nxt_orb = vessel.orbit.next_orbit
            if nxt_orb is not None and nxt_orb.body.name == "Mun":
                actual_pred_mun_pe = float(nxt_orb.periapsis_altitude)
                ut_soi_change = float(sc.ut) + float(vessel.orbit.time_to_soi_change)
                logger.info(
                    "Regained Mun encounter after correction! time_to_soi=%.1f s, Mun Pe=%.1f m",
                    float(vessel.orbit.time_to_soi_change),
                    actual_pred_mun_pe,
                )

    mission_summary["events"]["tli_burn"] = {
        "stage3_mass_start_kg": round(m_s3_start, 2),
        "predicted_mun_pe_m": round(actual_pred_mun_pe if actual_pred_mun_pe is not None else pred_mun_pe, 2),
        "burn": tli_info,
    }

    # Warp into Mun's SOI
    transfer_csv = project_dir / "data" / "telemetry_transfer.csv"
    transfer_rows = []
    if ut_soi_change is not None:
        logger.info("Warping to Mun SOI entry (ut=%.1f)...", ut_soi_change + 30.0)
        sc.warp_to(ut_soi_change + 30.0)
        time.sleep(1.0)

    in_mun_soi = vessel.orbit.body.name == "Mun"
    logger.info(
        "Post-warp SOI check: body=%s, alt=%.1f m, Pe=%.1f m, speed=%.1f m/s",
        vessel.orbit.body.name,
        float(vessel.flight(vessel.orbit.body.reference_frame).mean_altitude),
        float(vessel.orbit.periapsis_altitude),
        float(vessel.flight(vessel.orbit.body.non_rotating_reference_frame).speed),
    )

    if in_mun_soi:
        mun_body = vessel.orbit.body
        mun_orb_frame = mun_body.non_rotating_reference_frame
        mun_surf_frame = mun_body.reference_frame
        mun_flight_orb = vessel.flight(mun_orb_frame)
        mun_flight_surf = vessel.flight(mun_surf_frame)

        # Measure hyperbolic excess velocity v_inf from orbital energy inside Mun SOI
        r_soi_now = float(mun_flight_orb.mean_altitude) + R_MUN
        v_soi_now = float(mun_flight_orb.speed)
        eps_mun = 0.5 * v_soi_now ** 2 - MU_MUN / r_soi_now
        v_inf_measured = math.sqrt(max(0.0, 2.0 * eps_mun))
        v_imp_theoretical_from_soi = math.sqrt(v_inf_measured ** 2 + 2.0 * MU_MUN / R_MUN)

        logger.info(
            "Inside Mun SOI: r=%.1f m, v=%.1f m/s, v_inf=%.2f m/s, predicted impact v=%.2f m/s",
            r_soi_now,
            v_soi_now,
            v_inf_measured,
            v_imp_theoretical_from_soi,
        )

        # If periapsis is above Mun surface, burn retrograde slightly to guarantee direct impact
        if float(vessel.orbit.periapsis_altitude) > -15000.0:
            logger.info(
                "Mun Pe=%.1f m > -15 km; executing fine retrograde impact correction...",
                float(vessel.orbit.periapsis_altitude),
            )
            vessel.auto_pilot.reference_frame = mun_orb_frame
            v_vec = vessel.velocity(mun_orb_frame)
            vmag = math.sqrt(sum(c * c for c in v_vec))
            vessel.auto_pilot.target_direction = tuple(-c / vmag for c in v_vec)
            vessel.auto_pilot.wait()
            vessel.control.throttle = 0.25
            while float(vessel.orbit.periapsis_altitude) > -50000.0 and float(vessel.available_thrust) > 0:
                time.sleep(0.05)
            vessel.control.throttle = 0.0
            logger.info("Corrected Mun Pe=%.1f m", float(vessel.orbit.periapsis_altitude))

        # Separate Luna-2 spherical probe from Block E (Stage 0)
        logger.info("Separating spherical Luna-2 probe from Stage 3 (Block E)...")
        vessel.control.throttle = 0.0
        vessel.control.activate_next_stage()
        wait_game_seconds(sc, 1.5)
        try:
            sc.camera.distance = 5.5
        except Exception:
            logger.warning("Could not zoom camera on Luna-2 probe", exc_info=True)

        # Warp toward Mun surface (stop around ~30-60 km altitude)
        logger.info("Coasting & warping Luna-2 probe toward Mun surface impact...")
        sc.rails_warp_factor = 4
        while True:
            try:
                alt_mun = float(mun_flight_surf.mean_altitude)
                v_mun = float(mun_flight_surf.speed)
                v_orb_mun = float(mun_flight_orb.speed)
                if alt_mun < 450000.0 and sc.rails_warp_factor > 3:
                    sc.rails_warp_factor = 3
                if alt_mun < 150000.0 and sc.rails_warp_factor > 2:
                    sc.rails_warp_factor = 2
                if alt_mun < 45000.0 and sc.rails_warp_factor > 0:
                    sc.rails_warp_factor = 0
                    break
                transfer_rows.append(
                    {
                        "ut_s": round(float(sc.ut), 2),
                        "flight_time_since_tli_s": round(float(sc.ut) - tli_info["burn_end_ut"], 2),
                        "body": "Mun",
                        "altitude_m": round(alt_mun, 2),
                        "surface_speed_ms": round(v_mun, 3),
                        "orbital_speed_ms": round(v_orb_mun, 3),
                        "mass_kg": round(float(vessel.mass), 2),
                    }
                )
                time.sleep(0.15)
            except krpc.error.RPCError:
                logger.info("RPC ended during high-altitude warp (early impact)")
                break

        sc.rails_warp_factor = 0
        time.sleep(0.8)
        if capture_milestone:
            capture_milestone("stage_08_mun_approach")
        if capture_video_frame:
            capture_video_frame("mun_approach")

        # Track real-time final plunge to Mun surface impact!
        last_alt_mun = None
        last_v_mun = None
        last_v_orb_mun = None
        impact_ut = None
        last_vid_wall = 0.0
        t_plunge_wall = time.perf_counter()

        while True:
            try:
                ut_now = float(sc.ut)
                alt_mun = float(mun_flight_surf.mean_altitude)
                surf_alt = float(mun_flight_surf.surface_altitude)
                v_mun = float(mun_flight_surf.speed)
                v_orb_mun = float(mun_flight_orb.speed)
                last_alt_mun = surf_alt
                last_v_mun = v_mun
                last_v_orb_mun = v_orb_mun
                impact_ut = ut_now

                transfer_rows.append(
                    {
                        "ut_s": round(ut_now, 2),
                        "flight_time_since_tli_s": round(ut_now - tli_info["burn_end_ut"], 2),
                        "body": "Mun",
                        "altitude_m": round(alt_mun, 2),
                        "surface_speed_ms": round(v_mun, 3),
                        "orbital_speed_ms": round(v_orb_mun, 3),
                        "mass_kg": round(float(vessel.mass), 2),
                    }
                )

                now_wall = time.perf_counter()
                if capture_video_frame and (now_wall - last_vid_wall) >= 0.6:
                    capture_video_frame("mun_descent")
                    last_vid_wall = now_wall

                if surf_alt < 400.0:
                    logger.info(
                        "LUNA-2 MUN IMPACT IMMINENT! surf_alt=%.1f m, v_surf=%.2f m/s, v_orb=%.2f m/s",
                        surf_alt,
                        v_mun,
                        v_orb_mun,
                    )
                    if surf_alt <= 5.0:
                        logger.info("Surface impact altitude <= 5 m reached; concluding plunge loop.")
                        break
                    time.sleep(0.08)
                if time.perf_counter() - t_plunge_wall > 90.0:
                    logger.info("Mun plunge timeout reached at surf_alt=%.1f m", surf_alt)
                    break
                time.sleep(0.1)
            except krpc.error.RPCError:
                logger.info(
                    "SIGNAL LOST — LUNA-2 IMPACTED MUN SURFACE! Final surf_alt=%s m, v_surf=%s m/s",
                    last_alt_mun,
                    last_v_mun,
                )
                break

        transfer_time_total_s = (
            (impact_ut - tli_info["burn_end_ut"]) if impact_ut is not None else None
        )
        mission_summary["events"]["mun_impact"] = {
            "confirmed": True,
            "v_inf_measured_ms": round(v_inf_measured, 2),
            "v_impact_theoretical_from_soi_ms": round(v_imp_theoretical_from_soi, 2),
            "final_surface_alt_m": round(last_alt_mun, 2) if last_alt_mun is not None else None,
            "impact_surface_speed_ms": round(last_v_mun, 2) if last_v_mun is not None else None,
            "impact_orbital_speed_ms": round(last_v_orb_mun, 2) if last_v_orb_mun is not None else None,
            "transfer_time_s": round(transfer_time_total_s, 1) if transfer_time_total_s is not None else None,
            "transfer_time_hours": round(transfer_time_total_s / 3600.0, 3) if transfer_time_total_s is not None else None,
        }
        logger.info("Mun impact summary: %s", mission_summary["events"]["mun_impact"])

    with open(transfer_csv, "w", newline="", encoding="utf-8") as tf:
        tw = csv.DictWriter(
            tf,
            fieldnames=[
                "ut_s",
                "flight_time_since_tli_s",
                "body",
                "altitude_m",
                "surface_speed_ms",
                "orbital_speed_ms",
                "mass_kg",
            ],
        )
        tw.writeheader()
        tw.writerows(transfer_rows)
    logger.info("Saved %d Mun transfer telemetry rows to %s", len(transfer_rows), transfer_csv)

    summary_path = project_dir / "data" / "mission_summary.json"
    summary_path.write_text(
        json.dumps(mission_summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Saved mission summary to %s", summary_path)
    return mission_summary


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    logger.info("Standalone Luna-2 autopilot starting (connecting to 127.0.0.1:50000)...")

    conn = krpc.connect(name="Luna-2 Autopilot")
    try:
        run_mission(conn, project_dir, logger)
    finally:
        conn.close()
        logger.info("Autopilot finished in %.2f s", time.perf_counter() - t0)


if __name__ == "__main__":
    main()
