"""Generator for the 3-stage Vostok-L / Luna-2 rocket (.craft) and exact specs JSON."""

import datetime
import json
import logging
import math
import pathlib
import re
import shutil
import time


LOGGER_NAME = "build_craft"
G0 = 9.80665  # Standard gravity used by KSP ModuleEngines (m/s^2)
LF_DENSITY = 0.005  # tonnes per unit of LiquidFuel in KSP (5 kg/unit)
OX_DENSITY = 0.005  # tonnes per unit of Oxidizer in KSP (5 kg/unit)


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


def parse_part_cfg(cfg_path: pathlib.Path, logger: logging.Logger) -> dict:
    """Parse key physical and attachment fields from a KSP part .cfg file."""
    txt = cfg_path.read_text(encoding="utf-8", errors="replace")
    name_m = re.search(r"(?m)^\s*name\s*=\s*(\S+)", txt)
    mass_m = re.search(r"(?m)^\s*mass\s*=\s*([0-9.\-]+)", txt)
    rescale_m = re.search(r"(?m)^\s*rescaleFactor\s*=\s*([0-9.\-]+)", txt)
    scale_m = re.search(r"(?m)^\s*scale\s*=\s*([0-9.\-]+)", txt)
    top_m = re.search(r"(?m)^\s*node_stack_top\s*=\s*([^\r\n]+)", txt)
    bot_m = re.search(r"(?m)^\s*node_stack_bottom\s*=\s*([^\r\n]+)", txt)
    thrust_m = re.search(r"(?m)^\s*maxThrust\s*=\s*([0-9.\-]+)", txt)

    rescale = float(rescale_m.group(1)) if rescale_m else 1.25
    scale = float(scale_m.group(1)) if scale_m else 1.0
    # In KSP, node_stack coordinates are scaled by rescaleFactor (default 1.25 if omitted,
    # explicitly 1.0 for all modern Squad parts we use).

    def parse_node_y(match: re.Match | None) -> float | None:
        if not match:
            return None
        vals = [v.strip() for v in match.group(1).split(",")]
        return float(vals[1]) * rescale

    isp_vac = None
    isp_sl = None
    atm_m = re.search(r"atmosphereCurve\s*\{([^}]*)\}", txt, re.S)
    if atm_m:
        for km in re.finditer(r"(?m)^\s*key\s*=\s*([0-9.]+)\s+([0-9.]+)", atm_m.group(1)):
            p_atm = float(km.group(1))
            isp_val = float(km.group(2))
            if abs(p_atm - 0.0) < 1e-6:
                isp_vac = isp_val
            elif abs(p_atm - 1.0) < 1e-6:
                isp_sl = isp_val

    resources = []
    for rm in re.finditer(r"RESOURCE\s*\{([^}]*)\}", txt, re.S):
        block = rm.group(1)
        rn = re.search(r"(?m)^\s*name\s*=\s*(\S+)", block)
        ra = re.search(r"(?m)^\s*amount\s*=\s*([0-9.]+)", block)
        rmax = re.search(r"(?m)^\s*maxAmount\s*=\s*([0-9.]+)", block)
        if rn and ra and rmax:
            resources.append(
                {
                    "name": rn.group(1),
                    "amount": float(ra.group(1)),
                    "maxAmount": float(rmax.group(1)),
                }
            )

    info = {
        "cfg_name": name_m.group(1) if name_m else cfg_path.stem,
        "craft_name": (name_m.group(1) if name_m else cfg_path.stem).replace("_", "."),
        "mass_t": float(mass_m.group(1)) if mass_m else 0.0,
        "scale": scale,
        "rescaleFactor": rescale,
        "top_y": parse_node_y(top_m),
        "bot_y": parse_node_y(bot_m),
        "max_thrust_kn": float(thrust_m.group(1)) if thrust_m else 0.0,
        "isp_vac_s": isp_vac,
        "isp_sl_s": isp_sl,
        "resources": resources,
        "cfg_path": str(cfg_path),
    }
    logger.info(
        "Parsed part %s -> craft=%s, dry=%.3f t, top_y=%s, bot_y=%s, thrust=%.1f kN",
        info["cfg_name"],
        info["craft_name"],
        info["mass_t"],
        info["top_y"],
        info["bot_y"],
        info["max_thrust_kn"],
    )
    return info


