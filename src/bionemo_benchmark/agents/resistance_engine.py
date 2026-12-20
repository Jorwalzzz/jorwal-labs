"""
Adaptive Resistance Escape Engine (Live ESM-2 Cosine-Delta + DiffDock Re-Docking / Honest Fallback).
Evaluates curated clinical resistance escape variants (e.g., KRAS G12D->G12C, EGFR T790M->C797S).
When live NVIDIA NIM credentials are configured and upstream returns non-mock vectors with a genuine
request ID, computes mean-pooled WT-vs-mutant ESM-2 cosine distance (`embedding_delta_metric`) and
optionally runs DiffDock re-docking against the evolved analogue. When offline or on failure, runs
seeded deterministic fallback (`provenance="SIMULATED"`, `is_illustrative=True`).
"""

import logging
import math
import random
import re
from typing import Any

from rdkit import Chem

from bionemo_benchmark.core.client import NimBioClient
from bionemo_benchmark.core.models import MoleculeCandidate, ResistanceScan, TargetProfile
from bionemo_benchmark.infra.security_sentinel import SecretScrubber

logger = logging.getLogger("ResistanceEngine")
_MUTATION_TOKEN_RE = re.compile(r"([ACDEFGHIKLMNPQRSTVWY])(\d{1,5})([ACDEFGHIKLMNPQRSTVWY])")


def _mean_pool_embedding(embeddings: Any) -> list[float] | None:
    """Mean-pools a 1D or 2D finite numeric embedding payload."""
    if not isinstance(embeddings, list) or not embeddings:
        return None
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) for v in embeddings):
        return [float(v) for v in embeddings]
    if not all(isinstance(row, list) and row for row in embeddings):
        return None
    dim = len(embeddings[0])
    if dim == 0 or not all(len(row) == dim for row in embeddings):
        return None
    sums = [0.0] * dim
    for row in embeddings:
        for idx, raw_val in enumerate(row):
            if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                return None
            fval = float(raw_val)
            if not math.isfinite(fval):
                return None
            sums[idx] += fval
    count = float(len(embeddings))
    return [val / count for val in sums]


def _cosine_distance(vec_a: list[float], vec_b: list[float]) -> tuple[float, float] | None:
    """Returns (cosine_distance, l2_delta) for equal-length non-zero finite vectors."""
    if not vec_a or len(vec_a) != len(vec_b):
        return None
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0 or not (math.isfinite(norm_a) and math.isfinite(norm_b)):
        return None
    cos_sim = max(-1.0, min(1.0, dot / (norm_a * norm_b)))
    l2_delta = math.sqrt(sum((a - b) * (a - b) for a, b in zip(vec_a, vec_b, strict=True)))
    return round(1.0 - cos_sim, 6), round(l2_delta, 6)


def _apply_point_mutation(sequence: str, mutation_label: str) -> tuple[str | None, str | None]:
    """Applies the target substitution token strictly when the WT residue matches."""
    clean_seq = sequence.strip().upper()
    if not clean_seq:
        return None, "empty_sequence"
    matches = _MUTATION_TOKEN_RE.findall(mutation_label.upper())
    if not matches:
        return None, "no_parseable_mutation"
    wt_aa, pos_str, mut_aa = matches[-1]
    idx = int(pos_str) - 1
    if not (0 <= idx < len(clean_seq)):
        return None, "position_out_of_range"
    if clean_seq[idx] != wt_aa:
        return None, f"residue_mismatch_expected_{wt_aa}_got_{clean_seq[idx]}"
    mutated = clean_seq[:idx] + mut_aa + clean_seq[idx + 1 :]
    return mutated, f"{wt_aa}{pos_str}{mut_aa}"

