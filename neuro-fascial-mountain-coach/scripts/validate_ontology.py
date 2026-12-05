#!/usr/bin/env python3
"""Stdlib-only ontology & exercise catalog validator, Brain-Body parity auditor, and provenance tracer.

Usage:
    python3 scripts/validate_ontology.py validate [path/to/ontology-graph.json]
    python3 scripts/validate_ontology.py validate-catalog [path/to/exercise-catalog.json] [path/to/ontology-graph.json]
    python3 scripts/validate_ontology.py audit-brain-body [path/to/ontology-graph.json]
    python3 scripts/validate_ontology.py trace <NODE_ID> [path/to/ontology-graph.json]
    python3 scripts/validate_ontology.py validate-profile [path/to/athlete-profile.json]
    python3 scripts/validate_ontology.py self-test
"""

from __future__ import annotations

import copy
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = SCRIPT_DIR.parent / "assets"
DEFAULT_GRAPH = ASSETS_DIR / "ontology-graph.json"
DEFAULT_PROFILE = ASSETS_DIR / "athlete-profile-example.json"
DEFAULT_CATALOG = ASSETS_DIR / "exercise-catalog.json"

TYPE_TO_PREFIX = {
    "domain": "DOM-",
    "biological_system": "SYS-",
    "lineage": "MST-",
    "evidence": "EVD-",
    "tension": "TNS-",
    "risk_gate": "RSK-",
    "session_block": "BLK-",
    "sport_domain": "SPT-",
    "viewpoint": "VP-",
}

REQUIRED_TENDON_REGIONS = {
    "patellar",
    "achilles",
    "proximal_hamstring",
    "rotator_cuff",
    "elbow_forearm",
}

VALID_L5S1_CLEARANCES = {"red_safe", "yellow_safe", "green_only"}
VALID_CONCUSSION_CLEARANCES = {"red_safe", "yellow_monitor_ok", "green_only"}
VALID_FATIGUE_COSTS = {"low", "moderate", "high"}

VALID_EVIDENCE_GRADES = {
    "peer_reviewed_rct_meta",
    "peer_reviewed_human_mechanistic",
    "clinical_consensus",
    "peer_reviewed_preclinical",
    "empirical_coaching_model",
    "heuristic_with_caveat",
}

CAVEAT_REQUIRED_GRADES = {
    "empirical_coaching_model",
    "heuristic_with_caveat",
    "peer_reviewed_preclinical",
}

VALID_PREDICATES = {
    "BELONGS_TO",
    "TARGETS",
    "INFORMS",
    "SUPPORTED_BY",
    "MITIGATES",
    "DEMANDS",
    "EXPOSES_TO",
    "CONFLICTS_WITH",
    "RESOLVED_BY",
    "COUPLES_TO",
}

REQUIRED_BRAIN_SYSTEMS = {
    "SYS-BRN-NEUROGEN",
    "SYS-BRN-PLAST",
    "SYS-BRN-SENSORY",
    "SYS-BRN-WM",
    "SYS-BRN-AUTONOMIC",
    "SYS-BRN-GLYMPH",
    "SYS-BRN-TBI",
}

