# Brain + Body Athletic Ontology & Method Pillar

This document is the normative **Domain-Specific Language (DSL)** for `neuro-fascial-mountain-coach`. Following Jon Holt's Method Pillar (`METHOD = PROCESS SET + FRAMEWORK`, where `FRAMEWORK = ONTOLOGY + VIEWPOINTS`, aligned with ISO/IEC/IEEE 42010 viewpoints), every workout, progression, safety rule, and research update must instantiate canonical ontological entities and trace back to graded evidence rather than ad-hoc fitness advice.

```text
+-----------------------------------------------------------------------+
| Best Practice (Peer-Reviewed Evidence & Clinical Safety Boundaries)   |
|   Neuroscience, Fascia/Spine Medicine, Motor Learning, Tendon Biology |
+-----------------------------------------------------------------------+
                  ▲                                  ▲
                  | complies with                    | complies with
+-----------------|----------------------------------|------------------+
| Method          +--- Process Set (The HOW) --------+                  |
|                 |     Intake -> Mode Selection -> 6-Block Compilation |
|                 |     -> Assess-Reassess -> HRV/Traffic-Light Gate    |
|                 |     -> Active Literature Verification               |
|                 |           | instantiates                            |
|                 |           ▼                                         |
|                 +--- Framework (The WHAT)                             |
|                          /            \                               |
|             composed of ▼              ▼ composed of                  |
|             Ontology (DSL)  ◄──────  Viewpoints (5 Stakeholder Views) |
|         assets/ontology-graph.json    Session / Brain / L5-S1 / Sport |
+-----------------------------------------------------------------------+
```

---

## 1. Core Design Principle: 50/50 Brain-Body Co-Primary Parity

Most exercise ontologies treat the brain as a subordinate motor controller ("CNS drive for bigger lifts"). This ontology enforces **architectural parity** across three top-level domains:

| Domain ID | Domain Name | Role in the Closed Loop |
|---|---|---|
| `DOM-BRAIN` | **Brain & Cognitive Longevity** | Hippocampal neurogenesis, neuron survival, cortical map fidelity, sensory-cranial acuity, cerebral white-matter integrity, prefrontal/vagal regulation, overnight glymphatic clearance, and cranio-cervical TBI safety. |
| `DOM-BODY` | **Somatic, Fascial & Structural Health** | Fascial sensory-elastic matrix, foot-to-glute tensegrity, axial decompression & L5-S1 spine engine, tendon collagen mechanobiology, structural balance/RFD, and polarized altitude conditioning. |
| `DOM-BRIDGE` | **Bidirectional Brain <-> Body Couplings** | Explicit physiological feedback loops proving Brain and Body are inseparable (myokines/lactate -> BDNF, novel skill -> hippocampal neuron survival, vagus nerve -> central anti-inflammation + lumbar myofibroblast relaxation, sleep -> glymphatic clearance + motor spindles + GH collagen repair). |

> **Ontology Invariant (`INV-PARITY`)**: No training cycle is considered complete unless every `SYS-BRN-*` subsystem AND every `SYS-BDY-*` subsystem is explicitly mapped to at least one active Session Block (`BLK-*`), backed by graded Evidence (`EVD-*`), and audited via `scripts/validate_ontology.py audit-brain-body`.

---

## 2. Canonical Node Families & Shared Identifiers

Every concept in `assets/ontology-graph.json` (validated against `assets/ontology.schema.json`) belongs to one of **9 typed node families** with strict ID prefixes:

