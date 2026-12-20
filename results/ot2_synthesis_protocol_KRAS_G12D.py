"""
================================================================================
UNVALIDATED COMPUTATIONAL PROTOCOL FOR RESEARCH USE ONLY
Liquid-Handling Plate Setup Only -- Dry-Run Simulation Required
Generated algorithmically by the BioNeMo NIM Benchmark Suite (Open Source).
Dry-run via `opentrons_simulate` and manual labware/volume verification are
required before hardware execution. Thermal reaction, inert-atmosphere, and
purification steps are performed off-deck.
================================================================================
Opentrons OT-2 Automated Liquid-Handling Plate Setup Protocol
Target Candidate: NIM-LEAD-01-08
Synthetic Route: 1 Steps (BRICS Retrosynthetic Disconnections 1 bond-cleavage step s)
Generated: 2026-12-19 10:40 UTC
"""

from opentrons import protocol_api

metadata = {
    "protocolName": 'BioNeMo Plate Setup: NIM-LEAD-01-08',
    "author": "BioNeMo NIM Benchmark Suite (Open Source)",
    "description": 'Liquid-handling plate setup for NIM-LEAD-01-08 (Unvalidated)',
    "apiLevel": "2.15"
}

CAMPAIGN_SPEC = {
    "candidate_id": 'NIM-LEAD-01-08',
    "feasibility": 'BRICS Retrosynthetic Disconnections 1 bond-cleavage step s',
    "num_steps": 1,
}

SYNTHESIS_STEPS = [{'step_number': 1, 'reaction_type': 'BRICS Retrosynthetic Disconnections Suzuki-Miyaura Couplin', 'difficulty': 'Moderate Heuristic Illustrative Yield', 'dest_well': 'A1', 'collection_well': 'A1', 'reactant_wells': ['A1', 'A2'], 'reagent_wells': ['A7', 'A8'], 'reactant_vol_ul': 60, 'reagent_vol_ul': 40, 'total_vol_ul': 200, 'throttle_flow': True, 'sensitive_solvents': ['DIOXANE']}]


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
        protocol.comment(f"Step {step['step_number']}: {step['reaction_type']}")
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