def scan_parts(ksp_dir: pathlib.Path, needed: set[str], logger: logging.Logger) -> dict[str, dict]:
    parts_root = ksp_dir / "GameData" / "Squad" / "Parts"
    found: dict[str, dict] = {}
    for cfg in parts_root.rglob("*.cfg"):
        try:
            txt = cfg.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"(?m)^\s*name\s*=\s*(\S+)", txt)
            if m and m.group(1) in needed:
                found[m.group(1)] = parse_part_cfg(cfg, logger)
        except Exception:
            logger.warning("Could not read part cfg %s", cfg, exc_info=True)
    missing = needed - set(found.keys())
    if missing:
        raise RuntimeError(f"Missing required KSP parts in Squad/Parts: {sorted(missing)}")
    return found


def format_part_block(p: dict) -> str:
    lines = [
        "PART",
        "{",
        f"\tpart = {p['uid']}",
        "\tpartName = Part",
        f"\tpersistentId = {p['persistent_id']}",
        f"\tpos = 0,{p['pos_y']:.7f},0",
        "\tattPos = 0,0,0",
        f"\tattPos0 = 0,{p['att_pos0_y']:.7f},0",
        "\trot = 0,0,0,1",
        "\tattRot = 0,0,0,1",
        "\tattRot0 = 0,0,0,1",
        "\tmir = 1,1,1",
        "\tsymMethod = Radial",
        "\tautostrutMode = Off",
        "\trigidAttachment = False",
        f"\tistg = {p['istg']}",
        "\tresPri = 0",
        f"\tdstg = {p['dstg']}",
        f"\tsidx = {p['sidx']}",
        f"\tsqor = {p['sqor']}",
        f"\tsepI = {p['sepI']}",
        "\tattm = 0",
        "\tmodCost = 0",
        "\tmodMass = 0",
        "\tmodSize = 0,0,0",
    ]
    for child_uid in p["links"]:
        lines.append(f"\tlink = {child_uid}")
    for att_line in p["attN"]:
        lines.append(f"\tattN = {att_line}")
    lines.extend(
        [
            "\tEVENTS",
            "\t{",
            "\t}",
            "\tACTIONS",
            "\t{",
            "\t}",
            "\tPARTDATA",
            "\t{",
            "\t}",
        ]
    )
    for res in p["resources"]:
        lines.extend(
            [
                "\tRESOURCE",
                "\t{",
                f"\t\tname = {res['name']}",
                f"\t\tamount = {res['amount']}",
                f"\t\tmaxAmount = {res['maxAmount']}",
                "\t\tflowState = True",
                "\t\tisTweakable = True",
                "\t\thideFlow = False",
                "\t\tisVisible = True",
                "\t\tflowMode = Both",
                "\t}",
            ]
        )
    lines.append("}")
    return "\n".join(lines)