REQUIRED_BODY_SYSTEMS = {
    "SYS-BDY-FASCIA",
    "SYS-BDY-TENSEG",
    "SYS-BDY-SPINE",
    "SYS-BDY-TENDON",
    "SYS-BDY-STRUCT",
    "SYS-BDY-CARDIO",
}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_graph(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Validate structural, semantic, epistemic, and Brain-Body parity invariants."""
    errors: list[str] = []
    warnings: list[str] = []

    for top_key in ("schema_version", "ontology_version", "method_pillar", "nodes", "edges"):
        if top_key not in data:
            errors.append(f"Missing required top-level key: {top_key}")
    if errors:
        return errors, warnings

    nodes: list[dict[str, Any]] = data["nodes"]
    edges: list[dict[str, Any]] = data["edges"]

    # 1. Node uniqueness, prefix discipline, and type-specific fields
    by_id: dict[str, dict[str, Any]] = {}
    for idx, node in enumerate(nodes):
        nid = node.get("id", "")
        ntype = node.get("type", "")
        if not nid or not ntype:
            errors.append(f"Node #{idx} missing id or type")
            continue
        if nid in by_id:
            errors.append(f"Duplicate node ID: {nid}")
            continue
        expected_prefix = TYPE_TO_PREFIX.get(ntype)
        if not expected_prefix:
            errors.append(f"Node {nid} has unknown type '{ntype}'")
            continue
        if not nid.startswith(expected_prefix):
            errors.append(f"Node {nid} violates prefix '{expected_prefix}' for type '{ntype}'")
        if not node.get("name") or len(node.get("summary", "")) < 10:
            errors.append(f"Node {nid} missing substantive name/summary")

        if ntype == "evidence":
            grade = node.get("evidence_grade")
            if grade not in VALID_EVIDENCE_GRADES:
                errors.append(f"Evidence {nid} has invalid evidence_grade '{grade}'")
            if grade in CAVEAT_REQUIRED_GRADES and len(node.get("caveat", "").strip()) < 15:
                errors.append(f"Evidence {nid} ({grade}) must include an explicit caveat (>=15 chars)")
            if not node.get("citation"):
                errors.append(f"Evidence {nid} missing citation")
        elif ntype == "biological_system":
            if node.get("domain_id") not in ("DOM-BRAIN", "DOM-BODY"):
                errors.append(f"System {nid} must specify domain_id DOM-BRAIN or DOM-BODY")
            if not node.get("weekly_med"):
                warnings.append(f"System {nid} missing weekly_med target")
        elif ntype == "risk_gate":
            if not node.get("red_flags") or not node.get("mitigation_protocol"):
                errors.append(f"Risk gate {nid} must define red_flags and mitigation_protocol")
        elif ntype == "tension":
            if not node.get("conflict") or not node.get("resolution"):
                errors.append(f"Tension {nid} must define conflict and resolution")

        by_id[nid] = node

    # Check method_pillar viewpoint references
    vp_ids = data.get("method_pillar", {}).get("framework", {}).get("viewpoint_ids", [])
    for vp in vp_ids:
        if vp not in by_id or by_id[vp]["type"] != "viewpoint":
            errors.append(f"method_pillar references missing viewpoint: {vp}")

    # 2. Edge referential integrity & semantic checks
    edge_ids: set[str] = set()
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    incoming: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, edge in enumerate(edges):
        eid = edge.get("id", "")
        pred = edge.get("predicate", "")
        src = edge.get("source", "")
        dst = edge.get("target", "")
        if not re.match(r"^E-[0-9]{3,}$", eid):
            errors.append(f"Edge #{idx} invalid ID '{eid}'")
        if eid in edge_ids:
            errors.append(f"Duplicate edge ID: {eid}")
        edge_ids.add(eid)
        if pred not in VALID_PREDICATES:
            errors.append(f"Edge {eid} invalid predicate '{pred}'")
        if src not in by_id:
            errors.append(f"Edge {eid} dangling source '{src}'")
        if dst not in by_id:
            errors.append(f"Edge {eid} dangling target '{dst}'")
        for evd in edge.get("evidence_ids", []):
            if evd not in by_id or by_id[evd]["type"] != "evidence":
                errors.append(f"Edge {eid} references invalid evidence '{evd}'")
        if pred == "COUPLES_TO" and not edge.get("coupling_mechanism"):
            errors.append(f"COUPLES_TO edge {eid} missing coupling_mechanism")
        if src in by_id and dst in by_id:
            outgoing[src].append(edge)
            incoming[dst].append(edge)

    # 3. Zero-orphan biological system invariant
    brain_systems = [n["id"] for n in nodes if n["type"] == "biological_system" and n.get("domain_id") == "DOM-BRAIN"]
    body_systems = [n["id"] for n in nodes if n["type"] == "biological_system" and n.get("domain_id") == "DOM-BODY"]

    for missing in sorted(REQUIRED_BRAIN_SYSTEMS - set(brain_systems)):
        errors.append(f"INV-PARITY failure: missing required Brain Health subsystem {missing}")
    for missing in sorted(REQUIRED_BODY_SYSTEMS - set(body_systems)):
        errors.append(f"INV-PARITY failure: missing required Body Health subsystem {missing}")

    for sid in brain_systems + body_systems:
        has_evd = any(e["predicate"] == "SUPPORTED_BY" for e in outgoing[sid])
        has_blk = any(e["predicate"] == "TARGETS" and by_id[e["source"]]["type"] == "session_block" for e in incoming[sid])
        has_dom = any(e["predicate"] == "BELONGS_TO" for e in outgoing[sid])
        if not has_evd:
            errors.append(f"System {sid} has no SUPPORTED_BY evidence edge")
        if not has_blk:
            errors.append(f"System {sid} is not targeted by any BLK-* session block")
        if not has_dom:
            errors.append(f"System {sid} missing BELONGS_TO domain edge")

    # 4. Brain-Body Parity & Coupling Invariant (INV-PARITY)
    blocks = [n["id"] for n in nodes if n["type"] == "session_block"]
    blocks_targeting_brain = {
        e["source"]
        for e in edges
        if e["predicate"] == "TARGETS"
        and e["source"] in by_id
        and by_id[e["source"]]["type"] == "session_block"
        and e["target"] in by_id
        and by_id[e["target"]].get("domain_id") == "DOM-BRAIN"
    }
    if blocks and len(blocks_targeting_brain) / len(blocks) < 0.5:
        errors.append(
            f"INV-PARITY failure: only {len(blocks_targeting_brain)}/{len(blocks)} session blocks target DOM-BRAIN (<50%)"
        )

    couplings = [e for e in edges if e["predicate"] == "COUPLES_TO"]
    cross_domain_couplings = [
        e for e in couplings
        if e["source"] in by_id and e["target"] in by_id
        and by_id[e["source"]].get("domain_id") != by_id[e["target"]].get("domain_id")
    ]
    if len(cross_domain_couplings) < 5:
        errors.append(f"INV-PARITY failure: expected >=5 cross-domain Brain<->Body COUPLES_TO edges, got {len(cross_domain_couplings)}")

    # 5. Tension closure & risk mitigation coverage
    for n in nodes:
        if n["type"] == "tension":
            if not any(e["predicate"] == "RESOLVED_BY" for e in outgoing[n["id"]]):
                errors.append(f"Tension {n['id']} has no RESOLVED_BY edge to a session block")
        elif n["type"] == "risk_gate":
            if not any(e["predicate"] == "MITIGATES" for e in incoming[n["id"]]):
                errors.append(f"Risk gate {n['id']} has no MITIGATES edge")

    return errors, warnings


def validate_profile(profile: dict[str, Any], graph: dict[str, Any]) -> list[str]:
    """Validate an athlete profile against required fields and ontology sport IDs."""
    errors: list[str] = []
    req_top = (
        "schema_version", "athlete_id", "demographics", "stage",
        "coaching_mode", "tissue_phenotype", "body_state", "brain_state",
        "colorado_sports", "logistics",
    )
    for k in req_top:
        if k not in profile:
            errors.append(f"Profile missing required field: {k}")
    if errors:
        return errors

    sport_ids = {n["id"] for n in graph["nodes"] if n["type"] == "sport_domain"}
    for sid in profile["colorado_sports"].get("target_sport_ids", []):
        if sid not in sport_ids:
            errors.append(f"Profile references unknown sport ID: {sid}")

    if profile["body_state"].get("l5s1_traffic_light") not in ("green", "yellow", "red"):
        errors.append("Invalid body_state.l5s1_traffic_light")
    if profile["brain_state"].get("concussion_hae_traffic_light") not in ("green", "yellow_monitor", "red_stop"):
        errors.append("Invalid brain_state.concussion_hae_traffic_light")
    sleep_h = profile["brain_state"].get("avg_sleep_hours", 0)
    if not (3.0 <= sleep_h <= 12.0):
        errors.append(f"Unrealistic avg_sleep_hours: {sleep_h}")
    return errors


def validate_catalog(catalog: dict[str, Any], graph: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Cross-validate exercise-catalog.json against ontology-graph.json and mode/safety invariants."""
    errors: list[str] = []
    warnings: list[str] = []

    req_top = (
        "schema_version", "catalog_version", "last_verified",
        "category_taxonomy", "equipment_vocabulary", "modifiers", "exercises",
    )
    for k in req_top:
        if k not in catalog:
            errors.append(f"Catalog missing required top-level key: {k}")
    if errors:
        return errors, warnings

    by_id = {n["id"]: n for n in graph["nodes"]}
    master_ids = {n["id"] for n in graph["nodes"] if n["type"] == "lineage"}
    evd_ids = {n["id"] for n in graph["nodes"] if n["type"] == "evidence"}
    sys_ids = {n["id"] for n in graph["nodes"] if n["type"] == "biological_system"}
    blk_ids = {n["id"] for n in graph["nodes"] if n["type"] == "session_block"}
    sport_ids = {n["id"] for n in graph["nodes"] if n["type"] == "sport_domain"}

    valid_cats = set(catalog["category_taxonomy"].keys())
    valid_equip = set(catalog["equipment_vocabulary"])

    # 1. Validate modifiers
    mod_ids: set[str] = set()
    masters_covered: set[str] = set()
    for idx, mod in enumerate(catalog["modifiers"]):
        mid = mod.get("id", "")
        if not re.match(r"^MOD-[A-Z0-9-]+$", mid):
            errors.append(f"Modifier #{idx} invalid ID '{mid}'")
        if mid in mod_ids:
            errors.append(f"Duplicate modifier ID: {mid}")
        mod_ids.add(mid)
        for m in mod.get("master_ids", []):
            if m not in master_ids:
                errors.append(f"Modifier {mid} references unknown master '{m}'")
            else:
                masters_covered.add(m)
        for ev in mod.get("evidence_ids", []):
            if ev not in evd_ids:
                errors.append(f"Modifier {mid} references unknown evidence '{ev}'")
        for b in mod.get("applies_to_blocks", []):
            if b not in blk_ids:
                errors.append(f"Modifier {mid} references unknown block '{b}'")
        for c in mod.get("applies_to_categories", []):
            if c not in valid_cats:
                errors.append(f"Modifier {mid} references unknown category '{c}'")

    # 2. Validate exercises
    ex_ids: set[str] = set()
    for idx, item in enumerate(catalog["exercises"]):
        eid = item.get("id", "")
        if not re.match(r"^EX-[A-Z0-9-]+$", eid):
            errors.append(f"Exercise #{idx} invalid ID '{eid}'")
        if eid in ex_ids:
            errors.append(f"Duplicate exercise ID: {eid}")
        ex_ids.add(eid)

    systems_covered: set[str] = set()
    blocks_covered: set[str] = set()
    cats_covered: set[str] = set()
    zero_gym_blocks: set[str] = set()
    yellow_blocks: set[str] = set()
    tendon_rehab_covered: set[str] = set()
    multi_cat_count = 0

    for item in catalog["exercises"]:
        eid = item["id"]
        if len(item.get("categories", [])) > 1:
            multi_cat_count += 1
        for m in item.get("master_ids", []):
            if m not in master_ids:
                errors.append(f"Exercise {eid} references unknown master '{m}'")
            else:
                masters_covered.add(m)
        for ev in item.get("evidence_ids", []):
            if ev not in evd_ids:
                errors.append(f"Exercise {eid} references unknown evidence '{ev}'")
        for c in item.get("categories", []):
            if c not in valid_cats:
                errors.append(f"Exercise {eid} references unknown category '{c}'")
            else:
                cats_covered.add(c)
        for b in item.get("blocks", []):
            if b not in blk_ids:
                errors.append(f"Exercise {eid} references unknown block '{b}'")
            else:
                blocks_covered.add(b)
        for s in item.get("system_ids", []):
            if s not in sys_ids:
                errors.append(f"Exercise {eid} references unknown system '{s}'")
            else:
                systems_covered.add(s)
        for sp in item.get("sport_ids", []):
            if sp not in sport_ids:
                errors.append(f"Exercise {eid} references unknown sport '{sp}'")
        for eq in item.get("equipment_required", []):
            if eq not in valid_equip:
                errors.append(f"Exercise {eid} uses undeclared equipment token '{eq}'")

        if item.get("l5s1_clearance") not in VALID_L5S1_CLEARANCES:
            errors.append(f"Exercise {eid} invalid l5s1_clearance '{item.get('l5s1_clearance')}'")
        if item.get("concussion_clearance") not in VALID_CONCUSSION_CLEARANCES:
            errors.append(f"Exercise {eid} invalid concussion_clearance '{item.get('concussion_clearance')}'")
        if item.get("fatigue_cost") not in VALID_FATIGUE_COSTS:
            errors.append(f"Exercise {eid} invalid fatigue_cost '{item.get('fatigue_cost')}'")
        if item.get("min_stage") not in (1, 2, 3):
            errors.append(f"Exercise {eid} invalid min_stage '{item.get('min_stage')}'")

        for link_key in ("progresses_from", "progresses_to"):
            target = item.get(link_key)
            if target and target not in ex_ids:
                errors.append(f"Exercise {eid} dangling {link_key} -> '{target}'")

        if item.get("min_stage") == 1 and not item.get("equipment_required"):
            zero_gym_blocks.update(item.get("blocks", []))
        if item.get("l5s1_clearance") in ("yellow_safe", "red_safe"):
            yellow_blocks.update(item.get("blocks", []))
        for tr in item.get("tendon_rehab_for", []):
            if tr not in REQUIRED_TENDON_REGIONS:
                errors.append(f"Exercise {eid} invalid tendon_rehab_for '{tr}'")
            else:
                tendon_rehab_covered.add(tr)
        for ta in item.get("tendon_avoid_during", []):
            if ta not in REQUIRED_TENDON_REGIONS:
                errors.append(f"Exercise {eid} invalid tendon_avoid_during '{ta}'")

        cues = item.get("cues", {})
        for ck in ("internal", "external", "differential", "safety"):
            if len(cues.get(ck, "").strip()) < 8:
                errors.append(f"Exercise {eid} missing substantive cues.{ck}")

    # 3. Completeness & safety coverage invariants
    for missing_sys in sorted(sys_ids - systems_covered):
        errors.append(f"Catalog coverage failure: ontology system {missing_sys} has 0 exercises")
    for missing_blk in sorted(blk_ids - blocks_covered):
        errors.append(f"Catalog coverage failure: session block {missing_blk} has 0 exercises")
    for missing_mst in sorted(master_ids - masters_covered):
        errors.append(f"Catalog coverage failure: practitioner lineage {missing_mst} has 0 exercises/modifiers")
    for missing_cat in sorted(valid_cats - cats_covered):
        errors.append(f"Catalog coverage failure: category '{missing_cat}' has 0 exercises")
    for missing_zg in sorted(blk_ids - zero_gym_blocks):
        errors.append(f"Travel Zero-Gym coverage failure: {missing_zg} has 0 Stage-1 zero-equipment exercises")
    for missing_ylw in sorted((blk_ids - {"BLK-03"}) - yellow_blocks):
        errors.append(f"Yellow-Day L5-S1 coverage failure: {missing_ylw} has 0 yellow/red-safe exercises")
    for missing_tnd in sorted(REQUIRED_TENDON_REGIONS - tendon_rehab_covered):
        errors.append(f"Tendon-Flare rehab failure: missing Baar 3LD rehab exercise for '{missing_tnd}'")

    if multi_cat_count < 20:
        warnings.append(f"Low multi-category spanning count: {multi_cat_count}")

    return errors, warnings


def print_brain_body_audit(data: dict[str, Any]) -> None:
    by_id = {n["id"]: n for n in data["nodes"]}
    incoming: dict[str, list[dict[str, Any]]] = defaultdict(list)
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in data["edges"]:
        outgoing[e["source"]].append(e)
        incoming[e["target"]].append(e)

    print("=== BRAIN + BODY ONTOLOGY PARITY AUDIT ===")
    for dom_id in ("DOM-BRAIN", "DOM-BODY"):
        systems = [n for n in data["nodes"] if n["type"] == "biological_system" and n.get("domain_id") == dom_id]
        print(f"\n[{dom_id}] {by_id[dom_id]['name']} ({len(systems)} subsystems)")
        for s in systems:
            blks = sorted({e["source"] for e in incoming[s["id"]] if e["predicate"] == "TARGETS"})
            evds = sorted({e["target"] for e in outgoing[s["id"]] if e["predicate"] == "SUPPORTED_BY"})
            print(f"  - {s['id']:18s} | Blocks: {', '.join(blks):22s} | Evidence: {', '.join(evds)}")
            print(f"    Weekly MED: {s.get('weekly_med', 'N/A')}")

    couplings = [e for e in data["edges"] if e["predicate"] == "COUPLES_TO"]
    print(f"\n[DOM-BRIDGE] Explicit Bidirectional Couplings ({len(couplings)} loops)")
    for e in couplings:
        print(f"  - {e['source']:18s} --[{e['coupling_mechanism']}]--> {e['target']:18s} ({', '.join(e.get('evidence_ids', []))})")

    grade_counts = Counter(n["evidence_grade"] for n in data["nodes"] if n["type"] == "evidence")
    print("\n[EPISTEMIC DISTRIBUTION]")
    for g, cnt in sorted(grade_counts.items()):
        print(f"  - {g:32s}: {cnt}")


def trace_node(data: dict[str, Any], node_id: str) -> int:
    by_id = {n["id"]: n for n in data["nodes"]}
    if node_id not in by_id:
        print(f"ERROR: Node '{node_id}' not found.", file=sys.stderr)
        return 1
    n = by_id[node_id]
    print(f"{n['id']} ({n['type']}) — {n['name']}")
    print(f"  Summary: {n['summary']}")
    if n.get("weekly_med"):
        print(f"  Weekly MED: {n['weekly_med']}")
    if n.get("caveat"):
        print(f"  Caveat: {n['caveat']}")

    print("\n  Outgoing edges:")
    for e in data["edges"]:
        if e["source"] == node_id:
            extra = f" [{e['coupling_mechanism']}]" if e.get("coupling_mechanism") else ""
            print(f"    --{e['predicate']}{extra}--> {e['target']} ({by_id[e['target']]['name']})")
    print("\n  Incoming edges:")
    for e in data["edges"]:
        if e["target"] == node_id:
            extra = f" [{e['coupling_mechanism']}]" if e.get("coupling_mechanism") else ""
            print(f"    <--{e['predicate']}{extra}-- {e['source']} ({by_id[e['source']]['name']})")
    return 0


def run_self_test() -> int:
    """Verify validator catches real broken graphs/catalogs and passes canonical assets."""
    base = load_json(DEFAULT_GRAPH)
    errs, _ = validate_graph(base)
    assert not errs, f"Canonical graph failed validation: {errs}"

    # 1. Catch dangling edge target
    bad1 = copy.deepcopy(base)
    bad1["edges"].append({
        "id": "E-999",
        "predicate": "TARGETS",
        "source": "BLK-01",
        "target": "SYS-DOES-NOT-EXIST",
        "rationale": "Synthetic dangling target test",
    })
    e1, _ = validate_graph(bad1)
    assert any("dangling target" in m for m in e1), f"Failed to catch dangling target: {e1}"

    # 2. Catch missing caveat on empirical coaching model
    bad2 = copy.deepcopy(base)
    for n in bad2["nodes"]:
        if n["id"] == "EVD-COACHING-NEUROFASCIAL":
            n["caveat"] = ""
    e2, _ = validate_graph(bad2)
    assert any("explicit caveat" in m for m in e2), f"Failed to catch missing caveat: {e2}"

    # 3. Catch broken Brain-Body parity (removing glymphatic brain subsystem)
    bad3 = copy.deepcopy(base)
    bad3["nodes"] = [n for n in bad3["nodes"] if n["id"] != "SYS-BRN-GLYMPH"]
    bad3["edges"] = [e for e in bad3["edges"] if e["source"] != "SYS-BRN-GLYMPH" and e["target"] != "SYS-BRN-GLYMPH"]
    e3, _ = validate_graph(bad3)
    assert any("INV-PARITY" in m for m in e3), f"Failed to catch missing Brain subsystem: {e3}"

    # 4. Validate worked athlete profile
    prof = load_json(DEFAULT_PROFILE)
    pe = validate_profile(prof, base)
    assert not pe, f"Default profile failed validation: {pe}"

    # 5. Validate canonical exercise catalog & catch broken catalog references
    cat = load_json(DEFAULT_CATALOG)
    ce, cw = validate_catalog(cat, base)
    assert not ce, f"Canonical catalog failed validation: {ce}"

    bad_cat = copy.deepcopy(cat)
    bad_cat["exercises"][0]["master_ids"] = ["MST-99"]
    bad_cat["exercises"][0]["categories"] = ["not_a_real_category"]
    bce, _ = validate_catalog(bad_cat, base)
    assert any("unknown master" in m for m in bce), f"Failed to catch unknown master in catalog: {bce}"
    assert any("unknown category" in m for m in bce), f"Failed to catch unknown category in catalog: {bce}"

    print(
        f"SELF-TEST PASSED: all 6 regression checks + canonical ontology + athlete profile "
        f"+ exercise catalog ({len(cat['exercises'])} exercises, {len(cat['modifiers'])} modifiers) verified."
    )
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2

    cmd = argv[1]
    if cmd == "self-test":
        return run_self_test()

    if cmd == "validate":
        path = Path(argv[2]) if len(argv) > 2 else DEFAULT_GRAPH
        data = load_json(path)
        errs, warns = validate_graph(data)
        for w in warns:
            print(f"WARNING: {w}")
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            print(f"VALIDATION FAILED ({len(errs)} errors).", file=sys.stderr)
            return 1
        counts = Counter(n["type"] for n in data["nodes"])
        print(f"VALIDATION PASSED: {len(data['nodes'])} nodes, {len(data['edges'])} edges.")
        print("Node breakdown:", dict(sorted(counts.items())))
        return 0

    if cmd == "validate-catalog":
        c_path = Path(argv[2]) if len(argv) > 2 else DEFAULT_CATALOG
        g_path = Path(argv[3]) if len(argv) > 3 else DEFAULT_GRAPH
        cat = load_json(c_path)
        graph = load_json(g_path)
        errs, warns = validate_catalog(cat, graph)
        for w in warns:
            print(f"WARNING: {w}")
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            print(f"CATALOG VALIDATION FAILED ({len(errs)} errors).", file=sys.stderr)
            return 1
        multi = sum(1 for e in cat["exercises"] if len(e["categories"]) > 1)
        zero_gym = sum(1 for e in cat["exercises"] if e["min_stage"] == 1 and not e["equipment_required"])
        print(
            f"CATALOG VALIDATION PASSED: {len(cat['exercises'])} exercises "
            f"({multi} multi-category, {zero_gym} Stage-1 zero-equipment), "
            f"{len(cat['modifiers'])} modifiers, {len(cat['category_taxonomy'])} categories."
        )
        return 0

    if cmd == "audit-brain-body":
        path = Path(argv[2]) if len(argv) > 2 else DEFAULT_GRAPH
        data = load_json(path)
        errs, _ = validate_graph(data)
        if errs:
            print(f"ERROR: Graph has {len(errs)} validation error(s); run `validate` first.", file=sys.stderr)
            return 1
        print_brain_body_audit(data)
        return 0

    if cmd == "trace":
        if len(argv) < 3:
            print("Usage: validate_ontology.py trace <NODE_ID> [graph.json]", file=sys.stderr)
            return 2
        node_id = argv[2]
        path = Path(argv[3]) if len(argv) > 3 else DEFAULT_GRAPH
        return trace_node(load_json(path), node_id)

    if cmd == "validate-profile":
        p_path = Path(argv[2]) if len(argv) > 2 else DEFAULT_PROFILE
        g_path = Path(argv[3]) if len(argv) > 3 else DEFAULT_GRAPH
        errs = validate_profile(load_json(p_path), load_json(g_path))
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"PROFILE VALIDATION PASSED: {p_path.name}")
        return 0

    print(f"Unknown command: {cmd}\n{__doc__}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