CLINICAL_RESISTANCE_CATALOG: dict[str, dict[str, Any]] = {
    "KRAS G12D": {
        "mutation": "G12D -> G12C (Switch-II Covalent Escape)",
        "mutation_token": "D12C",
        "hotspots": ["Gly12", "Asp12", "Tyr96", "Gln61"],
        "mechanism": "Loss of electrostatic salt bridge with Asp12 carboxylate. Leads to steric mismatch in Switch-II subpocket.",
        "evolved_suffix": "c1nn(CC(F)(F)F)cc1",
        "bioisostere_mod": "Incorporated 3-trifluoromethylpyrazole anchor to engage Tyr96 hydrophobic shelf without requiring Asp12 coordination.",
    },
    "EGFR T790M": {
        "mutation": "T790M -> C797S (Acquired Covalent Decoupling)",
        "hotspots": ["Cys797", "Met790", "Leu718", "Lys745"],
        "mechanism": "Loss of nucleophilic Cys797 thiol eliminates covalent acrylamide trapping, reducing 3rd-generation TKI binding.",
        "evolved_suffix": "c1cc(F)cc(NC(=O)C2CC2)c1",
        "bioisostere_mod": "Substituted covalent warhead with reversible cyclopropyl carboxamide engaging Lys745 via reinforced H-bond network.",
    },
    "HER2": {
        "mutation": "T798I Gatekeeper Mutation",
        "hotspots": ["Thr798", "Met801", "Cys805", "Leu726"],
        "mechanism": "Bulky isoleucine sidechain produces steric clash with quinazoline core in ATP-binding pocket.",
        "evolved_suffix": "c1nc(NC2CC2)ncc1F",
        "bioisostere_mod": "Streamlined bicyclic scaffold to 2-fluoropyrimidine core, avoiding steric clash with mutated Ile798 sidechain.",
    },
    "BRAF V600E": {
        "mutation": "V600E -> D594G Active Conformation Lock",
        "hotspots": ["Val600", "Asp594", "Lys483", "Phe595"],
        "mechanism": "Altered DFG-motif dynamics causes accelerated drug dissociation from catalytic spine.",
        "evolved_suffix": "c1c(Cl)c(F)cc(C#N)c1",
        "bioisostere_mod": "Added 2-chloro-4-fluoro-benzonitrile terminal pharmacophore for DFG-out conformation stabilization.",
    },
    "SARS-CoV-2 Mpro": {
        "mutation": "E166V / S144A Catalytic Cleft Desensitization",
        "hotspots": ["Glu166", "His41", "Cys145", "Gln189"],
        "mechanism": "S1 subsite pocket contraction disrupts lactam ring hydrogen bonding network.",
        "evolved_suffix": "C1CCC(NC(=O)CF)CC1",
        "bioisostere_mod": "Installed fluoroacetamide substituted ring to restore tight packing within constricted S1 subsite.",
    },
}