def build_vostok_luna2(
    parts_db: dict[str, dict], logger: logging.Logger
) -> tuple[str, dict]:
    """Assemble the 3-stage axial Vostok-L / Luna-2 craft and compute exact specs."""
    # Tree rooted at probeCoreHex_v2 (index 0):
    # - Above root: probeCoreSphere_v2 (Stayputnik spherical Soviet Luna-2 probe)
    # - Below root (linear axial chain downward):
    #   advSasModule -> batteryBank -> Decoupler_1 (Stage 0) ->
    #   fuelTank (FL-T400, Stage 3 Block E) -> liquidEngine3_v2 (Terrier, Stage 1) ->
    #   Decoupler_1 (Stage 1) -> largeAdapter (1.25m->2.5m) ->
    #   Rockomax16_BW (X200-16, Stage 2) -> liquidEngine2-2_v2 (Poodle, Stage 2) ->
    #   Decoupler_2 (Stage 2) ->
    #   Rockomax32_BW (X200-32, Stage 1) -> engineLargeSkipper_v2 (Skipper, Stage 3)
    #
    # Note on KSP staging numbers (istg):
    # Stage 3 fires 1st: Skipper (Stage 1 booster ignition)
    # Stage 2 fires 2nd: Decoupler_2 + Poodle (Stage 1 sep + Stage 2 ignition)
    # Stage 1 fires 3rd: lower Decoupler_1 + Terrier (Stage 2 sep + Stage 3 Block E ignition)
    # Stage 0 fires 4th: upper Decoupler_1 (Luna-2 probe separation from Block E)

    spec_list = [
        # (key, cfg_name, parent_key, attach_side_on_parent, istg, dstg, sidx, sqor, sepI, logical_stage)
        ("root_hex", "probeCoreHex_v2", None, None, -1, 0, -1, -1, -1, "payload"),
        ("luna_sphere", "probeCoreSphere_v2", "root_hex", "top", -1, 0, -1, -1, -1, "payload"),
        ("payload_rw", "advSasModule", "root_hex", "bottom", -1, 0, -1, -1, -1, "payload"),
        ("payload_bat", "batteryBank", "payload_rw", "bottom", -1, 0, -1, -1, -1, "payload"),
        ("dec_payload", "Decoupler_1", "payload_bat", "bottom", 0, 1, 0, 0, 0, "stage3"),
        ("s3_tank", "fuelTank", "dec_payload", "bottom", -1, 2, -1, -1, -1, "stage3"),
        ("s3_engine", "liquidEngine3_v2", "s3_tank", "bottom", 1, 2, 1, 1, -1, "stage3"),
        ("dec_s2", "Decoupler_1", "s3_engine", "bottom", 1, 3, 0, 1, 1, "stage2"),
        ("s2_adapter", "largeAdapter", "dec_s2", "bottom", -1, 4, -1, -1, -1, "stage2"),
        ("s2_tank", "Rockomax16_BW", "s2_adapter", "bottom", -1, 4, -1, -1, -1, "stage2"),
        ("s2_engine", "liquidEngine2-2_v2", "s2_tank", "bottom", 2, 4, 1, 2, -1, "stage2"),
        ("dec_s1", "Decoupler_2", "s2_engine", "bottom", 2, 5, 0, 2, 2, "stage1"),
        ("s1_tank", "Rockomax32_BW", "dec_s1", "bottom", -1, 6, -1, -1, -1, "stage1"),
        ("s1_engine", "engineLargeSkipper_v2", "s1_tank", "bottom", 3, 6, 0, 3, -1, "stage1"),
    ]

    nodes: dict[str, dict] = {}
    base_id = 4294500000
    root_y = 20.0  # Comfortable VAB height; KSP auto-places on launchpad ground

    for idx, (key, cfg_name, parent_key, side, istg, dstg, sidx, sqor, sepI, lstage) in enumerate(spec_list):
        pinfo = parts_db[cfg_name]
        uid = f"{pinfo['craft_name']}_{base_id - idx * 100}"
        pid = 10000000 + idx * 137

        if parent_key is None:
            pos_y = root_y
            att_pos0_y = root_y
        else:
            parent = nodes[parent_key]
            p_cfg = parts_db[parent["cfg_name"]]
            if side == "top":
                # Child's bottom connects to parent's top
                dy = p_cfg["top_y"] - pinfo["bot_y"]
                pos_y = parent["pos_y"] + dy
                att_pos0_y = dy
            else:
                # Child's top connects to parent's bottom
                dy = p_cfg["bot_y"] - pinfo["top_y"]
                pos_y = parent["pos_y"] + dy
                att_pos0_y = dy

        node = {
            "key": key,
            "cfg_name": cfg_name,
            "uid": uid,
            "persistent_id": pid,
            "pos_y": pos_y,
            "att_pos0_y": att_pos0_y,
            "istg": istg,
            "dstg": dstg,
            "sidx": sidx,
            "sqor": sqor,
            "sepI": sepI,
            "logical_stage": lstage,
            "links": [],
            "attN": [],
            "resources": pinfo["resources"],
        }
        nodes[key] = node

        if parent_key is not None:
            parent = nodes[parent_key]
            p_cfg = parts_db[parent["cfg_name"]]
            parent["links"].append(uid)
            if side == "top":
                parent["attN"].append(f"top,{uid}_0|{p_cfg['top_y']:.7f}|0")
                node["attN"].append(f"bottom,{parent['uid']}_0|{pinfo['bot_y']:.7f}|0")
            else:
                parent["attN"].append(f"bottom,{uid}_0|{p_cfg['bot_y']:.7f}|0")
                node["attN"].append(f"top,{parent['uid']}_0|{pinfo['top_y']:.7f}|0")

    # Compute overall rocket height and exact masses per stage
    min_y = min(
        n["pos_y"] + (parts_db[n["cfg_name"]]["bot_y"] or 0.0) for n in nodes.values()
    )
    max_y = max(
        n["pos_y"] + (parts_db[n["cfg_name"]]["top_y"] or 0.35) for n in nodes.values()
    )
    total_height = max_y - min_y

    header = "\n".join(
        [
            "ship = Luna2_VostokL",
            "version = 1.12.3",
            "description = Three-stage Vostok-L (8K72) analogue carrying Luna-2 (E-1) spherical probe for VARKT MAI project.",
            "type = VAB",
            f"size = 2.5,{total_height:.4f},2.5",
            "steamPublishedFileId = 0",
            "persistentId = 2708599901",
            "rot = 0,0,0,1",
            "missionFlag = Squad/Flags/default",
            "vesselType = Probe",
        ]
    )
    part_blocks = [format_part_block(nodes[s[0]]) for s in spec_list]
    craft_text = header + "\n" + "\n".join(part_blocks) + "\n"

    # Compute exact mass budget from .cfg files
    stage_masses = {
        "payload": {"dry_kg": 0.0, "fuel_kg": 0.0, "parts": []},
        "stage3": {"dry_kg": 0.0, "fuel_kg": 0.0, "parts": []},
        "stage2": {"dry_kg": 0.0, "fuel_kg": 0.0, "parts": []},
        "stage1": {"dry_kg": 0.0, "fuel_kg": 0.0, "parts": []},
    }
    for s in spec_list:
        key, cfg_name, *_rest, lstage = s
        pinfo = parts_db[cfg_name]
        dry_kg = pinfo["mass_t"] * 1000.0
        fuel_kg = 0.0
        for r in pinfo["resources"]:
            if r["name"] == "LiquidFuel":
                fuel_kg += r["amount"] * LF_DENSITY * 1000.0
            elif r["name"] == "Oxidizer":
                fuel_kg += r["amount"] * OX_DENSITY * 1000.0
        stage_masses[lstage]["dry_kg"] += dry_kg
        stage_masses[lstage]["fuel_kg"] += fuel_kg
        stage_masses[lstage]["parts"].append(cfg_name)

    m_payload = stage_masses["payload"]["dry_kg"]
    m_s3_dry = stage_masses["stage3"]["dry_kg"]
    m_s3_fuel = stage_masses["stage3"]["fuel_kg"]
    m_s2_dry = stage_masses["stage2"]["dry_kg"]
    m_s2_fuel = stage_masses["stage2"]["fuel_kg"]
    m_s1_dry = stage_masses["stage1"]["dry_kg"]
    m_s1_fuel = stage_masses["stage1"]["fuel_kg"]

    m0_total = m_payload + m_s3_dry + m_s3_fuel + m_s2_dry + m_s2_fuel + m_s1_dry + m_s1_fuel
    m0_after_s1 = m_payload + m_s3_dry + m_s3_fuel + m_s2_dry + m_s2_fuel
    m0_after_s2 = m_payload + m_s3_dry + m_s3_fuel

    def engine_spec(cfg_name: str) -> dict:
        e = parts_db[cfg_name]
        f_vac = e["max_thrust_kn"] * 1000.0
        isp_vac = e["isp_vac_s"]
        isp_sl = e["isp_sl_s"]
        f_sl = f_vac * (isp_sl / isp_vac)
        mdot = f_vac / (isp_vac * G0)
        return {
            "part_name": cfg_name,
            "thrust_vac_n": f_vac,
            "thrust_sl_n": f_sl,
            "isp_vac_s": isp_vac,
            "isp_sl_s": isp_sl,
            "mdot_kg_s": mdot,
        }

    e1 = engine_spec("engineLargeSkipper_v2")
    e2 = engine_spec("liquidEngine2-2_v2")
    e3 = engine_spec("liquidEngine3_v2")

    burn_t1 = m_s1_fuel / e1["mdot_kg_s"]
    burn_t2 = m_s2_fuel / e2["mdot_kg_s"]
    burn_t3 = m_s3_fuel / e3["mdot_kg_s"]

    dv1_vac = e1["isp_vac_s"] * G0 * math.log(m0_total / (m0_total - m_s1_fuel))
    dv2_vac = e2["isp_vac_s"] * G0 * math.log(m0_after_s1 / (m0_after_s1 - m_s2_fuel))
    dv3_vac = e3["isp_vac_s"] * G0 * math.log(m0_after_s2 / (m0_after_s2 - m_s3_fuel))
    twr_sl = e1["thrust_sl_n"] / (m0_total * 9.81)

    diameter_m = 2.5
    cross_section_m2 = math.pi * (diameter_m / 2.0) ** 2

    specs = {
        "ship_name": "Luna2_VostokL",
        "ksp_version": "1.12.3",
        "total_height_m": round(total_height, 3),
        "core_diameter_m": diameter_m,
        "cross_section_m2": round(cross_section_m2, 5),
        "launch_mass_kg": round(m0_total, 2),
        "launch_twr_sl": round(twr_sl, 4),
        "total_dv_vac_ms": round(dv1_vac + dv2_vac + dv3_vac, 1),
        "payload": {
            "name": "АМС «Луна-2» (ПС-1 + контроллер + гиродин + АКБ)",
            "mass_kg": round(m_payload, 2),
            "parts": stage_masses["payload"]["parts"],
        },
        "stage1": {
            "name": "1-я ступень (Стартовый блок РН «Восток-Л»)",
            "dry_mass_kg": round(m_s1_dry, 2),
            "fuel_mass_kg": round(m_s1_fuel, 2),
            "wet_mass_kg": round(m_s1_dry + m_s1_fuel, 2),
            "initial_vessel_mass_kg": round(m0_total, 2),
            "burn_time_s": round(burn_t1, 4),
            "dv_vac_ms": round(dv1_vac, 1),
            "engine": e1,
            "parts": stage_masses["stage1"]["parts"],
        },
        "stage2": {
            "name": "2-я ступень (Маршевый центральный блок)",
            "dry_mass_kg": round(m_s2_dry, 2),
            "fuel_mass_kg": round(m_s2_fuel, 2),
            "wet_mass_kg": round(m_s2_dry + m_s2_fuel, 2),
            "initial_vessel_mass_kg": round(m0_after_s1, 2),
            "burn_time_s": round(burn_t2, 4),
            "dv_vac_ms": round(dv2_vac, 1),
            "engine": e2,
            "parts": stage_masses["stage2"]["parts"],
        },
        "stage3": {
            "name": "3-я ступень (Разгонный блок «Е» для перелёта к Муне)",
            "dry_mass_kg": round(m_s3_dry, 2),
            "fuel_mass_kg": round(m_s3_fuel, 2),
            "wet_mass_kg": round(m_s3_dry + m_s3_fuel, 2),
            "initial_vessel_mass_kg": round(m0_after_s2, 2),
            "burn_time_s": round(burn_t3, 4),
            "dv_vac_ms": round(dv3_vac, 1),
            "engine": e3,
            "parts": stage_masses["stage3"]["parts"],
        },
        "gravity_turn": {
            "turn_start_altitude_m": 500.0,
            "turn_end_altitude_m": 48000.0,
            "turn_exponent": 0.85,
            "target_apoapsis_m": 85000.0,
            "stage1_sep_delay_s": 0.5,
        },
    }

    logger.info(
        "Built Luna2_VostokL: M0=%.1f kg, TWR_sl=%.3f, H=%.2f m, dv_vac=%.1f m/s "
        "(S1=%.1f s / %.0f m/s, S2=%.1f s / %.0f m/s, S3=%.1f s / %.0f m/s)",
        m0_total,
        twr_sl,
        total_height,
        dv1_vac + dv2_vac + dv3_vac,
        burn_t1,
        dv1_vac,
        burn_t2,
        dv2_vac,
        burn_t3,
        dv3_vac,
    )
    return craft_text, specs


