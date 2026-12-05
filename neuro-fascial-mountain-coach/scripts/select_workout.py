#!/usr/bin/env python3
"""Deterministic catalog query, workout/week compiler, and library renderer.

Selects exclusively from assets/exercise-catalog.json governed by assets/ontology-graph.json
and an athlete profile (assets/athlete-profile-example.json or custom JSON + CLI overrides).

Usage:
    python3 scripts/select_workout.py stats
    python3 scripts/select_workout.py query [--category CAT ...] [--master MST-XX] [--block BLK-XX]
                                            [--system SYS-XX] [--sport SPT-XX] [--stage 1|2|3]
                                            [--l5s1 green|yellow|red] [--zero-gym] [--search TEXT]
                                            [--format table|json]
    python3 scripts/select_workout.py build-session [--profile FILE] [--day-type lower|upper|full|recovery|travel|pool]
                                                    [--stage 1|2|3] [--mode MODE] [--season SEASON]
                                                    [--l5s1 green|yellow|red] [--concussion green|yellow_monitor|red_stop]
                                                    [--tendon-flare none|patellar|achilles|proximal_hamstring|rotator_cuff|elbow_forearm]
                                                    [--phenotype viking_stiff|balanced|contortionist_hypermobile]
                                                    [--post-ski-tour] [--elevation-ft INT] [--week 1|2|3|4]
                                                    [--plyo auto|on|off] [--cardio auto|none|zone2|hiit|taper|pool]
                                                    [--seed STR] [--format md|json]
    python3 scripts/select_workout.py build-week [--profile FILE] [--stage 1|2|3] [--mode MODE] [--season SEASON]
                                                 [--l5s1 green|yellow|red] [--concussion green|yellow_monitor|red_stop]
                                                 [--tendon-flare ...] [--phenotype ...] [--week 1|2|3|4]
                                                 [--seed STR] [--format md|json]
    python3 scripts/select_workout.py render-library [--output FILE]
    python3 scripts/select_workout.py self-test
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
ASSETS_DIR = SKILL_DIR / "assets"
REFS_DIR = SKILL_DIR / "references"

DEFAULT_GRAPH = ASSETS_DIR / "ontology-graph.json"
DEFAULT_CATALOG = ASSETS_DIR / "exercise-catalog.json"
DEFAULT_PROFILE = ASSETS_DIR / "athlete-profile-example.json"
DEFAULT_LIBRARY_MD = REFS_DIR / "exercise-library-and-drills.md"

STAGE_STR_TO_INT = {
    "stage_1_foundation": 1,
    "stage_2_capacity": 2,
    "stage_3_peak": 3,
}
STAGE_INT_TO_STR = {v: k for k, v in STAGE_STR_TO_INT.items()}
STAGE_TO_FOCUS = {
    1: "internal",
    2: "external",
    3: "differential",
}
SEASON_PRIMARY_SPORT = {
    "pre_ski_fall": "SPT-SKI",
    "winter_ski": "SPT-SKI",
    "spring_r1_runoff": "SPT-R1",
    "summer_mtb_general": "SPT-MTB",
}

L5S1_ALLOWED = {
    "green": {"red_safe", "yellow_safe", "green_only"},
    "yellow": {"red_safe", "yellow_safe"},
    "red": {"red_safe"},
}
CONCUSSION_ALLOWED = {
    "green": {"red_safe", "yellow_monitor_ok", "green_only"},
    "yellow_monitor": {"red_safe", "yellow_monitor_ok"},
    "red_stop": {"red_safe"},
}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def normalize_equipment(raw_equipment: list[str]) -> set[str]:
    """Map human/profile equipment labels cleanly onto catalog equipment_vocabulary tokens."""
    out: set[str] = set()
    for raw in raw_equipment:
        tok = raw.strip().lower()
        if not tok or tok in ("barefoot_floor_space", "floor", "wall", "chair", "towel", "none"):
            continue
        if tok.startswith("firm_physio_ball") or "physio_ball" in tok or "swiss_ball" in tok:
            out.add("firm_physio_ball")
        elif "slant_board" in tok:
            out.add("slant_board")
            out.add("wedge_or_plates")
        elif "pvc" in tok:
            out.add("pvc_pipe")
        elif "band" in tok:
            out.add("resistance_bands")
        elif "dumbbell" in tok or "kettlebell" in tok:
            out.add("dumbbells_kettlebells")
        elif "pullup" in tok or "chinup" in tok or "pull_up" in tok:
            out.add("pullup_bar")
        elif "treadmill" in tok or "bike" in tok or "hill" in tok or "skierg" in tok or "erg" in tok:
            out.add("incline_treadmill_or_bike_or_hills")
        elif "roller" in tok or "lacrosse" in tok or "tennis" in tok:
            out.add("foam_roller_or_lacrosse_ball")
        elif "med_ball" in tok or "water_bell" in tok:
            out.add("med_ball_or_water_bell")
        elif "box" in tok or "step" in tok:
            out.add("low_box_or_step")
        else:
            out.add(tok)
    return out


def deterministic_tie_score(seed: str, salt: str, ex_id: str) -> float:
    """Return a deterministic float in [0.0, 1.0) for reproducible rotation."""
    digest = hashlib.sha256(f"{seed}|{salt}|{ex_id}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / float(0xFFFFFFFF)


def is_eligible(
    item: dict[str, Any],
    *,
    stage: int,
    l5s1: str,
    concussion: str,
    tendon_flare: str,
    equipment: set[str],
    allow_high_fatigue: bool = True,
    block: str | None = None,
) -> bool:
    if block and block not in item["blocks"]:
        return False
    if item["min_stage"] > stage:
        return False
    if item["l5s1_clearance"] not in L5S1_ALLOWED[l5s1]:
        return False
    if item["concussion_clearance"] not in CONCUSSION_ALLOWED[concussion]:
        return False
    if tendon_flare != "none" and tendon_flare in item.get("tendon_avoid_during", []):
        return False
    if not allow_high_fatigue and item["fatigue_cost"] == "high":
        return False
    req_eq = set(item.get("equipment_required", []))
    if not req_eq.issubset(equipment):
        return False
    return True


ZERO_GYM_FALLBACK_IDS = {
    "EX-POLI-TRAVEL-SPLIT",
    "EX-POLI-TRAVEL-ROW",
    "EX-BANN-STAIRS-HIIT",
}


def score_exercise(
    item: dict[str, Any],
    *,
    stage: int,
    phenotype: str,
    primary_sport: str,
    target_sports: list[str],
    seed: str,
    salt: str,
    prefer_categories: set[str] | None = None,
    prefer_systems: set[str] | None = None,
    tendon_flare: str = "none",
    prefer_loaded: bool = False,
) -> float:
    score = 0.0
    if primary_sport in item["sport_ids"]:
        score += 3.0
    score += 0.6 * sum(1 for s in target_sports if s in item["sport_ids"])
    score += 2.0 * item["phenotype_bias"].get(phenotype, 0)

    # Prefer stage-unlocked upgrades mildly once earned
    if item["min_stage"] == stage and stage > 1:
        score += 1.4
    elif item["min_stage"] < stage:
        score += 0.3

    # When gym gear is available, prevent zero-gym travel fallbacks from beating loaded Poliquin/Bannister staples
    if prefer_loaded:
        if item["id"] in ZERO_GYM_FALLBACK_IDS:
            score -= 5.0
        elif item.get("equipment_required"):
            score += 1.5

    if prefer_categories:
        score += 1.8 * len(prefer_categories & set(item["categories"]))
    if prefer_systems:
        score += 1.5 * len(prefer_systems & set(item["system_ids"]))
    if tendon_flare != "none" and tendon_flare in item.get("tendon_rehab_for", []):
        score += 10.0

    # Controlled deterministic rotation (Merzenich novelty without chaos)
    score += 1.25 * deterministic_tie_score(seed, salt, item["id"])
    return score


def pick_slot(
    exercises: list[dict[str, Any]],
    *,
    block: str,
    slots: list[str],
    used_ids: set[str],
    stage: int,
    l5s1: str,
    concussion: str,
    tendon_flare: str,
    equipment: set[str],
    phenotype: str,
    primary_sport: str,
    target_sports: list[str],
    seed: str,
    salt: str,
    allow_high_fatigue: bool = True,
    prefer_categories: set[str] | None = None,
    prefer_systems: set[str] | None = None,
    require_categories: set[str] | None = None,
    exclude_categories: set[str] | None = None,
    prefer_loaded: bool = False,
) -> dict[str, Any] | None:
    """Deterministically pick primary + backup swap from the eligible catalog pool."""
    pool = [
        e for e in exercises
        if e["id"] not in used_ids
        and e["movement_slot"] in slots
        and (not require_categories or bool(require_categories & set(e["categories"])))
        and (not exclude_categories or not bool(exclude_categories & set(e["categories"])))
        and is_eligible(
            e,
            stage=stage,
            l5s1=l5s1,
            concussion=concussion,
            tendon_flare=tendon_flare,
            equipment=equipment,
            allow_high_fatigue=allow_high_fatigue,
            block=block,
        )
    ]
    # Fallback: relax slot within the same block only if strictly needed (never violate safety/equipment/exclusions)
    if not pool and require_categories:
        pool = [
            e for e in exercises
            if e["id"] not in used_ids
            and bool(require_categories & set(e["categories"]))
            and (not exclude_categories or not bool(exclude_categories & set(e["categories"])))
            and is_eligible(
                e,
                stage=stage,
                l5s1=l5s1,
                concussion=concussion,
                tendon_flare=tendon_flare,
                equipment=equipment,
                allow_high_fatigue=allow_high_fatigue,
                block=block,
            )
        ]
    if not pool:
        return None

    ranked = sorted(
        pool,
        key=lambda e: (
            -score_exercise(
                e,
                stage=stage,
                phenotype=phenotype,
                primary_sport=primary_sport,
                target_sports=target_sports,
                seed=seed,
                salt=salt,
                prefer_categories=prefer_categories,
                prefer_systems=prefer_systems,
                tendon_flare=tendon_flare,
                prefer_loaded=prefer_loaded,
            ),
            e["id"],
        ),
    )
    chosen = ranked[0]
    used_ids.add(chosen["id"])
    backup = ranked[1]["id"] if len(ranked) > 1 else None
    return {
        "exercise": chosen,
        "backup_id": backup,
        "backup_name": ranked[1]["name"] if len(ranked) > 1 else None,
        "eligible_pool_size": len(ranked),
    }


def compile_session(
    catalog: dict[str, Any],
    graph: dict[str, Any],
    profile: dict[str, Any],
    *,
    day_type: str = "lower",
    week: int = 1,
    include_plyo: str = "auto",
    include_cardio: str = "auto",
    post_ski_tour: bool = False,
    seed: str = "week1",
    prior_used_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Deterministically compile a full 6-Block + Block-7 session strictly from catalog EX-* IDs."""
    exercises = catalog["exercises"]
    modifiers = catalog["modifiers"]
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}

    stage = STAGE_STR_TO_INT[profile["stage"]]
    mode = profile["coaching_mode"]
    phenotype = profile["tissue_phenotype"]
    l5s1 = profile["body_state"]["l5s1_traffic_light"]
    tendon_flare = profile["body_state"]["active_tendon_flare"]
    concussion = profile["brain_state"]["concussion_hae_traffic_light"]
    hrv_status = profile["brain_state"]["morning_hrv_status"]
    sleep_h = profile["brain_state"]["avg_sleep_hours"]
    season = profile["colorado_sports"]["active_season"]
    target_sports = profile["colorado_sports"]["target_sport_ids"]
    primary_sport = SEASON_PRIMARY_SPORT.get(season, target_sports[0])
    elevation_ft = max(
        profile["demographics"].get("home_elevation_ft", 5400),
        profile["colorado_sports"].get("upcoming_high_altitude_exposure_ft", 0),
    )
    raw_eq = profile["logistics"].get("equipment", [])
    equipment = normalize_equipment(raw_eq)

    flags: list[str] = []

    # Autoregulation escalations
    effective_l5s1 = l5s1
    if hrv_status == "suppressed_gt_1sd" and effective_l5s1 == "green":
        effective_l5s1 = "yellow"
        flags.append("AUTO-YELLOW: Morning RMSSD suppressed >1 SD below baseline -> shifted to Yellow-Day scaling.")
    if sleep_h < 6.0 and effective_l5s1 == "green":
        effective_l5s1 = "yellow"
        flags.append("AUTO-YELLOW: Sleep <6.0h -> deferring shock/heavy hinges to protect glymphatic & spinal recovery.")
    if mode == "mode_7_yellow_or_tendon_rehab" and effective_l5s1 == "green" and tendon_flare == "none":
        effective_l5s1 = "yellow"
        flags.append("MODE-7: Yellow-Day spine-sparing recovery template active.")
    if mode == "mode_6_travel_zero_gym" or day_type == "travel":
        equipment = set()
        flags.append("MODE-6 TRAVEL: Zero-gym filter enforced (equipment_required == []).")
    if day_type == "pool":
        equipment.add("pool")
        flags.append("POOLWORK MODE: Zero-spinal-load Marinovich Aquakinetics pool template active.")
    if elevation_ft >= 11480:
        flags.append(
            f"RSK-ALT-SYMP ({elevation_ft} ft >= 3,500 m): Mandatory Block 6 vagal 90/90 reset (4s/8s) "
            "and 20-30% cap on high-intensity interval volume (PMC12812737 / PMC6455047)."
        )
    if post_ski_tour:
        flags.append(
            "RSK-SKIMO-FATIGUE (<48h post-ski-tour): Excluding high-fatigue lower-body lifts; "
            "prioritize sleep, nutrition, and vagal recovery rather than foam rolling alone (PMC6277900)."
        )
    if week == 4 or mode == "mode_5_peak_taper":
        flags.append("BANNISTER TAPER / WEEK 4 DELOAD: Volume cut 40-50%, intervals swapped for Scottish Climbing Play Taper + Motor Imagery.")
    if tendon_flare != "none":
        flags.append(
            f"BAAR 3LD TENDON FLARE ({tendon_flare}): Excluding aggravating plyo/heavy loads; "
            "injecting Baar 3LD 30s low-jerk isometric + 15g collagen/50mg Vit C 30-60m pre-load."
        )

    focus_key = STAGE_TO_FOCUS[stage]
    meta = {
        "athlete_id": profile["athlete_id"],
        "stage": stage,
        "stage_label": profile["stage"],
        "coaching_mode": mode,
        "day_type": day_type,
        "week": week,
        "motor_focus": focus_key,
        "tissue_phenotype": phenotype,
        "season": season,
        "primary_sport": primary_sport,
        "target_sports": target_sports,
        "l5s1_effective": effective_l5s1,
        "concussion_status": concussion,
        "tendon_flare": tendon_flare,
        "elevation_ft": elevation_ft,
        "seed": seed,
        "safety_flags": flags,
    }

    # HARD CLINICAL STOP: CONCUSSION RED
    if concussion == "red_stop":
        return {
            "meta": meta,
            "clinical_stop": True,
            "stop_gate": "RSK-TBI",
            "stop_message": (
                "IMMEDIATE CONCUSSION / HAE RED STOP (RSK-TBI): Exit sport, heavy lifting, plyometrics, and high-speed VOR immediately. "
                "Seek qualified concussion clinician evaluation and follow medically supervised graduated return-to-play."
            ),
            "blocks": {
                "BLK-06": [
                    {
                        "exercise": next(e for e in exercises if e["id"] == "EX-VAGAL-9090"),
                        "backup_id": None,
                        "backup_name": None,
                        "eligible_pool_size": 1,
                    }
                ],
                "BLK-07": [
                    {
                        "exercise": next(e for e in exercises if e["id"] == "EX-GLYMPH-SLEEP"),
                        "backup_id": None,
                        "backup_name": None,
                        "eligible_pool_size": 1,
                    }
                ],
            },
            "active_modifiers": [],
            "systems_covered": ["SYS-BRN-AUTONOMIC", "SYS-BRN-GLYMPH", "SYS-BDY-SPINE"],
        }

    # HARD CLINICAL STOP: L5-S1 RED
    if effective_l5s1 == "red":
        red_picks = {
            "BLK-02": [next(e for e in exercises if e["id"] == "EX-HEUS-SIXESS")],
            "BLK-06": [
                next(e for e in exercises if e["id"] == "EX-VAGAL-9090"),
                next(e for e in exercises if e["id"] == "EX-MERZ-IMAGERY"),
            ],
            "BLK-07": [next(e for e in exercises if e["id"] == "EX-GLYMPH-SLEEP")],
        }
        return {
            "meta": meta,
            "clinical_stop": True,
            "stop_gate": "RSK-L5S1",
            "stop_message": (
                "IMMEDIATE L5-S1 RED STOP (RSK-L5S1): Stop all loaded training, hinging, and plyometrics immediately. "
                "Restrict strictly to pain-free short flat walks, 90/90 supine decompression, nasal breathing, and first-person motor imagery; "
                "obtain licensed sports PT / MD evaluation before reloading."
            ),
            "blocks": {
                blk: [
                    {"exercise": e, "backup_id": None, "backup_name": None, "eligible_pool_size": 1}
                    for e in lst
                ]
                for blk, lst in red_picks.items()
            },
            "active_modifiers": [],
            "systems_covered": ["SYS-BDY-SPINE", "SYS-BRN-AUTONOMIC", "SYS-BRN-PLAST", "SYS-BRN-GLYMPH"],
        }

    used_ids: set[str] = set()
    # Soft-discourage reusing drills from earlier in the same week unless pool is small
    soft_avoid = set(prior_used_ids or set())

    has_gym_gear = bool(equipment) and mode != "mode_6_travel_zero_gym" and day_type != "travel"

    def _pick(
        blk: str,
        slots: list[str],
        salt_tag: str,
        allow_high: bool = True,
        pref_cat: set[str] | None = None,
        pref_sys: set[str] | None = None,
        req_cat: set[str] | None = None,
        excl_cat: set[str] | None = None,
        prefer_loaded: bool = False,
    ) -> dict[str, Any] | None:
        # First try avoiding prior_used_ids from earlier in the week for fresh Merzenich novelty
        res = pick_slot(
            exercises,
            block=blk,
            slots=slots,
            used_ids=used_ids | soft_avoid,
            stage=stage,
            l5s1=effective_l5s1,
            concussion=concussion,
            tendon_flare=tendon_flare,
            equipment=equipment,
            phenotype=phenotype,
            primary_sport=primary_sport,
            target_sports=target_sports,
            seed=seed,
            salt=f"{day_type}|w{week}|{salt_tag}",
            allow_high_fatigue=allow_high,
            prefer_categories=pref_cat,
            prefer_systems=pref_sys,
            require_categories=req_cat,
            exclude_categories=excl_cat,
            prefer_loaded=prefer_loaded,
        )
        if res is None:
            res = pick_slot(
                exercises,
                block=blk,
                slots=slots,
                used_ids=used_ids,
                stage=stage,
                l5s1=effective_l5s1,
                concussion=concussion,
                tendon_flare=tendon_flare,
                equipment=equipment,
                phenotype=phenotype,
                primary_sport=primary_sport,
                target_sports=target_sports,
                seed=seed,
                salt=f"{day_type}|w{week}|{salt_tag}",
                allow_high_fatigue=allow_high,
                prefer_categories=pref_cat,
                prefer_systems=pref_sys,
                require_categories=req_cat,
                exclude_categories=excl_cat,
                prefer_loaded=prefer_loaded,
            )
        else:
            used_ids.add(res["exercise"]["id"])
        return res

    def _pick_ordered(
        blk: str,
        slot_tiers: list[list[str]],
        salt_tag: str,
        allow_high: bool = True,
        pref_cat: set[str] | None = None,
        pref_sys: set[str] | None = None,
        req_cat: set[str] | None = None,
        excl_cat: set[str] | None = None,
        prefer_loaded: bool = False,
    ) -> dict[str, Any] | None:
        """Try primary slot tier first; only fall back to secondary tiers if empty."""
        for tier in slot_tiers:
            res = _pick(
                blk,
                tier,
                salt_tag,
                allow_high=allow_high,
                pref_cat=pref_cat,
                pref_sys=pref_sys,
                req_cat=req_cat,
                excl_cat=excl_cat,
                prefer_loaded=prefer_loaded,
            )
            if res is not None:
                return res
        return None

    blocks_out: dict[str, list[dict[str, Any]]] = {f"BLK-0{i}": [] for i in range(1, 8)}

    # --- BLOCK 1: Neuro-Sensory & Cranial Prime (always runs!) ---
    for p in (
        _pick("BLK-01", ["visual"], "b1-vis"),
        _pick("BLK-01", ["vestibular"], "b1-vest"),
        _pick("BLK-01", ["joint_map", "nerve_glide", "cranial_nerve"], "b1-map", pref_cat={"neuro_joint_map", "neuro_nerve_glide"} if day_type in ("upper", "lower") else {"neuro_cranial"}),
    ):
        if p:
            blocks_out["BLK-01"].append(p)
    if day_type in ("lower", "full", "recovery", "travel"):
        p_cog = _pick("BLK-01", ["cognitive_task"], "b1-cog", pref_sys={"SYS-BRN-PLAST"})
        if p_cog:
            blocks_out["BLK-01"].append(p_cog)
    if day_type in ("upper", "full", "travel") or primary_sport in ("SPT-R1", "SPT-MTB"):
        p_cn = _pick("BLK-01", ["cranial_nerve", "nerve_glide"], "b1-cn", pref_cat={"neuro_cranial", "neuro_nerve_glide"})
        if p_cn:
            blocks_out["BLK-01"].append(p_cn)

    # --- BLOCK 2: Foot-to-Glute Tensegrity & Axial Decompression ---
    for p in (
        _pick("BLK-02", ["foot_arch"], "b2-foot1", pref_cat={"foot_tensegrity"}),
        _pick("BLK-02", ["axial_decompression"], "b2-axial", pref_cat={"spine_decompression"}),
    ):
        if p:
            blocks_out["BLK-02"].append(p)
    if day_type in ("lower", "full", "recovery", "pool"):
        p_b2_extra = _pick_ordered("BLK-02", [["hip_pelvic_ball"], ["foot_arch"]], "b2-hip")
        if p_b2_extra:
            blocks_out["BLK-02"].append(p_b2_extra)
    elif day_type == "upper":
        p_b2_hand = _pick_ordered("BLK-02", [["hand_distal"], ["hip_pelvic_ball"]], "b2-hand")
        if p_b2_hand:
            blocks_out["BLK-02"].append(p_b2_hand)

    # --- BLOCK 3: Elasticity, Reactivity & Skill Survival ---
    run_plyo = (
        include_plyo == "on"
        or (
            include_plyo == "auto"
            and effective_l5s1 == "green"
            and concussion == "green"
            and day_type not in ("recovery",)
            and mode != "mode_5_peak_taper"
        )
    )
    if day_type == "pool":
        p_pool = _pick("BLK-03", ["poolwork_reactive"], "b3-pool")
        if p_pool:
            blocks_out["BLK-03"].append(p_pool)
    elif run_plyo:
        if day_type in ("lower", "full", "travel"):
            plyo_tiers = (
                [["plyo_shock"], ["plyo_rebound"], ["plyo_absorption"]] if stage == 3
                else ([["plyo_rebound"], ["plyo_absorption"]] if stage == 2 else [["plyo_absorption"]])
            )
            p1 = _pick_ordered("BLK-03", plyo_tiers, "b3-plyo1", allow_high=(not post_ski_tour and mode != "mode_4_in_season_maintenance"))
            p2 = _pick_ordered("BLK-03", [["cognitive_reactive", "fascial_recoil"], ["plyo_absorption"]], "b3-plyo2", pref_sys={"SYS-BRN-PLAST", "SYS-BDY-FASCIA"})
            for p in (p1, p2):
                if p:
                    blocks_out["BLK-03"].append(p)
        elif day_type == "upper":
            p1 = _pick_ordered("BLK-03", [["ballwork_sequencing", "rotational_power"], ["fascial_recoil"]], "b3-up1")
            p2 = _pick_ordered("BLK-03", [["fascial_recoil"], ["ballwork_sequencing"]], "b3-up2")
            for p in (p1, p2):
                if p:
                    blocks_out["BLK-03"].append(p)
    else:
        # Non-impact fascial/sensory elasticity flow on Yellow/Recovery/Taper/Non-Plyo days (enforces Schleip 48-72h spacing!)
        p_soft = _pick(
            "BLK-03",
            ["fascial_recoil", "ballwork_sequencing"],
            "b3-soft",
            allow_high=False,
            excl_cat={"plyometrics"},
        )
        if p_soft:
            blocks_out["BLK-03"].append(p_soft)

    # --- BLOCK 4: Structural Balance Strength, White-Matter RT, Spine Armor, Neck TBI & Tendon Rehab ---
    allow_high_strength = (
        effective_l5s1 == "green"
        and not post_ski_tour
        and mode not in ("mode_4_in_season_maintenance", "mode_5_peak_taper", "mode_7_yellow_or_tendon_rehab")
        and week != 4
    )

    # Always inject Baar 3LD rehab first when tendon flare is active!
    if tendon_flare != "none":
        p_tnd = _pick(
            "BLK-04",
            ["tendon_rehab"],
            "b4-tendon",
            allow_high=False,
            pref_cat={"tendon_isometric"},
            pref_sys={"SYS-BDY-TENDON"},
        )
        if p_tnd:
            blocks_out["BLK-04"].append(p_tnd)

    if day_type == "pool":
        for tag, slot in (("b4-p1", ["poolwork_strength"]), ("b4-p2", ["poolwork_strength"]), ("b4-p3", ["poolwork_reactive"])):
            p = _pick("BLK-04", slot, tag, allow_high=False)
            if p:
                blocks_out["BLK-04"].append(p)
    elif day_type == "lower":
        slot_plan: list[tuple[str, list[list[str]], set[str] | None, bool]] = [
            ("b4-vmo", [["lower_knee_vmo"]], None, has_gym_gear),
            ("b4-hinge", [["lower_hinge_hamstring"]], None, has_gym_gear),
            ("b4-glute", [["lower_glute"], ["lower_knee_vmo"]], None, has_gym_gear),
            ("b4-core", [["core_carry"]], None, has_gym_gear),
            ("b4-neck", [["neck_tbi_strength"]], {"SYS-BRN-TBI"}, False),
        ]
        for tag, tiers, pref_s, pref_ld in slot_plan:
            p = _pick_ordered("BLK-04", tiers, tag, allow_high=allow_high_strength, pref_sys=pref_s, prefer_loaded=pref_ld)
            if p:
                blocks_out["BLK-04"].append(p)
    elif day_type == "upper":
        slot_plan = [
            ("b4-pull", [["upper_pull"]], None, has_gym_gear),
            ("b4-push", [["upper_push"]], None, has_gym_gear),
            ("b4-fix1", [["upper_fixator_cuff"]], None, has_gym_gear),
            ("b4-fix2", [["upper_forearm_grip"], ["upper_fixator_cuff"]], None, has_gym_gear),
            ("b4-core", [["core_carry"]], None, has_gym_gear),
            ("b4-neck", [["neck_tbi_strength"]], {"SYS-BRN-TBI"}, False),
        ]
        for tag, tiers, pref_s, pref_ld in slot_plan:
            p = _pick_ordered("BLK-04", tiers, tag, allow_high=allow_high_strength, pref_sys=pref_s, prefer_loaded=pref_ld)
            if p:
                blocks_out["BLK-04"].append(p)
    elif day_type in ("full", "travel"):
        slot_plan = [
            ("b4-low1", [["lower_knee_vmo"]], None, has_gym_gear),
            ("b4-low2", [["lower_hinge_hamstring"], ["lower_glute"]], None, has_gym_gear),
            ("b4-up1", [["upper_pull"]], None, has_gym_gear),
            ("b4-up2", [["upper_push"]], None, has_gym_gear),
            ("b4-fix", [["upper_fixator_cuff", "upper_forearm_grip"]], None, has_gym_gear),
            ("b4-core", [["core_carry"]], None, has_gym_gear),
            ("b4-neck", [["neck_tbi_strength"]], {"SYS-BRN-TBI"}, False),
        ]
        for tag, tiers, pref_s, pref_ld in slot_plan:
            p = _pick_ordered("BLK-04", tiers, tag, allow_high=allow_high_strength, pref_sys=pref_s, prefer_loaded=pref_ld)
            if p:
                blocks_out["BLK-04"].append(p)
    elif day_type == "recovery":
        for tag, slots in (("b4-core", ["core_carry"]), ("b4-neck", ["neck_tbi_strength"])):
            p = _pick("BLK-04", slots, tag, allow_high=False)
            if p:
                blocks_out["BLK-04"].append(p)

    # --- BLOCK 5: Polarized Engine & BDNF/Lactate Conditioning ---
    cardio_choice = include_cardio
    if cardio_choice == "auto":
        if day_type == "pool":
            cardio_choice = "pool"
        elif week == 4 or mode == "mode_5_peak_taper":
            cardio_choice = "taper"
        elif day_type == "recovery" or effective_l5s1 == "yellow":
            cardio_choice = "zone2"
        elif day_type in ("lower", "travel"):
            cardio_choice = "zone2"
        elif day_type == "full":
            cardio_choice = "hiit"
        else:
            cardio_choice = "zone2"

    if cardio_choice == "pool":
        p_c = _pick("BLK-05", ["poolwork_conditioning"], "b5-pool", allow_high=False)
    elif cardio_choice == "taper":
        p_c = _pick_ordered("BLK-05", [["taper_play"], ["aerobic_zone2"]], "b5-taper", allow_high=False)
    elif cardio_choice == "hiit":
        hiit_tiers = [["hiit_repeatable", "benchmark_trial"], ["aerobic_zone2"], ["taper_play"]] if week == 3 and stage >= 2 else [["hiit_repeatable"], ["aerobic_zone2"], ["taper_play"]]
        p_c = _pick_ordered("BLK-05", hiit_tiers, "b5-hiit", allow_high=(not post_ski_tour and elevation_ft < 11480), prefer_loaded=has_gym_gear)
    elif cardio_choice == "zone2":
        p_c = _pick_ordered("BLK-05", [["aerobic_zone2"], ["taper_play"]], "b5-z2", allow_high=False, prefer_loaded=has_gym_gear)
    else:
        p_c = None
    if p_c:
        blocks_out["BLK-05"].append(p_c)

    # --- BLOCK 6: Fascial Rehydration & Vagal/PFC Reset ---
    if phenotype != "contortionist_hypermobile":
        p_roll = _pick("BLK-06", ["fascial_rolling"], "b6-roll", allow_high=False)
        if p_roll:
            blocks_out["BLK-06"].append(p_roll)
    if elevation_ft >= 11480:
        v90 = next(e for e in exercises if e["id"] == "EX-VAGAL-9090")
        used_ids.add(v90["id"])
        blocks_out["BLK-06"].append({"exercise": v90, "backup_id": None, "backup_name": None, "eligible_pool_size": 1})
    else:
        p_vagal = _pick("BLK-06", ["vagal_reset"], "b6-vagal", allow_high=False, pref_sys={"SYS-BRN-AUTONOMIC"})
        if p_vagal:
            blocks_out["BLK-06"].append(p_vagal)
    if mode in ("mode_5_peak_taper", "mode_6_travel_zero_gym", "mode_7_yellow_or_tendon_rehab") or day_type in ("recovery", "travel") or week == 4:
        p_img = _pick("BLK-06", ["motor_imagery"], "b6-img", allow_high=False)
        if p_img:
            blocks_out["BLK-06"].append(p_img)

    # --- BLOCK 7: Overnight Glymphatic Wash & Sleep Spindles ---
    p_sleep = _pick("BLK-07", ["sleep_protocol"], "b7-sleep", allow_high=False)
    if p_sleep:
        blocks_out["BLK-07"].append(p_sleep)

    # Collect systems covered & applicable modifiers
    systems_covered: set[str] = set()
    used_blocks: set[str] = set()
    used_categories: set[str] = set()
    for blk, entries in blocks_out.items():
        if entries:
            used_blocks.add(blk)
        for entry in entries:
            e = entry["exercise"]
            systems_covered.update(e["system_ids"])
            used_categories.update(e["categories"])

    active_mods = [
        m for m in modifiers
        if m["min_stage"] <= stage
        and bool(used_blocks & set(m["applies_to_blocks"]))
        and (not m["applies_to_categories"] or bool(used_categories & set(m["applies_to_categories"])))
        and (m["id"] != "MOD-BAAR-3LD" or tendon_flare != "none")
        and (m["id"] != "MOD-BANN-TAPER" or week == 4 or mode == "mode_5_peak_taper" or post_ski_tour)
        and (m["id"] != "MOD-POLI-61225" or (season == "pre_ski_fall" and stage >= 2 and effective_l5s1 == "green"))
    ]

    # Attach human-readable block titles
    block_titles = {b: nodes_by_id[b]["name"] for b in blocks_out if b in nodes_by_id}

    return {
        "meta": meta,
        "clinical_stop": False,
        "block_titles": block_titles,
        "blocks": blocks_out,
        "active_modifiers": active_mods,
        "systems_covered": sorted(systems_covered),
    }


