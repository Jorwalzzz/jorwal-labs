"""
Agentic BioNeMo - Agent 2: Generative Chemist Agent
Explores chemical latent space via NVIDIA NIM MolMIM (when live credentials are configured)
or deterministic RDKit scaffold-perturbation fallback when offline/mocked.
"""

import logging
import os
import time
from typing import Any

from rdkit import Chem

from bionemo_benchmark.core.models import AgentMessage, MoleculeCandidate, TargetProfile
from bionemo_benchmark.core.provenance import StageProvenance, StageStatus
from bionemo_benchmark.domain.scaffold_mutator import mutate_parent_scaffold
from bionemo_benchmark.infra.security_sentinel import SafeSanitizer, SecretScrubber

logger = logging.getLogger("GenerativeChemist")

MOLMIM_NIM_URL = "https://health.api.nvidia.com/v1/biology/nvidia/molmim/generate"


class GenerativeChemistAgent:
    def __init__(
        self,
        api_key: str | None = None,
        mock: bool = True,
        name: str = "GenerativeChemist",
        client: Any | None = None,
    ):
        self.client = client
        self.api_key = api_key or (client.api_key if client is not None else "") or os.getenv("NVIDIA_API_KEY", "")
        if client is not None:
            self.mock = bool(client.mock)
        else:
            self.mock = mock or (not self.api_key)
        self.name = name
        self.last_stage_provenance: StageProvenance | None = None

    def generate_derivatives(
        self,
        parent_smiles: str | TargetProfile,
        target_name: str = "",
        num_molecules: int = 15,
        steering_prompt: str = "",
        round_num: int = 1,
        num_candidates: int | None = None,
    ) -> tuple[list[MoleculeCandidate], AgentMessage]:
        """
        Executes generative exploration via NVIDIA NIM MolMIM (live) or deterministic
        RDKit scaffold-perturbation / curated SAR analog fallback (Illustrative).
        """
        if isinstance(parent_smiles, TargetProfile):
            target_name = target_name or parent_smiles.name
            parent_smiles = parent_smiles.reference_ligand_smiles
        if num_candidates is not None:
            num_molecules = num_candidates
        start_time = time.time()
        t_perf = time.perf_counter()
        candidates: list[MoleculeCandidate] = []
        stage_status = StageStatus.MOCK
        http_status: int | None = None
        nim_request_id: str | None = None
        fallback_reason: str | None = None

        if not self.mock and self.api_key:
            try:
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                }
                payload = {
                    "smi": parent_smiles,
                    "num_molecules": num_molecules,
                    "scaled_radius": 0.35,
                    "algorithm": "cma-es",
                    "property_name": "QED",
                }
                resp = SafeSanitizer.safe_http_request(
                    "POST",
                    MOLMIM_NIM_URL,
                    json_payload=payload,
                    headers=headers,
                    timeout=25.0,
                )
                http_status = resp.status_code
                if resp.status_code == 200:
                    data = resp.json()
                    molecules = data.get("molecules", [])
                    for i, m in enumerate(molecules):
                        smi = m.get("smi", "")
                        if smi:
                            candidates.append(
                                MoleculeCandidate(
                                    id=f"NIM-LEAD-{round_num:02d}-{i + 1:02d}",
                                    smiles=smi,
                                    parent_smiles=parent_smiles,
                                    generation_round=round_num,
                                )
                            )
                    verifiable_req_id = (
                        resp.headers.get("nv-request-id")
                        or resp.headers.get("x-request-id")
                        or resp.headers.get("request-id")
                    )
                    if candidates and verifiable_req_id and str(verifiable_req_id).strip():
                        stage_status = StageStatus.LIVE
                        nim_request_id = str(verifiable_req_id).strip()
                    elif candidates:
                        candidates = []
                        stage_status = StageStatus.FALLBACK
                        http_status = None
                        fallback_reason = "MolMIM NIM HTTP 200 response lacked a verifiable request ID header; switched to deterministic RDKit scaffold-perturbation fallback."
                    else:
                        stage_status = StageStatus.FALLBACK
                        http_status = None
                        fallback_reason = "MolMIM NIM returned zero valid SMILES; switched to deterministic RDKit scaffold-perturbation fallback."
                else:
                    stage_status = StageStatus.FALLBACK
                    http_status = None
                    fallback_reason = f"MolMIM NIM returned HTTP {resp.status_code}; switched to deterministic RDKit scaffold-perturbation fallback."
            except Exception as e:
                stage_status = StageStatus.FALLBACK
                http_status = None
                err_msg = SecretScrubber.scrub(str(e))
                fallback_reason = f"MolMIM NIM API failure ({type(e).__name__}: {err_msg}); switched to deterministic RDKit scaffold-perturbation fallback."
                logger.warning(
                    "MolMIM NIM API call failed (%s); falling back to deterministic RDKit scaffold perturbation.",
                    err_msg,
                )

        # Robust fallback & mock generation for target
        if not candidates:
            candidates = self._generate_target_specific_scaffolds(
                parent_smiles, target_name, num_molecules, round_num
            )

        self.last_stage_provenance = StageProvenance(
            stage_name="molmim",
            status=stage_status,
            model_id="nvidia/molmim",
            endpoint_url=MOLMIM_NIM_URL if stage_status == StageStatus.LIVE else None,
            http_status=http_status if stage_status == StageStatus.LIVE else None,
            nim_request_id=nim_request_id if stage_status == StageStatus.LIVE else None,
            latency_ms=round((time.perf_counter() - t_perf) * 1000.0, 2),
            fallback_reason=fallback_reason if stage_status == StageStatus.FALLBACK else None,
        )

        elapsed_ms = (time.time() - start_time) * 1000

        if stage_status == StageStatus.LIVE:
            thought_text = (
                f"Executed NVIDIA NIM MolMIM latent exploration (scaled radius 0.35, algorithm CMA-ES) "
                f"seeded from parent {parent_smiles[:25]}... Generated {len(candidates)} candidates in {elapsed_ms:.1f}ms. "
            )
            action_name = "MOLMIM_LATENT_EXPLORATION"
        else:
            thought_text = (
                f"Executed deterministic RDKit scaffold-perturbation fallback (Illustrative — MolMIM NIM not invoked; "
                f"no CMA-ES latent optimization performed) seeded from {parent_smiles[:25]}... "
                f"Generated {len(candidates)} deduplicated analogs for Round {round_num} in {elapsed_ms:.1f}ms. "
            )
            action_name = "RDKIT_SCAFFOLD_PERTURBATION_FALLBACK"
        if steering_prompt:
            thought_text += f"Applied round-level heuristic steering note: '{steering_prompt}'."

        message = AgentMessage(
            agent_name=self.name,
            role="Generative Chemist",
            action=action_name,
            thought=thought_text,
            output_summary=f"Generated {len(candidates)} chemical candidates for target {target_name} ({stage_status.value}).",
            status="SUCCESS",
        )
        return candidates, message

    @staticmethod
    def _deduplicate_smiles(smiles_list: list[str]) -> list[str]:
        seen: set[str] = set()
        unique: list[str] = []
        for smi in smiles_list:
            if not smi:
                continue
            mol = Chem.MolFromSmiles(smi)
            if mol is None:
                continue
            canon = Chem.MolToSmiles(mol, isomericSmiles=True)
            if canon not in seen:
                seen.add(canon)
                unique.append(canon)
        return unique

    def _generate_target_specific_scaffolds(
        self, parent_smiles: str, target_name: str, count: int, round_num: int
    ) -> list[MoleculeCandidate]:
        """Generates deduplicated deterministic analogs varied across discovery rounds."""
        upper_target = target_name.upper()
        if "KRAS" in upper_target:
            # Canonical MRTX1133 pyrido[4,3-d]pyrimidine Switch-II pocket SAR series (RDKit-verified)
            smiles_bank = [
                "C#CC1=C(C=CC2=CC(=CC(=C21)C3=NC=C4C(=C3F)N=C(N=C4N5CC6CCC(C5)N6)OCC78CCCN7CC(C8)F)O)F",
                "Oc1cc(-c2ncc3c(N4CCNCC4)nc(OC)nc3c2F)c2c(F)cccc2c1",
                "Oc1cc(-c2ncc3c(N4CC5CCC(C4)N5)nc(OCC4CCCN4C)nc3c2F)c2ccccc2c1",
                "Oc1cc(-c2ncc3c(N4CCNCC4)nc(OCC4CCCN4C)nc3c2F)c2c(F)cccc2c1",
                "Cc1ccc2cc(O)cc(-c3ncc4c(N5CC6CCC(C5)N6)nc(OC)nc4c3F)c2c1",
                "Oc1cc(-c2ncc3c(N4CC5CCC(C4)N5)nc(OCC45CCCN4CC(F)C5)nc3c2F)c2c(F)cccc2c1",
                "C#Cc1c(F)ccc2cc(O)cc(-c3ncc4c(N5CCNCC5)nc(OCC5CCCN5C)nc4c3F)c12",
                "C#Cc1c(F)ccc2cc(O)cc(-c3ncc4c(N5CC6CCC(C5)N6)nc(OC)nc4c3F)c12",
                "C#Cc1c(F)ccc2cc(O)cc(-c3ncc4c(N5CC6CCC(C5)N6)nc(OCC56CCCN5CCC6)nc4c3F)c12",
                "C#Cc1c(F)ccc2cc(O)cc(-c3ncc4c(N5CC6CCC(C5)N6)nc(OCC5CCN(C)CC5)nc4c3F)c12",
                "C#Cc1c(F)ccc2cc(O)cc(-c3ncc4c(N5CC6CCC(C5)N6)nc(OCC56CCCN5CC(F)C6)nc4c3Cl)c12",
                "C#Cc1c(Cl)ccc2cc(O)cc(-c3ncc4c(N5CC6CCC(C5)N6)nc(OCC56CCCN5CC(F)C6)nc4c3F)c12",
            ]
        elif "EGFR" in upper_target:
            # WZ4002 / Gefitinib quinazoline & pyrimidine EGFR kinase SAR series
            smiles_bank = [
                "C=CC(=O)Nc1cccc(Oc2nc(Nc3ccc(N4CCN(C)CC4)cc3OC)ncc2Cl)c1",
                "COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1",
                "COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCC1CCN(C)CC1",
                "C=CC(=O)Nc1cccc(Oc2nc(Nc3ccc(N4CCOCC4)cc3OC)ncc2Cl)c1",
                "C=CC(=O)Nc1cccc(Oc2nc(Nc3ccc(N4CCN(C)CC4)cc3OC)ncc2F)c1",
                "COc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                "COc1cc2ncnc(Nc3ccc(Br)cc3F)c2cc1OCCCN1CCOCC1",
                "C=CC(=O)Nc1cccc(Nc2nc(Nc3ccc(N4CCN(C)CC4)cc3OC)ncc2Cl)c1",
                "COc1cc2ncnc(Nc3ccc(Cl)c(F)c3)c2cc1OCC1CCOCC1",
                "COc1cc2ncnc(Nc3ccc(F)cc3Cl)c2cc1OCCCN1CCN(C)CC1",
            ]
        elif "BRAF" in upper_target:
            # Vemurafenib derivatives (7-azaindole sulfonamides)
            smiles_bank = [
                "CCCS(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(Cl)C=C4)F",
                "CCS(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(Cl)C=C4)F",
                "CC(C)S(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(Cl)C=C4)F",
                "CCCS(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(F)C=C4)F",
                "CCCS(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(C#N)C=C4)F",
                "CCCS(=O)(=O)NC1=CC(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(Cl)C=C4)F",
                "CCCS(=O)(=O)N(C)C1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(Cl)C=C4)F",
                "CCCS(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C(F)=C(C=N3)C4=CC=C(Cl)C=C4)F",
                "C1CC1S(=O)(=O)NC2=C(F)C(=C(C=C2)C(=O)C3=CNC4=C3C=C(C=N4)C5=CC=C(Cl)C=C5)F",
                "CCCS(=O)(=O)NC1=C(F)C(=C(C=C1)C(=O)C2=CNC3=C2C=C(C=N3)C4=CC=C(C(F)(F)F)C=C4)F",
            ]
        elif "MPRO" in upper_target or "SARS" in upper_target:
            # Nirmatrelvir / Mpro bioisosteric derivatives
            smiles_bank = [
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)C(F)(F)F)C(=O)NC(CC3CCNC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)C(F)F)C(=O)NC(CC3CCNC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)CC(F)(F)F)C(=O)NC(CC3CCNC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)C3CC3)C(=O)NC(CC3CCNC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)C(F)(F)F)C(=O)NC(CC3CCCNC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)C(Cl)(F)F)C(=O)NC(CC3CCNC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C3CC3)NC(=O)C(F)(F)F)C(=O)NC(CC4CCNC4=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C(C)(C)C)NC(=O)C(F)(F)F)C(=O)NC(CC3CCOC3=O)C#N)C",
                "CC1(C2C1C(N(C2)C(=O)C(C3CCOCC3)NC(=O)C(F)(F)F)C(=O)NC(CC4CCNC4=O)C#N)C",
            ]
        elif "HER2" in upper_target or "ERBB2" in upper_target:
            # Lapatinib / HER2 kinase inhibitor bioisosteric derivatives
            smiles_bank = [
                "CS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=CC(=CC=C5)F)Cl",
                "CS(=O)(=O)CCCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=CC(=CC=C5)F)Cl",
                "CCS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=CC(=CC=C5)F)Cl",
                "CS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=C(F)C=CC(=C5)F)Cl",
                "CS(=O)(=O)CCNCC1=CC=C(S1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=CC(=CC=C5)F)Cl",
                "CS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC=C(OCC5=CC(=CC=C5)F)C=C4",
                "CS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C(F)=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=CC(=CC=C5)F)Cl",
                "CS(=O)(=O)CCN1CCC(CC1)C2=CC=C(O2)C3=CC4=C(C=C3)N=CN=C4NC5=CC(=C(C=C5)OCC6=CC(=CC=C6)F)Cl",
                "CS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCCN5CCOCC5)Cl",
            ]
        else:
            smiles_bank = self._mutate_parent_scaffold(
                parent_smiles, seed=42 + round_num, max_variants=max(count, 12)
            )

        if round_num > 1 and parent_smiles:
            # Round > 1: evolve new RDKit mutations from the round seed first, then rotate unused bank entries
            mutated = self._mutate_parent_scaffold(
                parent_smiles, seed=42 + round_num * 31, max_variants=max(count, 12)
            )
            shift = ((round_num - 1) * max(1, count // 2)) % max(1, len(smiles_bank))
            rotated_bank = smiles_bank[shift:] + smiles_bank[:shift]
            combined = self._deduplicate_smiles([*mutated, *rotated_bank])
        else:
            mutated = (
                self._mutate_parent_scaffold(parent_smiles, seed=42, max_variants=max(count, 12))
                if parent_smiles
                else []
            )
            combined = self._deduplicate_smiles([*smiles_bank, *mutated])

        candidates = []
        for i, s in enumerate(combined[:count]):
            candidates.append(
                MoleculeCandidate(
                    id=f"NIM-LEAD-{round_num:02d}-{i + 1:02d}",
                    smiles=s,
                    parent_smiles=parent_smiles,
                    generation_round=round_num,
                )
            )
        return candidates

    def _mutate_parent_scaffold(
        self, parent_smiles: str, seed: int = 42, max_variants: int = 12
    ) -> list[str]:
        """Generates deterministic target-agnostic RDKit bioisostere & BRICS analogs."""
        return mutate_parent_scaffold(
            parent_smiles, seed=seed, max_variants=max_variants
        )