def main() -> None:
    t0 = time.perf_counter()
    project_dir = pathlib.Path(__file__).resolve().parent.parent
    logger = setup_logging(project_dir)
    ksp_dir = pathlib.Path(r"C:\Games\Kerbal Space Program")
    logger.info("Starting build_craft for project=%s, ksp=%s", project_dir, ksp_dir)

    needed = {
        "probeCoreHex_v2",
        "probeCoreSphere_v2",
        "advSasModule",
        "batteryBank",
        "Decoupler_1",
        "Decoupler_2",
        "fuelTank",
        "liquidEngine3_v2",
        "largeAdapter",
        "Rockomax16_BW",
        "liquidEngine2-2_v2",
        "Rockomax32_BW",
        "engineLargeSkipper_v2",
    }

    parts_db = scan_parts(ksp_dir, needed, logger)
    craft_text, specs = build_vostok_luna2(parts_db, logger)

    craft_out = project_dir / "ksp" / "Luna2_VostokL.craft"
    craft_out.write_text(craft_text, encoding="utf-8")
    logger.info("Saved craft file to %s (%d bytes)", craft_out, craft_out.stat().st_size)

    ksp_vab_craft = ksp_dir / "Ships" / "VAB" / "Luna2_VostokL.craft"
    ksp_vab_craft.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(craft_out, ksp_vab_craft)
    logger.info("Copied craft file to KSP VAB: %s", ksp_vab_craft)

    specs_out = project_dir / "data" / "rocket_specs.json"
    specs_out.write_text(json.dumps(specs, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved rocket specs JSON to %s", specs_out)

    logger.info("Completed build_craft in %.2f s", time.perf_counter() - t0)


if __name__ == "__main__":
    main()