def compile_week(
    catalog: dict[str, Any],
    graph: dict[str, Any],
    profile: dict[str, Any],
    *,
    week: int = 1,
    seed: str = "week1",
) -> dict[str, Any]:
    """Deterministically compile a full multi-day week obeying 48-72h plyo spacing & 50/50 Brain-Body parity."""
    mode = profile["coaching_mode"]
    l5s1 = profile["body_state"]["l5s1_traffic_light"]
    concussion = profile["brain_state"]["concussion_hae_traffic_light"]
    is_taper = week == 4 or mode == "mode_5_peak_taper"

    # Day templates: (day_label, day_type, plyo, cardio)
    # Strictly guarantees non-consecutive plyo days (48-72h Schleip spacing) & >=2x Z2 + 1x HIIT (or Taper)!
    schedules: dict[str, list[tuple[str, str, str, str]]] = {
        "mode_1_3day_minimal": [
            ("Day 1 (Mon) — Full Body A + Elasticity + Zone 2", "full", "on", "zone2"),
            ("Day 2 (Wed) — Full Body B + Bannister Intervals", "full", "off", "taper" if is_taper else "hiit"),
            ("Day 3 (Fri) — Full Body C + Elasticity + Zone 2", "full", "on", "zone2"),
        ],
        "mode_2_4day_balanced": [
            ("Day 1 (Mon) — Lower / Hinge + Plyo Elasticity + Zone 2", "lower", "on", "zone2"),
            ("Day 2 (Tue) — Upper / Rotation / Neck + Easy Recovery", "upper", "off", "none"),
            ("Day 3 (Thu) — Lower / VMO + Plyo Reactivity + Zone 2", "lower", "on", "zone2"),
            ("Day 4 (Fri) — Upper / Structural Balance + Bannister Intervals", "upper", "off", "taper" if is_taper else "hiit"),
        ],
        "mode_3_5day_high_cap": [
            ("Day 1 (Mon) — Lower Strength + Plyo Elasticity", "lower", "on", "none"),
            ("Day 2 (Tue) — Dedicated Zone 2 Engine + Neuro-Fascial Recovery", "recovery", "off", "zone2"),
            ("Day 3 (Wed) — Upper Structural Balance + Rotational Ballwork", "upper", "on", "none"),
            ("Day 4 (Fri) — Full Body Strength + Plyo Reactivity + Zone 2", "full", "on", "zone2"),
            ("Day 5 (Sat) — Bannister Repeatable Intervals + Vagal Reset", "recovery", "off", "taper" if is_taper else "hiit"),
        ],
        "mode_4_in_season_maintenance": [
            ("Day 1 (Tue) — Crisp Full Body A + Low-Volume Elasticity + Zone 2", "full", "on", "zone2"),
            ("Day 2 (Thu) — Crisp Full Body B + Bannister Maintenance + Zone 2/Taper", "full", "off", "taper" if is_taper else "hiit"),
            ("Day 3 (Sun/Active) — Outdoor Zone 2 / Play + Vagal Reset", "recovery", "off", "zone2"),
        ],
        "mode_5_peak_taper": [
            ("Day 1 (Mon) — Crisp Taper Full Body A + Scottish Play", "full", "off", "taper"),
            ("Day 2 (Wed) — Neuro-Sensory Prime + Easy Zone 2 + Imagery", "recovery", "off", "zone2"),
            ("Day 3 (Fri) — Crisp Taper Full Body B + Scottish Play + Imagery", "full", "off", "taper"),
        ],
        "mode_6_travel_zero_gym": [
            ("Day 1 (Mon) — Zero-Gym Full Body A + Elasticity + Zone 2 Walk", "travel", "on", "zone2"),
            ("Day 2 (Wed) — Zero-Gym Full Body B + Hill/Stair Bannister Intervals", "travel", "off", "taper" if is_taper else "hiit"),
            ("Day 3 (Fri) — Zero-Gym Full Body C + Elasticity + Zone 2 Walk", "travel", "on", "zone2"),
        ],
        "mode_7_yellow_or_tendon_rehab": [
            ("Day 1 (Mon) — Spine-Sparing / Tendon Rehab A + Zone 2", "lower", "off", "zone2"),
            ("Day 2 (Wed) — Upper Fixators / Neck / Tendon Rehab B + Easy Zone 2", "upper", "off", "zone2"),
            ("Day 3 (Fri) — Poolwork / Active Recovery + Vagal & Imagery", "pool" if "pool" in normalize_equipment(profile["logistics"].get("equipment", [])) else "recovery", "off", "pool" if "pool" in normalize_equipment(profile["logistics"].get("equipment", [])) else "taper"),
        ],
    }

    plan_spec = schedules.get(mode, schedules["mode_2_4day_balanced"])
    sessions: list[dict[str, Any]] = []
    rolling_used: set[str] = set()
    all_systems: set[str] = set()
    plyo_days = 0
    rt_days = 0
    z2_days = 0
    hiit_or_taper_days = 0
    neck_days = 0

    for idx, (label, dtype, plyo_flag, cardio_flag) in enumerate(plan_spec, 1):
        # Never force plyo if L5-S1 != green or concussion != green
        eff_plyo = "off" if (l5s1 != "green" or concussion != "green") else plyo_flag
        sess = compile_session(
            catalog,
            graph,
            profile,
            day_type=dtype,
            week=week,
            include_plyo=eff_plyo,
            include_cardio=cardio_flag,
            seed=f"{seed}|d{idx}",
            prior_used_ids=rolling_used,
        )
        sess["day_label"] = label
        sessions.append(sess)
        all_systems.update(sess["systems_covered"])

        if not sess.get("clinical_stop"):
            for blk, entries in sess["blocks"].items():
                for e in entries:
                    ex_obj = e["exercise"]
                    if blk in ("BLK-01", "BLK-02", "BLK-03", "BLK-04"):
                        rolling_used.add(ex_obj["id"])
            if any("plyometrics" in e["exercise"]["categories"] for e in sess["blocks"].get("BLK-03", [])):
                plyo_days += 1
            if any("SYS-BRN-WM" in e["exercise"]["system_ids"] for e in sess["blocks"].get("BLK-04", [])):
                rt_days += 1
            if any("SYS-BRN-TBI" in e["exercise"]["system_ids"] for e in sess["blocks"].get("BLK-04", []) + sess["blocks"].get("BLK-01", [])):
                neck_days += 1
            if any("cardio_zone2" in e["exercise"]["categories"] or "poolwork" in e["exercise"]["categories"] for e in sess["blocks"].get("BLK-05", [])):
                z2_days += 1
            if any("hiit_intervals" in e["exercise"]["categories"] or e["exercise"]["movement_slot"] == "taper_play" for e in sess["blocks"].get("BLK-05", [])):
                hiit_or_taper_days += 1

    brain_systems = sorted(n["id"] for n in graph["nodes"] if n["type"] == "biological_system" and n.get("domain_id") == "DOM-BRAIN")
    body_systems = sorted(n["id"] for n in graph["nodes"] if n["type"] == "biological_system" and n.get("domain_id") == "DOM-BODY")

    parity_audit = {
        "brain_systems": {s: (s in all_systems) for s in brain_systems},
        "body_systems": {s: (s in all_systems) for s in body_systems},
        "plyo_sessions_count": plyo_days,
        "rt_sessions_count": rt_days,
        "zone2_or_pool_sessions": z2_days,
        "hiit_or_taper_sessions": hiit_or_taper_days,
        "neck_tbi_sessions": neck_days,
        "all_7_brain_covered": all(s in all_systems for s in brain_systems),
        "all_6_body_covered": all(s in all_systems for s in body_systems),
    }

    return {
        "mode": mode,
        "week": week,
        "seed": seed,
        "sessions": sessions,
        "parity_audit": parity_audit,
    }


