"""
Agentic BioNeMo - Sequential Rule-Based Discovery Pipeline Orchestrator
Coordinates 6 sequential computational evaluation stages (offline/mock paths use
deterministic RDKit heuristics, not live LLM debate):
- Dr. Cynthia (Target Scout)
- Dr. Aris (Generative Chemist)
- Dr. Marcus (MedChem Critic & Veto Engine)
- Dr. Elena (Biophysics Docking)
- Dr. Chen (Retrosynthesis Planner)
- Dr. Sterling (Chief Scientific PI & Pareto Arbiter)
"""

import csv
import json
import logging
import os
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from rdkit import Chem

from bionemo_benchmark.agents.admet_critic import ADMETCriticAgent
from bionemo_benchmark.agents.docking_agent import BiophysicsDockingAgent
from bionemo_benchmark.agents.generative_chemist import GenerativeChemistAgent
from bionemo_benchmark.agents.pi_agent import PrincipalInvestigatorAgent
from bionemo_benchmark.agents.retrosynthesis_agent import RetrosynthesisAgent
from bionemo_benchmark.agents.target_scout import TargetScoutAgent
from bionemo_benchmark.core.client import NimBioClient
from bionemo_benchmark.core.models import (
    AgentMessage,
    CouncilMessage,
    DossierReport,
    MoleculeCandidate,
    RetrosynthesisPlan,
)
from bionemo_benchmark.core.provenance import StageProvenance, StageStatus
from bionemo_benchmark.infra.message_bus import SwarmMessageBus
from bionemo_benchmark.infra.security_sentinel import SafeSanitizer, SecretScrubber

logger = logging.getLogger("Orchestrator")
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class CouncilTurnLLMOutput(BaseModel):
    """Structured schema for a live NVIDIA NIM council commentary turn."""

    content: str = Field(..., min_length=1, max_length=1200)
    rationale: str = Field(default="", max_length=500)