class ResistanceEscapeEngine:
    """
    Orchestrates illustrative rule-based resistance hotspot lookup and RDKit counter-design.
    """

    def __init__(
        self,
        api_key: str = "",
        mock: bool = True,
        seed: int = 42,
        client: NimBioClient | None = None,
    ):
        self.api_key = api_key
        self.mock = mock
        self.seed = seed
        self.client = client or NimBioClient(api_key=api_key, mock=mock)

    def scan_and_evolve(
        self, lead: MoleculeCandidate, target: TargetProfile, seed: int | None = None
    ) -> ResistanceScan:
        """
        Executes illustrative rule-based mutational resistance analysis (seeded RNG)
        with optional live ESM-2 NIM telemetry check when enabled.
        """
        rng = random.Random(self.seed if seed is None else seed)
        target_key = target.name
        catalog_entry = None
        for k in CLINICAL_RESISTANCE_CATALOG:
            if k.lower() in target_key.lower():
                catalog_entry = CLINICAL_RESISTANCE_CATALOG[k]
                break

        if not catalog_entry:
            hotspots = (
                target.pocket_residues[:3]
                if target.pocket_residues
                else ["Res12", "Res61", "Res96"]
            )
            mutation_label = f"{hotspots[0]} Mutational Escape"
            mechanism = "Pocket residue mutation introduces steric hindrance and disrupts hydrogen bond network."
            bioisostere_note = (
                "Restructured core pharmacophore to bypass steric collision."
            )
        else:
            hotspots = catalog_entry["hotspots"]
            mutation_label = catalog_entry["mutation"]
            mechanism = catalog_entry["mechanism"]
            bioisostere_note = catalog_entry["bioisostere_mod"]

        live_calls = 0
        embedding_delta_metric: float | None = None
        embedding_l2_delta: float | None = None
        wt_req_id: str | None = None
        mut_req_id: str | None = None
        dock_req_id: str | None = None
        scoring_method = "deterministic_fallback"
        redock_note = ""

        # 1. Baseline affinity of original lead
        orig_aff = lead.binding_affinity if lead.binding_affinity != 0.0 else -8.6

        # 2. Counter-design evolution scaffold (RDKit bioisosteric edit)
        evolved_lead_id = f"{lead.id}-EVOLVED"
        evolved_smiles, evolved_affinity = self._evolve_escape_candidate(
            lead=lead,
            target=target,
            catalog_entry=catalog_entry,
            orig_aff=orig_aff,
            rng=rng,
        )

        # 3. Live ESM-2 WT-vs-mutant cosine distance & optional DiffDock re-docking on WT scaffold
        if not self.mock and (self.api_key or not self.client.mock) and target.canonical_sequence:
            wt_seq = target.canonical_sequence.strip().upper()[:2000]
            mut_spec = (
                str(catalog_entry["mutation_token"])
                if catalog_entry and catalog_entry.get("mutation_token")
                else mutation_label
            )
            mut_seq, applied_mut = _apply_point_mutation(wt_seq, mut_spec)
            try:
                wt_resp = self.client.get_esm2_embeddings(wt_seq)
                wt_live = (
                    not wt_resp.is_mock
                    and wt_resp.latency.status_code == 200
                    and bool(wt_resp.embeddings)
                )
                if wt_live:
                    live_calls += 1
                    wt_req_id = (wt_resp.latency.request_id or "").strip() or None

                if wt_live and mut_seq is not None:
                    mut_resp = self.client.get_esm2_embeddings(mut_seq)
                    mut_live = (
                        not mut_resp.is_mock
                        and mut_resp.latency.status_code == 200
                        and bool(mut_resp.embeddings)
                    )
                    if mut_live:
                        live_calls += 1
                        mut_req_id = (mut_resp.latency.request_id or "").strip() or None
                        wt_vec = _mean_pool_embedding(wt_resp.embeddings)
                        mut_vec = _mean_pool_embedding(mut_resp.embeddings)
                        if wt_vec is not None and mut_vec is not None:
                            dist_pair = _cosine_distance(wt_vec, mut_vec)
                            if dist_pair is not None:
                                embedding_delta_metric, embedding_l2_delta = dist_pair
                                scoring_method = "esm2_cosine_delta+heuristic_affinity"
                                redock_note = f" ESM-2 WT-vs-mutant ({applied_mut}) cosine distance = {embedding_delta_metric:.6f} (L2 Δ = {embedding_l2_delta:.4f})."
                elif wt_live and mut_seq is None:
                    redock_note = f" ESM-2 mutant query skipped ({applied_mut})."
            except Exception as exc:
                logger.warning(
                    "Resistance scan ESM-2 query fell back to heuristic (%s)",
                    SecretScrubber.scrub(str(exc)),
                )

            if target.pdb_text and target.pdb_text.strip():
                try:
                    dock_resp = self.client.dock_complex(
                        protein_sequence=wt_seq,
                        ligand_smiles=evolved_smiles,
                        protein_pdb=target.pdb_text,
                        num_poses=1,
                    )
                    if (
                        not dock_resp.is_mock
                        and dock_resp.latency.status_code == 200
                        and dock_resp.poses
                    ):
                        live_calls += 1
                        dock_req_id = (dock_resp.latency.request_id or "").strip() or None
                        top_pose = dock_resp.poses[0]
                        scoring_method = (
                            "esm2_cosine_delta+diffdock_wt_scaffold_redock"
                            if embedding_delta_metric is not None
                            else "diffdock_wt_scaffold_redock"
                        )
                        redock_note += (
                            f" DiffDock WT-scaffold re-docking confidence logit = {top_pose.confidence_score:.3f} "
                            "(raw RMSD < 2 Å logit on WT PDB; kcal/mol not estimated from logit)."
                        )
                except Exception as exc:
                    logger.warning(
                        "Resistance scan DiffDock re-docking fell back (%s)",
                        SecretScrubber.scrub(str(exc)),
                    )

        # 4. Compute resistance affinity delta (heuristic estimate informed by ESM-2 cosine distance when live)
        if embedding_delta_metric is not None:
            affinity_loss = round(max(0.2, min(4.5, 1.2 + embedding_delta_metric * 12.0)), 2)
        else:
            affinity_loss = round(rng.uniform(2.1, 3.4), 2)
        mutant_affinity = round(orig_aff + affinity_loss, 2)  # closer to 0 is worse

        resistance_detected = affinity_loss >= 1.5
        delta_recovery = round(mutant_affinity - evolved_affinity, 2)

        esm_both_verified = bool(embedding_delta_metric is not None and wt_req_id and mut_req_id)
        nim_request_id = mut_req_id if esm_both_verified else (dock_req_id or mut_req_id or wt_req_id)
        if esm_both_verified:
            provenance = "LIVE"
            # Affinity kcal/mol delta remains an illustrative heuristic mapping from live ESM-2 distance.
            is_illustrative = True
            label_prefix = "[Live NVIDIA NIM ESM-2 Delta; Illustrative kcal/mol Mapping]"
        elif live_calls > 0:
            provenance = "HYBRID"
            is_illustrative = True
            label_prefix = "[Hybrid NIM Telemetry / Heuristic Fallback]"
        else:
            provenance = "SIMULATED"
            is_illustrative = True
            label_prefix = "[Illustrative Rule-Based Heuristic]"

        return ResistanceScan(
            original_lead_id=lead.id,
            original_affinity=orig_aff,
            hotspot_residues=hotspots,
            mutation_simulated=mutation_label,
            mutant_affinity=mutant_affinity,
            resistance_detected=resistance_detected,
            evolved_lead_id=evolved_lead_id,
            evolved_lead_smiles=evolved_smiles,
            evolved_affinity=evolved_affinity,
            delta_recovery=delta_recovery,
            nim_calls_made=live_calls,
            structural_mechanism=f"{label_prefix} {mechanism} {bioisostere_note}{redock_note}",
            provenance=provenance,
            embedding_delta_metric=embedding_delta_metric,
            embedding_l2_delta=embedding_l2_delta,
            nim_request_id=nim_request_id,
            scoring_method=scoring_method,
            is_illustrative=is_illustrative,
        )

    def _evolve_escape_candidate(
        self,
        lead: MoleculeCandidate,
        target: TargetProfile,
        catalog_entry: dict[str, Any] | None,
        orig_aff: float,
        rng: random.Random | None = None,
    ) -> tuple[str, float]:
        """
        Generates a deterministic evolved escape scaffold when live MolMIM steering is absent.
        """
        generator = rng or random.Random(self.seed)
        recovery_bonus = round(generator.uniform(0.5, 1.2), 2)
        evolved_affinity = round(orig_aff - recovery_bonus, 2)

        # Generate a valid, single-entity RDKit evolved chemical structure
        parent_smiles = lead.smiles
        try:
            mol = Chem.MolFromSmiles(parent_smiles)
            if mol:
                # Covalently modify scaffold with bioisosteric anchor (avoiding disconnected '.' fragments)
                if "Cl" in parent_smiles:
                    evolved_smiles = parent_smiles.replace("Cl", "C(F)(F)F", 1)
                elif "c1ccccc1" in parent_smiles:
                    evolved_smiles = parent_smiles.replace("c1ccccc1", "c1ccc(C(F)(F)F)cc1", 1)
                elif "F" in parent_smiles:
                    evolved_smiles = parent_smiles.replace("F", "OC(F)(F)F", 1)
                else:
                    evolved_smiles = parent_smiles + "C(F)(F)F"

                test_mol = Chem.MolFromSmiles(evolved_smiles)
                if not test_mol or "." in evolved_smiles:
                    evolved_smiles = parent_smiles
            else:
                evolved_smiles = parent_smiles
        except Exception as e:
            logger.debug(f"Counter-design generation fallback: {e}")
            evolved_smiles = parent_smiles

        if evolved_smiles == parent_smiles:
            return evolved_smiles, round(orig_aff, 2)
        return evolved_smiles, evolved_affinity