def format_session_markdown(session: dict[str, Any], graph: dict[str, Any]) -> str:
    meta = session["meta"]
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}
    focus_key = meta["motor_focus"]
    lines: list[str] = []

    title = session.get("day_label") or f"Deterministic Session — {meta['day_type'].upper()}"
    lines.append(f"## {title}")
    lines.append(
        f"- **Stage**: `{meta['stage']}` ({meta['stage_label']}) | **Mode**: `{meta['coaching_mode']}` | "
        f"**Motor Focus**: `{focus_key}` | **Phenotype**: `{meta['tissue_phenotype']}`"
    )
    lines.append(
        f"- **Season / Primary Sport**: `{meta['season']}` / `{meta['primary_sport']}` "
        f"(Targets: {', '.join(meta['target_sports'])}) | **Elevation**: `{meta['elevation_ft']} ft`"
    )
    lines.append(
        f"- **Safety Lights**: L5-S1 = `{meta['l5s1_effective'].upper()}` | Concussion/HAE = `{meta['concussion_status'].upper()}` | "
        f"Tendon Flare = `{meta['tendon_flare']}` | **Seed**: `{meta['seed']}`"
    )
    if meta["safety_flags"]:
        lines.append("\n### Active Safety & Autoregulation Gates")
        for fl in meta["safety_flags"]:
            lines.append(f"- {fl}")

    if session.get("clinical_stop"):
        lines.append(f"\n> **CLINICAL STOP (`{session['stop_gate']}`)**: {session['stop_message']}\n")

    lines.append(
        "\n**Pre-Session Diagnostics**: (1) Cobb 10s Assess baseline (pain-free toe touch, 10s SL balance, or trunk rotation) -> Reassess after every Block 1 drill; "
        "(2) Xie 2-min elevated toe-roll glute check (weekly); (3) Morning RMSSD / sleep check."
    )

    for blk_id in [f"BLK-0{i}" for i in range(1, 8)]:
        entries = session["blocks"].get(blk_id, [])
        if not entries:
            continue
        blk_title = nodes_by_id[blk_id]["name"] if blk_id in nodes_by_id else blk_id
        lines.append(f"\n### {blk_title} (`{blk_id}`)")
        lines.append("| ID | Exercise | Categories | Sets × Reps / Dur | Tempo | Rest | Master / Systems | Stage Cue & Safety | Backup Swap |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for entry in entries:
            e = entry["exercise"]
            p = e["prescription"]
            cats = ", ".join(f"`{c}`" for c in e["categories"])
            msts = ", ".join(e["master_ids"])
            syss = ", ".join(e["system_ids"])
            cue = f"{e['cues'][focus_key]} *Safety*: {e['cues']['safety']}"
            bkp = f"`{entry['backup_id']}` ({entry['backup_name']})" if entry.get("backup_id") else "—"
            lines.append(
                f"| `{e['id']}` | **{e['name']}** | {cats} | {p['sets']} × {p['reps_or_duration']} | "
                f"`{p['tempo']}` | {p['rest']} | {msts} / {syss} | {cue} | {bkp} |"
            )

    if session.get("active_modifiers"):
        lines.append("\n### Active Practitioner Rules & Modifiers (`MOD-*`)")
        for m in session["active_modifiers"]:
            lines.append(f"- **`{m['id']}` — {m['name']}** ({', '.join(m['master_ids'])}): {m['rule_summary']}")

    lines.append(
        "\n> **Scope Reminder**: Performance and educational coaching only — not medical diagnosis, physical therapy, or concussion care. "
        "Any Red-light L5-S1 or HAE/concussion symptom requires immediate stop and qualified clinical evaluation."
    )
    return "\n".join(lines)


def format_week_markdown(week_plan: dict[str, Any], graph: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# Deterministic Weekly Microcycle — `{week_plan['mode']}` (Week {week_plan['week']}, Seed `{week_plan['seed']}`)")
    for sess in week_plan["sessions"]:
        lines.append("")
        lines.append(format_session_markdown(sess, graph))
        lines.append("\n---")

    audit = week_plan["parity_audit"]
    lines.append("\n## Weekly 50/50 Brain-Body Parity Audit (`VP-BRAIN-LONGEVITY`)")
    lines.append(
        f"- **All 7 Brain Subsystems Covered**: `{'PASS' if audit['all_7_brain_covered'] else 'FAIL'}` | "
        f"**All 6 Body Subsystems Covered**: `{'PASS' if audit['all_6_body_covered'] else 'FAIL'}`"
    )
    lines.append(
        f"- **Dose Tally**: Resistance Training (`SYS-BRN-WM`) = `{audit['rt_sessions_count']}x` | "
        f"Plyo/Elastic (`MOD-SCHLEIP-48H`) = `{audit['plyo_sessions_count']}x` | "
        f"Zone 2 / Pool = `{audit['zone2_or_pool_sessions']}x` | "
        f"Bannister Intervals / Taper = `{audit['hiit_or_taper_sessions']}x` | "
        f"Cervical HAE (`SYS-BRN-TBI`) = `{audit['neck_tbi_sessions']}x`"
    )
    lines.append("\n| Pillar | Subsystem | Covered |")
    lines.append("|---|---|---|")
    for s, ok in audit["brain_systems"].items():
        lines.append(f"| `DOM-BRAIN` | `{s}` | {'PASS' if ok else 'MISSING'} |")
    for s, ok in audit["body_systems"].items():
        lines.append(f"| `DOM-BODY` | `{s}` | {'PASS' if ok else 'MISSING'} |")
    return "\n".join(lines)


def render_library_markdown(catalog: dict[str, Any], graph: dict[str, Any]) -> str:
    """Deterministically generate references/exercise-library-and-drills.md from exercise-catalog.json."""
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}
    exercises = catalog["exercises"]
    modifiers = catalog["modifiers"]
    cats = catalog["category_taxonomy"]

    lines: list[str] = [
        "# Practitioner-Cataloged Exercise Library, Multi-Category Index & Modifiers",
        "",
        "> **Single Source of Truth**: Generated deterministically from `assets/exercise-catalog.json` "
        f"(v{catalog['catalog_version']}, {len(exercises)} exercises, {len(modifiers)} execution modifiers, "
        f"{len(cats)} multi-label categories) cross-validated against `assets/ontology-graph.json`.",
        "> Run `python3 scripts/select_workout.py query ...` or `build-session` / `build-week` for deterministic workout selection.",
        "",
        "---",
        "",
        "## 1. Multi-Category Taxonomy (`categories[]` — Exercises Span Multiple Categories)",
        "",
        "| Category Tag | Group | Exercises | Description |",
        "|---|---|---|---|",
    ]
    cat_counts = Counter(c for e in exercises for c in e["categories"])
    for cid, meta in cats.items():
        lines.append(f"| `{cid}` | `{meta['group']}` | {cat_counts[cid]} | {meta['description']} |")

    lines.extend([
        "",
        "---",
        "",
        "## 2. Practitioner-by-Practitioner Reverse-Engineered Catalog (`MST-01`..`MST-14`)",
        "",
    ])

    masters = [n for n in graph["nodes"] if n["type"] == "lineage"]
    for m in masters:
        mid = m["id"]
        m_ex = [e for e in exercises if mid in e["master_ids"]]
        m_mod = [mod for mod in modifiers if mid in mod["master_ids"]]
        lines.append(f"### {mid}: {m['name']} ({len(m_ex)} exercises, {len(m_mod)} modifiers)")
        lines.append(f"*{m['summary']}*")
        lines.append("")
        if m_mod:
            lines.append("**Execution Rules & Modifiers**:")
            for mod in m_mod:
                lines.append(f"- **`{mod['id']}` — {mod['name']}**: {mod['rule_summary']} *(Source: {mod['source_note']})*")
            lines.append("")
        if m_ex:
            lines.append("| ID | Exercise | Categories | Blocks | Stage | L5-S1 | Equipment | Default Dose |")
            lines.append("|---|---|---|---|---|---|---|---|")
            for e in m_ex:
                eq = ", ".join(f"`{q}`" for q in e["equipment_required"]) if e["equipment_required"] else "*Zero-Gym*"
                cstr = ", ".join(f"`{c}`" for c in e["categories"])
                bstr = ", ".join(e["blocks"])
                p = e["prescription"]
                lines.append(
                    f"| `{e['id']}` | **{e['name']}** | {cstr} | {bstr} | S{e['min_stage']} | "
                    f"`{e['l5s1_clearance']}` | {eq} | {p['sets']} × {p['reps_or_duration']} @ `{p['tempo']}` |"
                )
            lines.append("")

    lines.extend([
        "---",
        "",
        "## 3. Poliquin Structural Balance Reference Ratios (Verified Stage 2–3 Benchmarks)",
        "",
        "*(Test via strict 3–5RM or 8RM @ `4010` — `2010` for Petersen Step-Up — only after earning Stage 1 mechanics.)*",
        "",
        "| Upper Body (vs. 14\" Close-Grip Bench = 100%) | Target % | Lower Body (vs. Full Back Squat = 100%) | Target % |",
        "|---|---|---|---|",
        "| Close-Grip Bench Press (14\" grip; ~90–96% Comp Bench) | 100% | Back Squat (full depth; High Bar ~90–95% Low Bar) | 100% |",
        "| Parallel-Bar Weighted Dip (BW + load) | 105–117% | Front Squat (upright L5-friendly torso) | 85% (80% vs LB) |",
        "| Incline Barbell Press (45°) | 80–91% | Clean Deadlift / Snatch Deadlift | 100% / 90% |",
        "| Supinated Chin-Up (BW + load) | 81–90% | Trap-Bar / Powerlifting Deadlift | 120–125% |",
        "| Chest-Supported Row (torso parallel) | ~70% | 18\" Elevated Deadlift (L5-S1 friendly) | 130–140% |",
        "| Strict Standing Overhead Press | 60% (64% BTN) | Good Morning (strict neutral spine) | 70–75% |",
        "| Scott / Preacher Curl | 40–46% | Power Clean (BS = 137% of Power Clean) | 63–68% |",
        "| Standing Reverse Curl (back on Swiss ball) | 35–40% | **Petersen Step-Up (8RM)** | **30–46%** |",
        "| **Flat Powell Raise & Trap-3 Raise (8RM)** | **10.6%** | **Hamstring-to-Quad / L-vs-R Split Squat Diff** | **>=60% / <=5%** |",
        "| **Seated Single-Arm DB External Rotation (8RM @ `4010`)** | **9.8–10.6%** | **Triple Jumper Step-Up (8RM)** | **30%** |",
        "",
        "---",
        "",
        "## 4. Full Exercise Details by Session Block (`BLK-01`..`BLK-07`)",
        "",
    ])

    for blk_id in [f"BLK-0{i}" for i in range(1, 8)]:
        blk_node = nodes_by_id[blk_id]
        blk_ex = [e for e in exercises if blk_id in e["blocks"]]
        lines.append(f"### {blk_node['name']} (`{blk_id}` — {len(blk_ex)} exercises)")
        lines.append(f"*{blk_node['summary']}*")
        lines.append("")
        for e in blk_ex:
            p = e["prescription"]
            cats_s = ", ".join(f"`{c}`" for c in e["categories"])
            msts_s = ", ".join(e["master_ids"])
            eq_s = ", ".join(e["equipment_required"]) if e["equipment_required"] else "None (Zero-Gym)"
            sb_note = f" | **Ratio**: {e['structural_balance_target']}" if e.get("structural_balance_target") else ""
            lines.append(
                f"- **`{e['id']}` — {e['name']}** ({msts_s} | {cats_s} | Stage {e['min_stage']}+ | "
                f"L5-S1: `{e['l5s1_clearance']}` | Gear: {eq_s}){sb_note}"
            )
            lines.append(
                f"  - *Dose*: {p['sets']} × {p['reps_or_duration']} @ `{p['tempo']}`, rest {p['rest']} | "
                f"*Source*: {e['source_note']}"
            )
            lines.append(
                f"  - *Cues*: **Internal**: {e['cues']['internal']} **External**: {e['cues']['external']} "
                f"**Safety**: {e['cues']['safety']}"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def cmd_stats(catalog: dict[str, Any], graph: dict[str, Any]) -> int:
    exercises = catalog["exercises"]
    modifiers = catalog["modifiers"]
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}

    print(f"=== EXERCISE CATALOG STATS (v{catalog['catalog_version']}) ===")
    print(f"Total exercises: {len(exercises)} | Multi-category: {sum(1 for e in exercises if len(e['categories']) > 1)} | Modifiers: {len(modifiers)}")
    print(f"Stage-1 Zero-Equipment: {sum(1 for e in exercises if e['min_stage'] == 1 and not e['equipment_required'])}")

    print("\n[BY PRACTITIONER / MASTER]")
    for n in graph["nodes"]:
        if n["type"] == "lineage":
            ex_cnt = sum(1 for e in exercises if n["id"] in e["master_ids"])
            mod_cnt = sum(1 for m in modifiers if n["id"] in m["master_ids"])
            print(f"  - {n['id']} | {n['name']:52s} | {ex_cnt:2d} exercises | {mod_cnt:2d} modifiers")

    print("\n[BY MULTI-LABEL CATEGORY]")
    cat_counts = Counter(c for e in exercises for c in e["categories"])
    for cid, meta in catalog["category_taxonomy"].items():
        print(f"  - {cid:22s} ({meta['group']:12s}): {cat_counts[cid]:2d}")

    print("\n[BY SESSION BLOCK]")
    for blk_id in [f"BLK-0{i}" for i in range(1, 8)]:
        cnt = sum(1 for e in exercises if blk_id in e["blocks"])
        zg = sum(1 for e in exercises if blk_id in e["blocks"] and e["min_stage"] == 1 and not e["equipment_required"])
        print(f"  - {blk_id} | {nodes_by_id[blk_id]['name']:56s} | {cnt:2d} total ({zg:2d} zero-gym)")
    return 0


def cmd_query(catalog: dict[str, Any], args: argparse.Namespace) -> int:
    results = catalog["exercises"]
    if args.category:
        req = set(args.category)
        results = [e for e in results if req.issubset(set(e["categories"]))]
    if args.any_category:
        anyc = set(args.any_category)
        results = [e for e in results if bool(anyc & set(e["categories"]))]
    if args.master:
        results = [e for e in results if args.master in e["master_ids"]]
    if args.block:
        results = [e for e in results if args.block in e["blocks"]]
    if args.system:
        results = [e for e in results if args.system in e["system_ids"]]
    if args.sport:
        results = [e for e in results if args.sport in e["sport_ids"]]
    if args.stage:
        results = [e for e in results if e["min_stage"] <= args.stage]
    if args.l5s1:
        results = [e for e in results if e["l5s1_clearance"] in L5S1_ALLOWED[args.l5s1]]
    if args.concussion:
        results = [e for e in results if e["concussion_clearance"] in CONCUSSION_ALLOWED[args.concussion]]
    if args.tendon_rehab:
        results = [e for e in results if args.tendon_rehab in e["tendon_rehab_for"]]
    if args.zero_gym:
        results = [e for e in results if not e["equipment_required"]]
    if args.search:
        q = args.search.lower()
        results = [
            e for e in results
            if q in e["name"].lower() or q in e["id"].lower() or q in e["source_note"].lower()
        ]

    if args.format == "json":
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 0

    print(f"Matched {len(results)} exercise(s):")
    for e in results:
        eq = ",".join(e["equipment_required"]) if e["equipment_required"] else "zero-gym"
        print(
            f"  {e['id']:24s} | S{e['min_stage']} | {e['l5s1_clearance']:11s} | "
            f"{','.join(e['blocks']):13s} | {','.join(e['master_ids']):13s} | "
            f"[{','.join(e['categories'])}] | {e['name']} ({eq})"
        )
    return 0


def apply_overrides(profile: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    prof = copy.deepcopy(profile)
    if getattr(args, "stage", None):
        prof["stage"] = STAGE_INT_TO_STR[args.stage]
    if getattr(args, "mode", None):
        prof["coaching_mode"] = args.mode
    if getattr(args, "season", None):
        prof["colorado_sports"]["active_season"] = args.season
    if getattr(args, "l5s1", None):
        prof["body_state"]["l5s1_traffic_light"] = args.l5s1
    if getattr(args, "concussion", None):
        prof["brain_state"]["concussion_hae_traffic_light"] = args.concussion
    if getattr(args, "tendon_flare", None):
        prof["body_state"]["active_tendon_flare"] = args.tendon_flare
    if getattr(args, "phenotype", None):
        prof["tissue_phenotype"] = args.phenotype
    if getattr(args, "elevation_ft", None) is not None:
        prof["colorado_sports"]["upcoming_high_altitude_exposure_ft"] = args.elevation_ft
    return prof


def run_self_test() -> int:
    graph = load_json(DEFAULT_GRAPH)
    catalog = load_json(DEFAULT_CATALOG)
    base_prof = load_json(DEFAULT_PROFILE)

    # 1. Exact determinism + gym gear preference + Zone 2 vs Taper separation
    s1 = compile_session(catalog, graph, base_prof, day_type="lower", week=1, seed="det-check")
    s2 = compile_session(catalog, graph, base_prof, day_type="lower", week=1, seed="det-check")
    ids1 = [e["exercise"]["id"] for blk in s1["blocks"].values() for e in blk]
    ids2 = [e["exercise"]["id"] for blk in s2["blocks"].values() for e in blk]
    assert ids1 == ids2 and len(ids1) >= 10, f"Non-deterministic or thin session: {ids1} vs {ids2}"
    assert "EX-POLI-TRAVEL-SPLIT" not in ids1, f"Gym session unexpectedly selected zero-gym travel split: {ids1}"
    assert s1["blocks"]["BLK-05"][0]["exercise"]["id"] == "EX-BANN-ZONE2", f"Expected EX-BANN-ZONE2 on regular lower day, got {s1['blocks']['BLK-05']}"

    s_taper = compile_session(catalog, graph, base_prof, day_type="lower", week=4, seed="det-check")
    assert s_taper["blocks"]["BLK-05"][0]["exercise"]["id"] == "EX-BANN-SCOTTISH", "Week 4 deload/taper must route to EX-BANN-SCOTTISH"

    # 2. Clinical RED STOP checks (Concussion + L5-S1)
    p_tbi = copy.deepcopy(base_prof)
    p_tbi["brain_state"]["concussion_hae_traffic_light"] = "red_stop"
    s_tbi = compile_session(catalog, graph, p_tbi, day_type="lower")
    assert s_tbi["clinical_stop"] and s_tbi["stop_gate"] == "RSK-TBI"

    p_l5 = copy.deepcopy(base_prof)
    p_l5["body_state"]["l5s1_traffic_light"] = "red"
    s_l5 = compile_session(catalog, graph, p_l5, day_type="lower")
    assert s_l5["clinical_stop"] and s_l5["stop_gate"] == "RSK-L5S1"

    # 3. Tendon flare Baar 3LD override + contraindicated drill exclusion across ALL 5 regions
    for region in ("patellar", "achilles", "proximal_hamstring", "rotator_cuff", "elbow_forearm"):
        pf = copy.deepcopy(base_prof)
        pf["body_state"]["active_tendon_flare"] = region
        sf = compile_session(catalog, graph, pf, day_type="full")
        all_ex = [e["exercise"] for blk in sf["blocks"].values() for e in blk]
        assert any(region in e["tendon_rehab_for"] for e in all_ex), f"Missing Baar 3LD rehab for {region}"
        assert not any(region in e["tendon_avoid_during"] for e in all_ex), f"Included contraindicated drill during {region} flare"

    # 4. Mode 6 Travel zero-equipment check
    p_trv = copy.deepcopy(base_prof)
    p_trv["coaching_mode"] = "mode_6_travel_zero_gym"
    s_trv = compile_session(catalog, graph, p_trv, day_type="travel")
    for blk, items in s_trv["blocks"].items():
        assert items, f"Travel mode produced empty block {blk}"
        for it in items:
            assert not it["exercise"]["equipment_required"], f"Travel mode required gear: {it['exercise']['id']}"

    # 5. Post-ski-tour >=48h check excludes high-fatigue lower lifts
    s_ski = compile_session(catalog, graph, base_prof, day_type="lower", post_ski_tour=True)
    for it in s_ski["blocks"]["BLK-04"]:
        assert it["exercise"]["fatigue_cost"] != "high", f"Post-ski-tour included high fatigue lift {it['exercise']['id']}"

    # 6. Full weekly 50/50 Brain-Body parity + Schleip <=3 plyo cap across modes
    for mode_name in (
        "mode_1_3day_minimal",
        "mode_2_4day_balanced",
        "mode_3_5day_high_cap",
        "mode_4_in_season_maintenance",
        "mode_6_travel_zero_gym",
    ):
        pm = copy.deepcopy(base_prof)
        pm["coaching_mode"] = mode_name
        wk = compile_week(catalog, graph, pm, week=1, seed="parity-test")
        assert wk["parity_audit"]["all_7_brain_covered"], f"{mode_name} missed Brain systems: {wk['parity_audit']['brain_systems']}"
        assert wk["parity_audit"]["all_6_body_covered"], f"{mode_name} missed Body systems: {wk['parity_audit']['body_systems']}"
        assert wk["parity_audit"]["plyo_sessions_count"] <= 3, f"{mode_name} exceeded Schleip 3x/wk plyo cap"

    # 7. Poolwork mode check
    s_pool = compile_session(catalog, graph, base_prof, day_type="pool")
    assert any("poolwork" in it["exercise"]["categories"] for it in s_pool["blocks"]["BLK-04"])

    print(
        "SELECT-WORKOUT SELF-TEST PASSED: determinism, gym vs travel prioritization, Zone 2 vs Taper routing, "
        "RSK-TBI & RSK-L5S1 stops, all 5 Baar 3LD tendon-flare overrides, Mode 6 Travel zero-gym, "
        "post-ski-tour 48h guard, Poolwork, and 50/50 weekly Brain-Body parity across 5 modes verified."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deterministic Neuro-Fascial Exercise Catalog & Workout Compiler")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats", help="Show practitioner, multi-category, and block distribution stats")
    sub.add_parser("self-test", help="Run deterministic compiler & safety regression tests")

    p_q = sub.add_parser("query", help="Filter and inspect catalog exercises")
    p_q.add_argument("--category", action="append", help="Require ALL specified category tags")
    p_q.add_argument("--any-category", action="append", help="Match ANY of specified category tags")
    p_q.add_argument("--master", help="Filter by master ID (e.g. MST-04)")
    p_q.add_argument("--block", help="Filter by block ID (e.g. BLK-03)")
    p_q.add_argument("--system", help="Filter by ontology system ID (e.g. SYS-BRN-PLAST)")
    p_q.add_argument("--sport", help="Filter by sport ID (SPT-SKI, SPT-R1, SPT-MTB)")
    p_q.add_argument("--stage", type=int, choices=[1, 2, 3])
    p_q.add_argument("--l5s1", choices=["green", "yellow", "red"])
    p_q.add_argument("--concussion", choices=["green", "yellow_monitor", "red_stop"])
    p_q.add_argument("--tendon-rehab", choices=["patellar", "achilles", "proximal_hamstring", "rotator_cuff", "elbow_forearm"])
    p_q.add_argument("--zero-gym", action="store_true")
    p_q.add_argument("--search", help="Case-insensitive substring search in name/id/source")
    p_q.add_argument("--format", choices=["table", "json"], default="table")

    def _add_profile_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
        p.add_argument("--stage", type=int, choices=[1, 2, 3])
        p.add_argument(
            "--mode",
            choices=[
                "mode_1_3day_minimal",
                "mode_2_4day_balanced",
                "mode_3_5day_high_cap",
                "mode_4_in_season_maintenance",
                "mode_5_peak_taper",
                "mode_6_travel_zero_gym",
                "mode_7_yellow_or_tendon_rehab",
            ],
        )
        p.add_argument("--season", choices=["pre_ski_fall", "winter_ski", "spring_r1_runoff", "summer_mtb_general"])
        p.add_argument("--l5s1", choices=["green", "yellow", "red"])
        p.add_argument("--concussion", choices=["green", "yellow_monitor", "red_stop"])
        p.add_argument("--tendon-flare", choices=["none", "patellar", "achilles", "proximal_hamstring", "rotator_cuff", "elbow_forearm"])
        p.add_argument("--phenotype", choices=["viking_stiff", "balanced", "contortionist_hypermobile"])
        p.add_argument("--elevation-ft", type=int)
        p.add_argument("--week", type=int, choices=[1, 2, 3, 4], default=1)
        p.add_argument("--seed", default="cycle1")
        p.add_argument("--format", choices=["md", "json"], default="md")

    p_s = sub.add_parser("build-session", help="Deterministically compile a single 6-Block + Block-7 session")
    _add_profile_flags(p_s)
    p_s.add_argument("--day-type", choices=["lower", "upper", "full", "recovery", "travel", "pool"], default="lower")
    p_s.add_argument("--plyo", choices=["auto", "on", "off"], default="auto")
    p_s.add_argument("--cardio", choices=["auto", "none", "zone2", "hiit", "taper", "pool"], default="auto")
    p_s.add_argument("--post-ski-tour", action="store_true")

    p_w = sub.add_parser("build-week", help="Deterministically compile a multi-day weekly plan with 50/50 Brain-Body parity audit")
    _add_profile_flags(p_w)

    p_r = sub.add_parser("render-library", help="Render references/exercise-library-and-drills.md from exercise-catalog.json")
    p_r.add_argument("--output", type=Path, default=DEFAULT_LIBRARY_MD)
    return parser


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv[1:])

    if args.cmd == "self-test":
        return run_self_test()

    graph = load_json(DEFAULT_GRAPH)
    catalog = load_json(DEFAULT_CATALOG)

    if args.cmd == "stats":
        return cmd_stats(catalog, graph)
    if args.cmd == "query":
        return cmd_query(catalog, args)
    if args.cmd == "build-session":
        prof = apply_overrides(load_json(args.profile), args)
        sess = compile_session(
            catalog,
            graph,
            prof,
            day_type=args.day_type,
            week=args.week,
            include_plyo=args.plyo,
            include_cardio=args.cardio,
            post_ski_tour=args.post_ski_tour,
            seed=args.seed,
        )
        if args.format == "json":
            print(json.dumps(sess, indent=2, ensure_ascii=False))
        else:
            print(format_session_markdown(sess, graph))
        return 0
    if args.cmd == "build-week":
        prof = apply_overrides(load_json(args.profile), args)
        wk = compile_week(catalog, graph, prof, week=args.week, seed=args.seed)
        if args.format == "json":
            print(json.dumps(wk, indent=2, ensure_ascii=False))
        else:
            print(format_week_markdown(wk, graph))
        return 0
    if args.cmd == "render-library":
        md = render_library_markdown(catalog, graph)
        args.output.write_text(md, encoding="utf-8")
        print(f"Rendered {args.output} ({len(md.splitlines())} lines) from {DEFAULT_CATALOG.name}.")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