class AgenticScientistOrchestrator:
    def __init__(
        self,
        api_key: str | None = None,
        mock: bool = True,
        on_message_callback: Callable[[AgentMessage], None] | None = None,
        on_council_dialogue: Callable[[CouncilMessage], None] | None = None,
        nim_client: NimBioClient | None = None,
    ):
        self.api_key = api_key or os.getenv("NVIDIA_API_KEY", "")
        self.mock = mock or (not self.api_key)
        self.nim_client = nim_client or NimBioClient(api_key=self.api_key, mock=self.mock)
        self.last_council_provenance: dict[str, Any] = {
            "mode": "deterministic_fallback",
            "live_turns": 0,
            "unverified_turns": 0,
            "fallback_turns": 0,
            "model": None,
        }
        self.on_message = on_message_callback
        self.on_council = on_council_dialogue

        # Swarm message bus for decentralized agent communication
        self.bus = SwarmMessageBus()
        if self.on_council:
            self.bus.add_global_listener(self.on_council)

        # Autonomous Sub-Agents with Personas
        self.target_scout = TargetScoutAgent(
            api_key=self.api_key, mock=self.mock, name="TargetScout"
        )
        self.generative_chemist = GenerativeChemistAgent(
            api_key=self.api_key, mock=self.mock, name="GenerativeChemist"
        )
        self.admet_critic = ADMETCriticAgent()
        self.docking_agent = BiophysicsDockingAgent(
            api_key=self.api_key, mock=self.mock, name="DiffDockDocking"
        )
        self.pi_agent = PrincipalInvestigatorAgent(name="PIParetoArbiter")
        self.retro_agent = RetrosynthesisAgent()

        self.audit_log: list[AgentMessage] = []
        self.latest_retrosynthesis_plan: RetrosynthesisPlan | None = None
        self.evolution_rounds_data: list[dict[str, Any]] = []
        self.stage_provenances: list[StageProvenance] = []

    def _emit(self, msg: AgentMessage):
        self.audit_log.append(msg)
        if self.on_message:
            self.on_message(msg)

    def _synthesize_council_turn(
        self,
        *,
        persona_name: str,
        intent: str,
        fallback_content: str,
        context: dict[str, Any],
        metadata: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """
        Optionally enriches a council turn with live NVIDIA Build / NIM chat reasoning.
        Falls back explicitly and transparently to deterministic_fallback (Illustrative)
        when offline, mocked, failing, or when output fails Pydantic validation.
        """
        enriched = dict(metadata)
        if self.mock or self.nim_client.mock:
            enriched["reasoning_source"] = "deterministic_fallback"
            enriched["is_illustrative"] = True
            enriched["fallback_reason"] = "mock_or_no_api_key"
            self.last_council_provenance["fallback_turns"] += 1
            return fallback_content, enriched

        system_prompt = (
            f"You are {persona_name} in a computational drug-discovery review panel. "
            "Respond with strict JSON only: {\"content\": \"<concise 1-3 sentence grounded commentary>\", "
            "\"rationale\": \"<short technical basis>\"}. "
            "Use ONLY the provided numeric metrics; never invent binding affinities, pIC50s, PAINS counts, "
            "H-bonds, or wet-lab claims."
        )
        user_prompt = json.dumps(
            {"intent": intent, "grounded_metrics": context},
            ensure_ascii=False,
        )
        resp = self.nim_client.chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=280,
            response_format={"type": "json_object"},
        )
        if resp.is_mock or not resp.content:
            enriched["reasoning_source"] = "deterministic_fallback"
            enriched["is_illustrative"] = True
            enriched["fallback_reason"] = SecretScrubber.scrub(resp.error or "upstream_unavailable")
            self.last_council_provenance["fallback_turns"] += 1
            return fallback_content, enriched

        raw_text = resp.content.strip()
        fence_match = _JSON_FENCE_RE.match(raw_text)
        if fence_match:
            raw_text = fence_match.group(1).strip()

        try:
            parsed = CouncilTurnLLMOutput.model_validate(json.loads(raw_text))
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            reason = SecretScrubber.scrub(f"invalid_llm_json: {exc}")
            logger.warning("Council LLM turn failed schema validation (%s); using deterministic_fallback.", reason)
            enriched["reasoning_source"] = "deterministic_fallback"
            enriched["is_illustrative"] = True
            enriched["fallback_reason"] = reason
            self.last_council_provenance["fallback_turns"] += 1
            return fallback_content, enriched

        has_req_id = bool(resp.latency.request_id and resp.latency.request_id.strip())
        enriched["reasoning_source"] = "LIVE" if has_req_id else "LIVE_UNVERIFIED_ID"
        enriched["is_illustrative"] = not has_req_id
        enriched["llm_model"] = resp.model
        enriched["nim_request_id"] = resp.latency.request_id
        enriched["rationale"] = parsed.rationale
        if has_req_id:
            self.last_council_provenance["live_turns"] += 1
        else:
            self.last_council_provenance["unverified_turns"] += 1
        self.last_council_provenance["model"] = resp.model
        return parsed.content, enriched

    def _publish_council_turn(
        self,
        *,
        agent_id: str,
        persona_name: str,
        avatar: str,
        intent: str,
        fallback_content: str,
        context: dict[str, Any],
        metadata: dict[str, Any],
    ) -> None:
        content, enriched_meta = self._synthesize_council_turn(
            persona_name=persona_name,
            intent=intent,
            fallback_content=fallback_content,
            context=context,
            metadata=metadata,
        )
        self.bus.publish(
            agent_id=agent_id,
            persona_name=persona_name,
            avatar=avatar,
            intent=intent,
            content=content,
            metadata=enriched_meta,
        )

    def run_discovery_campaign(
        self,
        target_query: str = "KRAS G12D",
        num_candidates: int = 12,
        rounds: int = 1,
        enable_feedback_loop: bool = True,
        output_dir: str = "results",
    ) -> DossierReport:
        """Executes sequential 6-agent discovery evaluation pipeline."""
        _ = enable_feedback_loop  # Retained for caller signature compatibility; pipeline runs fixed rounds.
        os.makedirs(output_dir, exist_ok=True)
        self.bus.clear()
        self.evolution_rounds_data.clear()
        self.stage_provenances.clear()
        self.last_council_provenance = {
            "mode": "deterministic_fallback",
            "live_turns": 0,
            "unverified_turns": 0,
            "fallback_turns": 0,
            "model": None,
        }

        # --- Sub-Agent 1: Target Scout (Dr. Cynthia) ---
        target_profile, scout_msg = self.target_scout.scout_target(target_query)
        if getattr(self.target_scout, "last_stage_provenance", None) is not None:
            self.stage_provenances.append(self.target_scout.last_stage_provenance)
        self._emit(scout_msg)
        scout_meta = {
            "pdb_id": target_profile.pdb_id,
            "residue_count": len(target_profile.canonical_sequence),
        }
        self._publish_council_turn(
            agent_id="scout",
            persona_name="Dr. Cynthia (Target Scout)",
            avatar="TGT",
            intent="TARGET_RESOLVED",
            fallback_content=(
                f"Structural target '{target_profile.name}' (PDB {target_profile.pdb_id}) resolved and cleaned. "
                f"Active site cleft isolated with {len(target_profile.pocket_residues)} key contact residues. "
                "Handing off to Dr. Aris for generative exploration."
            ),
            context={
                "target": target_profile.name,
                "pdb_id": target_profile.pdb_id,
                "pocket_residues": target_profile.pocket_residues,
                "residue_count": len(target_profile.canonical_sequence),
            },
            metadata=scout_meta,
        )

        all_screened: list[MoleculeCandidate] = []
        current_seed_smiles = target_profile.reference_ligand_smiles

        # Multi-Round Evolutionary Swarm Loop
        total_rounds = max(1, min(rounds, 3))
        for current_round in range(1, total_rounds + 1):
            round_candidate_count = num_candidates if current_round == 1 else 6

            # --- Sub-Agent 2: Generative Chemist (Dr. Aris) ---
            prompt_guidance = (
                ""
                if current_round == 1
                else "Evolve top Pareto lead: optimize subpocket complementarity and polar surface area"
            )
            candidates, chem_msg = self.generative_chemist.generate_derivatives(
                parent_smiles=current_seed_smiles,
                target_name=target_profile.name,
                num_molecules=round_candidate_count,
                steering_prompt=prompt_guidance,
                round_num=current_round,
            )
            chem_prov = getattr(self.generative_chemist, "last_stage_provenance", None)
            if chem_prov is not None:
                self.stage_provenances.append(chem_prov)
            self._emit(chem_msg)
            chem_is_live = chem_prov is not None and chem_prov.status == StageStatus.LIVE
            chem_desc = (
                f"[Round {current_round}] Sampled chemical latent space via NVIDIA NIM MolMIM."
                if chem_is_live
                else f"[Round {current_round}] Executed deterministic RDKit scaffold-perturbation fallback (Illustrative — MolMIM NIM inactive)."
            )
            self._publish_council_turn(
                agent_id="chemist",
                persona_name="Dr. Aris (Generative Chemist)",
                avatar="GEN",
                intent="PROPOSAL",
                fallback_content=f"{chem_desc} Generated {len(candidates)} candidate structures around seed scaffold. Submitting to Dr. Marcus for MedChem screening.",
                context={
                    "round": current_round,
                    "candidate_count": len(candidates),
                    "live_molmim": chem_is_live,
                },
                metadata={"round": current_round, "candidate_count": len(candidates)},
            )

            # --- Sub-Agent 3: MedChem Critic & Veto Loop (Dr. Marcus) ---
            evaluated_candidates, admet_msg = self.admet_critic.evaluate_candidates(
                candidates
            )
            self._emit(admet_msg)

            cleared_leads = [
                c for c in evaluated_candidates if c.admet_verdict == "PASS"
            ]
            flagged_leads = [
                c for c in evaluated_candidates if c.admet_verdict == "FLAGGED"
            ]
            rejected_leads = [
                c for c in evaluated_candidates if c.admet_verdict == "REJECT"
            ]

            # Dr. Marcus issues vetoes or clearances
            if rejected_leads:
                worst = rejected_leads[0]
                reasons = (
                    ", ".join(worst.pains_alerts)
                    if worst.pains_alerts
                    else f"SAScore {worst.sascore:.1f} / MW {worst.mw:.0f}"
                )
                self.bus.publish(
                    agent_id="critic",
                    persona_name="Dr. Marcus (MedChem Critic)",
                    avatar="MED",
                    intent="VETO",
                    content=f"VETO issued on {worst.id}: Flagged for {reasons}. Molecule is chemically unviable. Vetoing from docking pipeline.",
                    metadata={"vetoed_id": worst.id, "reasons": reasons},
                )

            self._publish_council_turn(
                agent_id="critic",
                persona_name="Dr. Marcus (MedChem Critic)",
                avatar="MED",
                intent="CLEARANCE",
                fallback_content=(
                    f"MedChem filtration complete: {len(cleared_leads)} CLEARED, {len(flagged_leads)} FLAGGED "
                    f"(advancing {len(cleared_leads) + len(flagged_leads)} candidate(s) to 3D docking; {len(rejected_leads)} VETOED)."
                ),
                context={
                    "cleared_count": len(cleared_leads),
                    "flagged_count": len(flagged_leads),
                    "rejected_count": len(rejected_leads),
                },
                metadata={
                    "cleared_count": len(cleared_leads),
                    "flagged_count": len(flagged_leads),
                    "rejected_count": len(rejected_leads),
                },
            )

            # --- Sub-Agent 4: Biophysics Docking (Dr. Elena) ---
            dockable_leads = cleared_leads + flagged_leads
            if not dockable_leads:
                self.bus.publish(
                    agent_id="critic",
                    persona_name="Dr. Marcus (MedChem Critic)",
                    avatar="STOP",
                    intent="CAMPAIGN_ABORT",
                    content="CRITICAL SAFETY STOP: All candidate molecules were strictly VETOED due to severe PAINS/toxicity alerts. Halting docking to prevent screening of toxic artifacts.",
                    metadata={"rejected_count": len(rejected_leads)},
                )
                logger.warning(
                    "All generated candidates were vetoed. Docking step aborted for this round."
                )
                continue

            docked_leads, dock_msg = self.docking_agent.dock_candidates(
                dockable_leads, target_profile
            )
            dock_prov = getattr(self.docking_agent, "last_stage_provenance", None)
            if dock_prov is not None:
                self.stage_provenances.append(dock_prov)
            self._emit(dock_msg)

            top_docked = (
                min(
                    docked_leads,
                    key=lambda x: (
                        x.binding_affinity if x.binding_affinity < 0 else 0.0,
                        -x.diffdock_confidence,
                    ),
                )
                if docked_leads
                else None
            )
            best_aff = top_docked.binding_affinity if top_docked else 0.0
            dock_is_live = dock_prov is not None and dock_prov.status == StageStatus.LIVE
            dock_desc = (
                f"NVIDIA NIM DiffDock docking complete across {len(docked_leads)} leads."
                if dock_is_live
                else f"RDKit ETKDGv3 conformer placement & heuristic pocket scoring complete across {len(docked_leads)} leads (Illustrative)."
            )
            hbond_count = sum(
                1
                for c in (top_docked.interaction_contacts if top_docked else [])
                if c.get("type") == "H-Bond"
            )
            total_contacts = len(top_docked.interaction_contacts) if top_docked else 0
            contact_note = (
                f"{hbond_count} H-bond(s) detected in 3D contact profile."
                if hbond_count > 0
                else f"{total_contacts} non-covalent contact(s) detected (0 H-bonds)."
            )
            aff_label = (
                f"ΔG = {best_aff:.2f} kcal/mol"
                if (top_docked and top_docked.binding_affinity < 0)
                else f"confidence = {top_docked.diffdock_confidence:.3f} (kcal/mol N/A)"
                if top_docked
                else "N/A"
            )

            self._publish_council_turn(
                agent_id="docker",
                persona_name="Dr. Elena (Biophysicist)",
                avatar="DCK",
                intent="DOCKING_RESULT",
                fallback_content=f"{dock_desc} Top binder {top_docked.id if top_docked else 'N/A'} achieved {aff_label}. {contact_note}",
                context={
                    "docked_count": len(docked_leads),
                    "top_id": top_docked.id if top_docked else "",
                    "top_affinity_kcal_mol": best_aff if (top_docked and top_docked.binding_affinity < 0) else None,
                    "hbond_count": hbond_count,
                    "total_contacts": total_contacts,
                    "live_diffdock": dock_is_live,
                },
                metadata={
                    "top_affinity": best_aff,
                    "top_id": top_docked.id if top_docked else "",
                    "hbond_count": hbond_count,
                },
            )

            all_screened.extend(evaluated_candidates)

            # Record round evolution telemetry
            self.evolution_rounds_data.append(
                {
                    "round": current_round,
                    "best_affinity": best_aff,
                    "avg_qed": round(
                        sum(c.qed for c in dockable_leads)
                        / max(1, len(dockable_leads)),
                        3,
                    ),
                    "cleared_count": len(cleared_leads),
                    "total_docked": len(docked_leads),
                }
            )

            # Update seed for next evolutionary round if applicable
            if top_docked and current_round < total_rounds:
                current_seed_smiles = top_docked.smiles
                self.bus.publish(
                    agent_id="pi",
                    persona_name="Dr. Sterling (Chief PI)",
                    avatar="PI",
                    intent="EVOLUTION_ORDER",
                    content=f"Round {current_round} concluded. Lead {top_docked.id} (ΔG = {best_aff:.2f} kcal/mol) selected as evolutionary seed for Round {current_round + 1}. Directing Dr. Aris to perform fine-grain bioisosteric mutation.",
                    metadata={
                        "seed_id": top_docked.id,
                        "next_round": current_round + 1,
                    },
                )

        # --- Sub-Agent 5: PI Evaluation & Multi-Objective Pareto Arbitration ---
        top_leads, pi_msg = self.pi_agent.evaluate_and_rank_leads(
            all_screened, target_profile
        )
        self._emit(pi_msg)

        prime_lead = top_leads[0] if top_leads else None
        pareto_count = sum(1 for c in all_screened if c.is_pareto_optimal)

        self._publish_council_turn(
            agent_id="pi",
            persona_name="Dr. Sterling (Chief PI)",
            avatar="PI",
            intent="CONSENSUS",
            fallback_content=(
                f"Sequential rule-based arbitration complete across all 6 pipeline agents. "
                f"Identified {pareto_count} strictly non-dominated Pareto lead(s) (binding affinity + QED + SA Score) "
                f"across {len(top_leads)} ranked top candidate(s). "
                f"Nominated Primary Clinical Candidate: {prime_lead.id if prime_lead else 'N/A'} "
                f"(ΔG = {prime_lead.binding_affinity if prime_lead else 0.0:.2f} kcal/mol, QED = {prime_lead.qed if prime_lead else 0.0:.3f})."
            ),
            context={
                "pareto_count": pareto_count,
                "ranked_count": len(top_leads),
                "nominated_lead": prime_lead.id if prime_lead else "",
                "affinity_kcal_mol": prime_lead.binding_affinity if prime_lead else None,
                "qed": round(prime_lead.qed, 3) if prime_lead else None,
            },
            metadata={
                "nominated_lead": prime_lead.id if prime_lead else "",
                "pareto_count": pareto_count,
                "ranked_count": len(top_leads),
            },
        )

        # --- Sub-Agent 6: Retrosynthesis Planner (Dr. Chen) ---
        if prime_lead:
            retro_plan = self.retro_agent.plan_synthesis_route(prime_lead)
            self.latest_retrosynthesis_plan = retro_plan
            self._publish_council_turn(
                agent_id="retro",
                persona_name="Dr. Chen (Retrosynthesis Planner)",
                avatar="RET",
                intent="RETROSYNTHESIS_SOLVED",
                fallback_content=f"Wet-lab synthesis route constructed for {prime_lead.id}: {retro_plan.num_steps}-step organic procedure ({retro_plan.overall_feasibility}). Starting from commercially available precursors ({', '.join(retro_plan.starting_materials[:2])}).",
                context={
                    "lead_id": prime_lead.id,
                    "steps": retro_plan.num_steps,
                    "feasibility": retro_plan.overall_feasibility,
                    "starting_materials": retro_plan.starting_materials[:2],
                },
                metadata={
                    "steps": retro_plan.num_steps,
                    "feasibility": retro_plan.overall_feasibility,
                },
            )

        live_turns = self.last_council_provenance["live_turns"]
        unverified_turns = self.last_council_provenance["unverified_turns"]
        fallback_turns = self.last_council_provenance["fallback_turns"]
        if live_turns > 0 and unverified_turns == 0 and fallback_turns == 0:
            self.last_council_provenance["mode"] = "LIVE"
        elif unverified_turns > 0 and live_turns == 0 and fallback_turns == 0:
            self.last_council_provenance["mode"] = "LIVE_UNVERIFIED_ID"
        elif live_turns > 0 or unverified_turns > 0:
            self.last_council_provenance["mode"] = "HYBRID_FALLBACK"
        else:
            self.last_council_provenance["mode"] = "deterministic_fallback"

        # --- Dossier Authoring & Serialization ---
        dossier = self.pi_agent.generate_dossier(
            target_profile, all_screened, top_leads, self.audit_log
        )

        # Save Dossier Markdown
        dossier_path = os.path.join(output_dir, "CANDIDATE_SELECTION_DOSSIER.md")
        with open(dossier_path, "w", encoding="utf-8") as f:
            f.write(dossier.executive_summary)

        # Save Summary CSV
        csv_path = os.path.join(output_dir, "screened_candidates_summary.csv")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "Candidate_ID",
                    "SMILES",
                    "Binding_Affinity_kcal_mol",
                    "DiffDock_Confidence",
                    "QED",
                    "MW",
                    "LogP",
                    "TPSA",
                    "HBD",
                    "HBA",
                    "RotBonds",
                    "SAScore",
                    "PAINS_Alerts",
                    "ADMET_Verdict",
                    "Is_Pareto_Optimal",
                    "Round",
                ]
            )
            for c in all_screened:
                writer.writerow(
                    [
                        SafeSanitizer.sanitize_csv_cell(c.id),
                        SafeSanitizer.sanitize_csv_cell(c.smiles),
                        c.binding_affinity,
                        c.diffdock_confidence,
                        c.qed,
                        c.mw,
                        c.logp,
                        c.tpsa,
                        c.hbd,
                        c.hba,
                        c.rotatable_bonds,
                        c.sascore,
                        SafeSanitizer.sanitize_csv_cell(";".join(c.pains_alerts)),
                        SafeSanitizer.sanitize_csv_cell(c.admet_verdict),
                        c.is_pareto_optimal,
                        c.generation_round,
                    ]
                )

        # Save Multi-Molecule SDF for Top Leads
        sdf_path = os.path.join(output_dir, "top_leads_docked.sdf")
        writer = Chem.SDWriter(sdf_path)
        try:
            for lead in top_leads:
                mol = (
                    Chem.MolFromMolBlock(lead.pose_sdf)
                    if lead.pose_sdf
                    else Chem.MolFromSmiles(lead.smiles)
                )
                if mol:
                    mol.SetProp("_Name", lead.id)
                    mol.SetProp("Binding_Affinity_kcal_mol", f"{lead.binding_affinity:.2f}")
                    mol.SetProp("QED", f"{lead.qed:.3f}")
                    mol.SetProp("MW", f"{lead.mw:.1f}")
                    mol.SetProp("LogP", f"{lead.logp:.2f}")
                    mol.SetProp("ADMET_Verdict", lead.admet_verdict)
                    mol.SetProp("Is_Pareto_Optimal", str(lead.is_pareto_optimal))
                    writer.write(mol)
        finally:
            writer.close()

        return dossier

    def redock_modified_candidate(
        self, modified_smiles: str, target_name: str
    ) -> dict[str, Any]:
        """
        Interactive Chemical Workbench Tool (Human-in-the-Loop):
        Instantly evaluates, ADMET-cleans, and docks a human-edited or tweaked molecule.
        """
        mol = Chem.MolFromSmiles(modified_smiles)
        if not mol:
            return {"valid": False, "error": "Invalid chemical SMILES structure"}

        canonical_smiles = Chem.MolToSmiles(mol, isomericSmiles=True)
        try:
            target_profile, _ = self.target_scout.scout_target(target_name)
        except ValueError as exc:
            return {"valid": False, "error": str(exc)}

        cand = MoleculeCandidate(
            id="USER-EDIT-01",
            smiles=canonical_smiles,
            parent_smiles=target_profile.reference_ligand_smiles,
        )

        eval_cands, _ = self.admet_critic.evaluate_candidates([cand])
        if eval_cands and eval_cands[0].admet_verdict == "REJECT":
            rejected = eval_cands[0]
            return {
                "valid": False,
                "error": "; ".join(rejected.admet_notes) or "Candidate rejected by ADMET/MedChem screening.",
                "candidate_id": rejected.id,
                "smiles": rejected.smiles,
                "admet_verdict": rejected.admet_verdict,
                "pains_alerts": rejected.pains_alerts,
            }

        docked_cands, _ = self.docking_agent.dock_candidates(eval_cands, target_profile)
        if not docked_cands:
            return {
                "valid": False,
                "error": "No valid docked poses generated for candidate.",
                "candidate_id": cand.id,
                "smiles": cand.smiles,
            }

        res_cand = docked_cands[0]
        retro_plan = self.retro_agent.plan_synthesis_route(res_cand)

        return {
            "valid": True,
            "candidate_id": res_cand.id,
            "smiles": res_cand.smiles,
            "binding_affinity_kcal_mol": round(res_cand.binding_affinity, 2),
            "qed": round(res_cand.qed, 3),
            "mw": round(res_cand.mw, 1),
            "logp": round(res_cand.logp, 2),
            "sascore": round(res_cand.sascore, 2),
            "admet_verdict": res_cand.admet_verdict,
            "pains_alerts": res_cand.pains_alerts,
            "brenk_alerts": res_cand.brenk_alerts,
            "gi_absorption_high": res_cand.gi_absorption_high,
            "bbb_permeable": res_cand.bbb_permeable,
            "is_salt_desalted": res_cand.is_salt_desalted,
            "pose_sdf": res_cand.pose_sdf,
            "poses": res_cand.poses,
            "pose_validation": res_cand.pose_validation,
            "interaction_contacts": res_cand.interaction_contacts,
            "contact_residues": res_cand.contact_residues,
            "retrosynthesis": {
                "num_steps": retro_plan.num_steps,
                "feasibility": retro_plan.overall_feasibility,
                "starting_materials": retro_plan.starting_materials,
                "is_convergent": retro_plan.is_convergent,
                "route_tree": retro_plan.route_tree,
            },
        }