| Prefix | Node Type | Meaning | Required Fields |
|---|---|---|---|
| `DOM-` | `domain` | Top-level architectural pillar (`DOM-BRAIN`, `DOM-BODY`, `DOM-BRIDGE`) | `id`, `type`, `name`, `summary` |
| `SYS-` | `biological_system` | Physiological or neural subsystem (`SYS-BRN-*` or `SYS-BDY-*`) | `id`, `type`, `domain_id`, `name`, `mechanisms`, `failure_modes` |
| `MST-` | `lineage` | Core master (`MST-01`..`MST-08`) or supporting scientific lineage (`MST-09`..`MST-16`) | `id`, `type`, `tier` (`core_master` / `supporting_science`), `name`, `key_contribution` |
| `EVD-` | `evidence` | Graded primary citation, consensus statement, or empirical coaching model | `id`, `type`, `citation`, `identifier` (PMC/PMID/book), `evidence_grade`, `caveat` |
| `TNS-` | `tension` | Genuine conflict between frameworks + explicit context-dependent resolution | `id`, `type`, `conflict`, `resolution`, `resolved_by_blocks` |
| `RSK-` | `risk_gate` | Non-negotiable injury, spine, altitude, or concussion safety boundary | `id`, `type`, `domain_id`, `severity`, `red_flags`, `mitigation_protocol` |
| `BLK-` | `session_block` | One of the 6 sequential blocks (`BLK-01`..`BLK-06`) + overnight recovery (`BLK-07`) | `id`, `type`, `order`, `name`, `duration_min`, `brain_targets`, `body_targets` |
| `SPT-` | `sport_domain` | Colorado mountain transfer target (`SPT-SKI`, `SPT-R1`, `SPT-MTB`) | `id`, `type`, `name`, `primary_demands`, `key_risk_ids` |
| `VP-` | `viewpoint` | ISO 42010 stakeholder projection template built on the ontology | `id`, `type`, `stakeholder`, `concerns`, `included_node_types` |

---

## 3. Typed Relationship Predicates (Edge Semantics)

Edges are directed, typed, and provenance-linked (`evidence_ids[]`):

| Predicate | From -> To | Semantic Meaning |
|---|---|---|
| `BELONGS_TO` | `SYS-*` -> `DOM-*` | Assigns a biological/neural subsystem to Brain or Body pillar |
| `TARGETS` | `BLK-*` -> `SYS-*` | Session/recovery block directly trains or maintains this subsystem |
| `INFORMS` | `MST-*` -> `SYS-*` or `BLK-*` | Practitioner/scientific lineage governs the mechanism or block design |
| `SUPPORTED_BY` | Any node -> `EVD-*` | Grounds a claim, system, or gate in graded literature/models |
| `MITIGATES` | `BLK-*` or `SYS-*` -> `RSK-*` | Training block or adaptive subsystem reduces a documented failure mode |
| `DEMANDS` | `SPT-*` -> `SYS-*` | Colorado mountain sport places high operational load on this subsystem |
| `EXPOSES_TO` | `SPT-*` -> `RSK-*` | Colorado mountain sport carries epidemiologically verified injury/fatigue risk |
| `CONFLICTS_WITH` | `MST-*` -> `MST-*` | Records an explicit scientific/coaching tension linked to a `TNS-*` node |
| `RESOLVED_BY` | `TNS-*` -> `BLK-*` | Maps how a tension is contextually resolved across blocks or phases |
| `COUPLES_TO` | `SYS-BRN-*` <-> `SYS-BDY-*` | **Bidirectional Brain <-> Body coupling** (annotated with `coupling_mechanism`, e.g., `MYOKINE_FUELS`, `SURVIVAL_GATES`, `VAGAL_DAMPENS`, `THREAT_GOVERNS`, `SLEEP_CONSOLIDATES`, `MECHANORECEPTOR_INFORMS`) |

---

## 4. Epistemic Evidence Grading Scale (Anti-Pseudoscience Gate)

Every `EVD-*` node MUST carry one of six explicit epistemic grades so users and AI agents never confuse an animal study or coaching heuristic with a human randomized controlled trial:

| `evidence_grade` | Definition | Mandatory Caveat Policy |
|---|---|---|
| `peer_reviewed_rct_meta` | Human randomized controlled trials, systematic reviews, or PRISMA meta-analyses | Note heterogeneity (`I²`), sample sizes, or age cohort generalizability |
| `peer_reviewed_human_mechanistic` | Controlled human physiological, neuroimaging, EMG, or biopsy/cadaver studies | Note small `n` or lab-vs-field translation limits |
| `clinical_consensus` | Multi-author peer-reviewed consensus statements (e.g., *BJSM*, *Lancet Commission*) | Note where consensus exceeds direct RCT certainty |
| `peer_reviewed_preclinical` | Foundational animal/cellular neuroscience or mechanobiology models (e.g., rodent neurogenesis/dystonia) | Explicitly flag preclinical-to-human translation boundary |
| `empirical_coaching_model` | Field-proven coaching methodologies without full RCT isolation (e.g., Poliquin ratios, Z-Health drill grading, Xie pressure-map tensegrity, Heus Rev6) | Must state **exact evidence boundary** in `caveat` |
| `heuristic_with_caveat` | Practical adherence or proxy tools with known psychometric/biopsy limitations (e.g., Braverman temperament clusters, 85% 1RM fiber proxy) | Must cite limiting peer-reviewed study in `caveat` |

---

## 5. Canonical Viewpoints (ISO 42010 Projections)

Never invent ad-hoc summaries; project from the canonical ontology through five defined Viewpoints:

| Viewpoint ID | Name | Primary Concerns Answered |
|---|---|---|
| `VP-SESSION` | **6-Block Daily Session View** | Exact block sequence (`BLK-01`..`BLK-06` + `BLK-07` overnight consolidation) showing simultaneous Brain and Body targets per session |
| `VP-BRAIN-LONGEVITY` | **Brain Health & Cognitive Longevity Audit** | Weekly coverage check across all 7 `SYS-BRN-*` pillars (Neurogenesis, Skill Survival, Sensory-Cranial, White Matter, Vagal/HRV, Glymphatic/Sleep, Cranio-Cervical TBI) |
| `VP-L5S1-SAFETY` | **L5-S1 & Concussion Safety Gate View** | Active `RSK-*` gates, Red/Yellow/Green autoregulation, FRP flexion threshold (`74–82%`), altitude sympathetic load, and concussion stop rules |
| `VP-COLORADO-TRANSFER` | **Mountain Sport Transfer View** | Traceability from `[Ski]`, `[R1]`, `[MTB]` biomechanical & cognitive demands -> target `SYS-*` -> concrete blocks/drills |
| `VP-PERIODIZATION` | **12-Month & Mode Progression View** | Stage 1->3 gatekeepers, motor-focus shifts (Internal -> External -> Differential), and all 7 coaching modes |

---

## 6. Verification & Machine-Checkable Contracts

Validate shape, referential integrity, epistemic honesty, and Brain-Body parity with zero external dependencies:

```bash
python3 neuro-fascial-mountain-coach/scripts/validate_ontology.py validate
python3 neuro-fascial-mountain-coach/scripts/validate_ontology.py audit-brain-body
python3 neuro-fascial-mountain-coach/scripts/validate_ontology.py trace SYS-BRN-NEUROGEN
python3 neuro-fascial-mountain-coach/scripts/validate_ontology.py self-test
```

### Mandatory Ontology Invariants Checked by `validate_ontology.py`
1. **Schema & Prefix Discipline**: Every node ID matches its type prefix and is globally unique.
2. **Referential Integrity**: Every edge `source`, `target`, and `evidence_ids[]` resolves to an existing node.
3. **Zero Unbacked Systems**: Every `SYS-BRN-*` and `SYS-BDY-*` node has >=1 `SUPPORTED_BY` edge to an `EVD-*` node AND >=1 `TARGETS` edge from a `BLK-*` node.
4. **Brain-Body Parity (`INV-PARITY`)**: Both `DOM-BRAIN` and `DOM-BODY` contain >=6 active subsystems, >=50% of session blocks (`BLK-01`..`BLK-07`) explicitly advance `DOM-BRAIN`, and >=5 explicit `COUPLES_TO` bidirectional bridge edges exist between Brain and Body subsystems.
5. **Epistemic Honesty**: Every `empirical_coaching_model` and `heuristic_with_caveat` evidence node has a non-empty `caveat` field explaining its boundary.
6. **Tension Closure**: Every `TNS-*` node connects to at least one resolving block (`RESOLVED_BY`).
