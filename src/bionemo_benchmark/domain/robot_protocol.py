"""
Opentrons OT-2 Robotic Liquid Handler Protocol Generator.
Translates NVIDIA BioNeMo retrosynthesis pathways into executable
Python lab automation scripts (Opentrons API v2.15) and wet-lab SOP cards.
"""

import datetime
import re
from typing import Any

from bionemo_benchmark.core.models import RetrosynthesisPlan, RetrosynthesisStep

_RXN_BLOCK_ROWS = "ABCD"
_PLATE_96_ROWS = "ABCDEFGH"
_MAX_DEST_VOL_UL = 200
_SENSITIVE_SOLVENTS = ("DMSO", "DMF", "DCM", "CH2CL2", "DICHLOROMETHANE", "TOLUENE", "DIOXANE")


def _reaction_block_well(index_1based: int) -> str:
    """Maps 1-based step index onto a 4x6 24-well aluminum block (A1..D6)."""
    zero_idx = (index_1based - 1) % 24
    row = _RXN_BLOCK_ROWS[zero_idx // 6]
    col = (zero_idx % 6) + 1
    return f"{row}{col}"


def _collection_plate_well(index_1based: int) -> str:
    """Maps 1-based step index onto a 96-well plate (A1..H12)."""
    zero_idx = (index_1based - 1) % 96
    row = _PLATE_96_ROWS[zero_idx // 12]
    col = (zero_idx % 12) + 1
    return f"{row}{col}"


def _escape_markdown(text: Any) -> str:
    """Neutralizes Markdown metacharacters and control newlines in untrusted fields."""
    s = re.sub(r"[\r\n\t]+", " ", str(text or "")).strip()
    return re.sub(r"([\\`*_{}\[\]()#<>|])", r"\\\1", s)


def _detect_sensitive_solvents(reagents: list[str], reaction_type: str) -> list[str]:
    joined = f"{reaction_type} {' '.join(reagents)}".upper()
    return [s for s in _SENSITIVE_SOLVENTS if s in joined]

OT2_TEMPLATE = '''"""
================================================================================
UNVALIDATED COMPUTATIONAL PROTOCOL FOR RESEARCH USE ONLY
Liquid-Handling Plate Setup Only -- Dry-Run Simulation Required
Generated algorithmically by the BioNeMo NIM Benchmark Suite (Open Source).
Dry-run via `opentrons_simulate` and manual labware/volume verification are
required before hardware execution. Thermal reaction, inert-atmosphere, and
purification steps are performed off-deck.
================================================================================
Opentrons OT-2 Automated Liquid-Handling Plate Setup Protocol
Target Candidate: {candidate_id_safe}
Synthetic Route: {num_steps} Steps ({feasibility_safe})
Generated: {timestamp}
"""

from opentrons import protocol_api

metadata = {{
    "protocolName": {protocol_name_repr},
    "author": "BioNeMo NIM Benchmark Suite (Open Source)",
    "description": {description_repr},
    "apiLevel": "2.15"
}}

CAMPAIGN_SPEC = {{
    "candidate_id": {candidate_id_repr},
    "feasibility": {feasibility_repr},
    "num_steps": {num_steps},
}}

SYNTHESIS_STEPS = {steps_repr}


def run(protocol: protocol_api.ProtocolContext):
    # ================= DECK SETUP =================
    tips_300 = protocol.load_labware("opentrons_96_tiprack_300ul", 1)
    reagents = protocol.load_labware("nest_12_reservoir_15ml", 2)
    temp_mod = protocol.load_module("temperature module gen2", 3)
    rxn_block = temp_mod.load_labware("opentrons_24_aluminumblock_nest_1.5ml_snapcap")
    collection_plate = protocol.load_labware("nest_96_wellplate_200ul_flat", 4)
    tips_1000 = protocol.load_labware("opentrons_96_tiprack_1000ul", 5)

    p300 = protocol.load_instrument("p300_single_gen2", "left", tip_racks=[tips_300])
    p1000 = protocol.load_instrument("p1000_single_gen2", "right", tip_racks=[tips_1000])

    protocol.comment("Starting Plate Setup for " + CAMPAIGN_SPEC["candidate_id"])
    protocol.comment("Route Assessment: " + CAMPAIGN_SPEC["feasibility"])
    temp_mod.set_temperature(celsius=25)

    for step in SYNTHESIS_STEPS:
        dest_well = rxn_block[step["dest_well"]]
        collection_well = collection_plate[step["collection_well"]]
        protocol.comment(f"Step {{step['step_number']}}: {{step['reaction_type']}}")
        if step.get("throttle_flow"):
            p300.flow_rate.aspirate = 45
            p300.flow_rate.dispense = 45
            protocol.comment(
                "WARNING: Viscous/volatile solvent ("
                + ", ".join(step.get("sensitive_solvents", []))
                + ") detected -- flow rate throttled; verify polypropylene labware compatibility."
            )
        else:
            p300.flow_rate.aspirate = 92.86
            p300.flow_rate.dispense = 92.86

        reactant_vol = min(step["reactant_vol_ul"], 200)
        reagent_vol = min(step["reagent_vol_ul"], 200)
        for well_id in step["reactant_wells"]:
            p300.pick_up_tip()
            p300.aspirate(reactant_vol, reagents[well_id])
            p300.dispense(reactant_vol, dest_well)
            p300.mix(3, min(80, max(20, reactant_vol // 2)), dest_well)
            p300.drop_tip()
        for well_id in step["reagent_wells"]:
            p300.pick_up_tip()
            p300.aspirate(reagent_vol, reagents[well_id])
            p300.dispense(reagent_vol, dest_well)
            p300.mix(4, min(80, max(20, reagent_vol)), dest_well)
            p300.drop_tip()

        transfer_vol = min(step["total_vol_ul"], 200)
        p1000.pick_up_tip()
        p1000.aspirate(transfer_vol, dest_well)
        p1000.dispense(transfer_vol, collection_well)
        p1000.drop_tip()

    temp_mod.set_temperature(celsius=4)
    protocol.comment("Plate setup complete. Holding at 4 C for off-deck processing.")
'''


def generate_ot2_protocol(
    plan: RetrosynthesisPlan | None = None,
    lead_id: str | None = None,
    lead_smiles: str | None = None,
    synthesis_steps: list[dict[str, Any]] | None = None,
    **kwargs,
) -> str:
    """
    Generates CWE-94-safe Opentrons API v2.15 Python protocol string.
    """
    if plan is None:
        cid = lead_id or kwargs.get("candidate_id", "LEAD-001")
        sm = lead_smiles or kwargs.get("smiles", "CC(=O)N1CCNCC1")
        steps_raw = synthesis_steps or []
        parsed_steps = []
        for idx, s in enumerate(steps_raw, start=1):
            if isinstance(s, RetrosynthesisStep):
                parsed_steps.append(s)
            elif isinstance(s, dict):
                parsed_steps.append(
                    RetrosynthesisStep(
                        step_number=s.get("step", idx),
                        reaction_type=s.get("reaction_type", "Coupling"),
                        reaction_smarts="",
                        reactants=s.get("reactants", [{"name": f"Reactant_{idx}"}]),
                        reagents=s.get("reagents", ["DIPEA", "DMF"]),
                        product_smiles=sm,
                        estimated_yield_pct=float(s.get("yield_pct", 85.0)),
                        difficulty=s.get("difficulty", "Heuristic"),
                    )
                )
        plan = RetrosynthesisPlan(
            candidate_id=cid,
            target_smiles=sm,
            num_steps=len(parsed_steps) or 1,
            overall_feasibility="Heuristic BRICS / Literature Precedent"
            if len(parsed_steps) <= 2
            else "Multi-Step Heuristic Route",
            steps=parsed_steps,
            starting_materials=["Heuristic Terminal Fragment A", "Heuristic Terminal Fragment B"],
        )

    from bionemo_benchmark.infra.security_sentinel import SafeSanitizer

    safe_candidate_id = SafeSanitizer.sanitize_code_literal(plan.candidate_id, 40) or "LEAD-001"
    raw_feasibility = str(plan.overall_feasibility).replace("Commercially Accessible", "Heuristic BRICS / Literature Precedent")
    safe_feasibility = SafeSanitizer.sanitize_code_literal(raw_feasibility, 60) or "Heuristic"

    steps_payload: list[dict[str, Any]] = []
    reactant_cursor = 0
    reagent_cursor = 0
    for idx, step in enumerate(plan.steps, start=1):
        safe_rxn_type = SafeSanitizer.sanitize_code_literal(step.reaction_type, 60) or "Step"
        safe_difficulty = SafeSanitizer.sanitize_code_literal(step.difficulty, 40) or "Heuristic"
        # Disjoint reservoir partitioning: reactants A1..A6, reagents A7..A12
        n_reactants = max(1, min(len(step.reactants), 4))
        n_reagents = max(1, min(len(step.reagents), 4))
        reactant_wells = [f"A{((reactant_cursor + i) % 6) + 1}" for i in range(n_reactants)]
        reactant_cursor += n_reactants
        reagent_wells = [f"A{7 + ((reagent_cursor + i) % 6)}" for i in range(n_reagents)]
        reagent_cursor += n_reagents

        # Enforce <= 200 uL destination volume cap per well
        reactant_vol_ul = min(100, max(20, 120 // n_reactants))
        reagent_vol_ul = min(60, max(15, (_MAX_DEST_VOL_UL - n_reactants * reactant_vol_ul) // n_reagents))
        total_vol_ul = min(_MAX_DEST_VOL_UL, n_reactants * reactant_vol_ul + n_reagents * reagent_vol_ul)
        sensitive = _detect_sensitive_solvents(step.reagents, step.reaction_type)

        steps_payload.append(
            {
                "step_number": int(step.step_number),
                "reaction_type": safe_rxn_type,
                "difficulty": safe_difficulty,
                "dest_well": _reaction_block_well(idx),
                "collection_well": _collection_plate_well(idx),
                "reactant_wells": reactant_wells,
                "reagent_wells": reagent_wells,
                "reactant_vol_ul": reactant_vol_ul,
                "reagent_vol_ul": reagent_vol_ul,
                "total_vol_ul": total_vol_ul,
                "throttle_flow": bool(sensitive),
                "sensitive_solvents": sensitive,
            }
        )

    if not steps_payload:
        steps_payload.append(
            {
                "step_number": 1,
                "reaction_type": "Stock Plate Setup",
                "difficulty": "Heuristic",
                "dest_well": "A1",
                "collection_well": "A1",
                "reactant_wells": ["A1"],
                "reagent_wells": ["A7"],
                "reactant_vol_ul": 120,
                "reagent_vol_ul": 50,
                "total_vol_ul": 170,
                "throttle_flow": False,
                "sensitive_solvents": [],
            }
        )

    return OT2_TEMPLATE.format(
        candidate_id_safe=safe_candidate_id,
        num_steps=plan.num_steps,
        feasibility_safe=safe_feasibility,
        timestamp=datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC"),
        protocol_name_repr=repr(f"BioNeMo Plate Setup: {safe_candidate_id}"),
        description_repr=repr(f"Liquid-handling plate setup for {safe_candidate_id} (Unvalidated)"),
        candidate_id_repr=repr(safe_candidate_id),
        feasibility_repr=repr(safe_feasibility),
        steps_repr=repr(steps_payload),
    )


def generate_lab_card(
    plan: RetrosynthesisPlan | None = None,
    lead_id: str | None = None,
    target_name: str | None = None,
    synthesis_steps: list[dict[str, Any]] | None = None,
    **kwargs,
) -> str:
    """
    Generates standard markdown wet-lab card with reagent requirements and safety precautions.
    """
    cid = lead_id or (plan.candidate_id if plan else "LEAD-001")
    if plan is None:
        steps_raw = synthesis_steps or []
        parsed_steps = []
        for idx, s in enumerate(steps_raw, start=1):
            if isinstance(s, RetrosynthesisStep):
                parsed_steps.append(s)
            elif isinstance(s, dict):
                parsed_steps.append(
                    RetrosynthesisStep(
                        step_number=s.get("step", idx),
                        reaction_type=s.get("reaction_type", "Coupling"),
                        reaction_smarts="",
                        reactants=s.get("reactants", [{"name": f"Reactant_{idx}"}]),
                        reagents=s.get("reagents", ["DIPEA", "DMF"]),
                        product_smiles="CC(=O)N1CCNCC1",
                        estimated_yield_pct=float(s.get("yield_pct", 85.0)),
                        difficulty=s.get("difficulty", "Heuristic"),
                    )
                )
        plan = RetrosynthesisPlan(
            candidate_id=cid,
            target_smiles=kwargs.get("lead_smiles", "CC(=O)N1CCNCC1"),
            num_steps=len(parsed_steps) or 1,
            overall_feasibility="Heuristic BRICS / Literature Precedent",
            steps=parsed_steps,
            starting_materials=["Heuristic Terminal Fragment A", "Heuristic Terminal Fragment B"],
        )

    now_str = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC")
    feas_str = str(plan.overall_feasibility).replace("Commercially Accessible", "Heuristic BRICS / Literature Precedent")
    safe_cid = _escape_markdown(cid)
    safe_smiles = _escape_markdown(plan.target_smiles)
    safe_feas = _escape_markdown(feas_str)
    lines = [
        f"# Wet-Lab Protocol Card -- {safe_cid}",
        "> [!WARNING]",
        "> **UNVALIDATED COMPUTATIONAL PROTOCOL -- RESEARCH USE ONLY**",
        "> This protocol was algorithmically generated by the open-source BioNeMo NIM Benchmark Suite.",
        "> It has not undergone empirical wet-lab validation. Verify chemical compatibility, solvent volatility, and PPE requirements before execution.",
        "",
        f"> **Generated:** {now_str} | **Target Scaffold:** `{safe_smiles}`",
        "",
        "## 1. Route Overview",
        f"- **Synthetic Complexity:** {safe_feas}",
        f"- **Total Transformations:** {plan.num_steps} Steps",
        f"- **Estimated Turnaround Time:** {plan.estimated_turnaround_days} Days",
        "",
        "## 2. Heuristic Terminal Fragments",
    ]

    for sm in plan.starting_materials:
        lines.append(f"- [ ] **Fragment:** `{_escape_markdown(sm)}` (Heuristic Terminal Fragment)")

    lines.extend(["", "## 3. Step-by-Step Reaction Conditions"])

    for step in plan.steps:
        lines.append(f"### Step {step.step_number}: {_escape_markdown(step.reaction_type)}")
        lines.append(f"- **Difficulty:** {_escape_markdown(step.difficulty)}")
        lines.append(f"- **Illustrative Literature-Precedent Yield Estimate:** {step.estimated_yield_pct:.0f}% (Heuristic)")
        safe_reagents = ", ".join(_escape_markdown(rg) for rg in step.reagents)
        lines.append(f"- **Reagents / Catalysts:** {safe_reagents}")
        sensitive = _detect_sensitive_solvents(step.reagents, step.reaction_type)
        if sensitive:
            lines.append(
                f"- **Solvent & Labware Precaution:** Contains {', '.join(sensitive)}; throttle OT-2 pipetting flow rates and verify polypropylene reservoir/plate chemical resistance (use glass vials off-deck for DCM/toluene)."
            )
        if step.reactants:
            r_names = [f"`{_escape_markdown(r.get('name', 'Compound'))}`" for r in step.reactants]
            lines.append(f"- **Reactants:** {', '.join(r_names)}")
        lines.append("- **Quality Control:** Analyze aliquot by LC-MS (ESI+) to confirm product mass before downstream step.")
        lines.append("")

    lines.extend(
        [
            "## 4. Robotic Automation Instructions (Opentrons OT-2)",
            "1. Simulate the protocol via `opentrons_simulate` before hardware execution.",
            "2. Place 300 uL tip rack in **Slot 1** and 1000 uL tip rack in **Slot 5**.",
            "3. Prime Reagent Reservoir in **Slot 2** with stock solutions as outlined in deck map.",
            "4. Mount Temperature Module Gen2 in **Slot 3** with 24-well 1.5 mL aluminum block.",
            "5. Thermal reaction, inert-atmosphere, and purification steps are performed off-deck.",
            "",
            "---",
            "*Safety & Regulatory Notice (AGPL-3.0-only): Provided for research exploration only. "
            "NVIDIA, BioNeMo, NIM, TensorRT, and Hopper are trademarks of NVIDIA Corporation; independently developed by Aarav Jorwal (@Jorwalzzz).*",
        ]
    )

    return "\n".join(lines)
