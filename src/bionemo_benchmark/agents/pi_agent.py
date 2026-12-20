"""
Agentic BioNeMo - Agent 5: Principal Investigator (PI) Agent
Performs multi-objective Pareto optimization, reviews chemical leads,
steers iterative refinement, and authors the Candidate Selection Dossier.
"""

import logging
import time

from bionemo_benchmark.core.models import (
    AgentMessage,
    DossierReport,
    MoleculeCandidate,
    TargetProfile,
)

logger = logging.getLogger("PIAgent")


class PrincipalInvestigatorAgent:
    def __init__(self, name: str = "PrincipalInvestigator"):
        self.name = name

    def evaluate_and_rank_leads(
        self,
        candidates: list[MoleculeCandidate],
        target: TargetProfile,
        max_leads: int = 5,
    ) -> tuple[list[MoleculeCandidate], AgentMessage]:
        """
        Calculates the non-dominated Pareto frontier across:
        1. Binding affinity (min ΔG, kcal/mol)
        2. Drug-likeness (max QED)
        3. Synthetic accessibility (min SAScore)
        """
        docked = [c for c in candidates if c.binding_affinity < 0 or c.poses]
        if not docked:
            return [], AgentMessage(
                agent_name=self.name,
                role="Principal Investigator",
                action="PARETO_EVALUATION",
                thought="No docked candidates available.",
                output_summary="Zero valid docked candidates.",
                status="FAILED",
            )

        def _aff_score(cand: MoleculeCandidate) -> float:
            # Lower is better when binding_affinity < 0; fall back to -diffdock_confidence
            if cand.binding_affinity < 0:
                return cand.binding_affinity
            return -cand.diffdock_confidence

        # Multi-objective Pareto dominance calculation
        for i, c1 in enumerate(docked):
            c1.is_pareto_optimal = True
            for j, c2 in enumerate(docked):
                if i == j:
                    continue
                # c2 dominates c1 if it is at least as good in all and strictly better in at least one
                better_or_equal_affinity = _aff_score(c2) <= _aff_score(c1)
                better_or_equal_qed = c2.qed >= c1.qed
                better_or_equal_sa = c2.sascore <= c1.sascore

                strictly_better = (
                    _aff_score(c2) < _aff_score(c1)
                    or c2.qed > c1.qed
                    or c2.sascore < c1.sascore
                )

                if (
                    better_or_equal_affinity
                    and better_or_equal_qed
                    and better_or_equal_sa
                    and strictly_better
                ):
                    c1.is_pareto_optimal = False
                    break

        # Composite multi-attribute score for ranking
        for c in docked:
            aff_term = abs(c.binding_affinity) if c.binding_affinity < 0 else (c.diffdock_confidence * 5.0)
            c.composite_rank_score = (
                (aff_term * 1.5) + (c.qed * 10.0) - (c.sascore * 0.5)
            )

        ranked = sorted(docked, key=lambda c: c.composite_rank_score, reverse=True)
        top_leads = ranked[:max_leads]

        pareto_count = sum(1 for c in docked if c.is_pareto_optimal)
        top_lead = top_leads[0] if top_leads else None

        thought_text = (
            f"Conducted multi-objective Pareto frontier arbitration across {len(docked)} docked leads. "
            f"Identified {pareto_count} strictly non-dominated leads on the efficiency frontier. "
            f"Top candidate selected: {top_lead.id if top_lead else 'None'} "
            f"(ΔG = {top_lead.binding_affinity:.2f} kcal/mol, QED = {top_lead.qed:.3f}, SAScore = {top_lead.sascore:.2f})."
        )

        message = AgentMessage(
            agent_name=self.name,
            role="Principal Investigator",
            action="PARETO_ARBITRATION_AND_SELECTION",
            thought=thought_text,
            output_summary=f"Selected top {len(top_leads)} clinical development leads for {target.name}.",
            status="SUCCESS",
        )
        return top_leads, message

    def generate_dossier(
        self,
        target: TargetProfile,
        all_candidates: list[MoleculeCandidate],
        top_leads: list[MoleculeCandidate],
        audit_log: list[AgentMessage],
    ) -> DossierReport:
        """Authors comprehensive Markdown & JSON Candidate Selection Dossier."""
        timestamp_str = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
        screened_count = len(all_candidates)
        passed_admet = sum(1 for c in all_candidates if c.admet_verdict == "PASS")
        docked_count = sum(1 for c in all_candidates if c.binding_affinity < 0 or c.poses)
        pareto_count = sum(1 for c in all_candidates if c.is_pareto_optimal)

        best = top_leads[0] if top_leads else None
        if best:
            violated_reasons: list[str] = []
            if best.mw > 500:
                violated_reasons.append(f"MW={best.mw:.1f} > 500 Da")
            if best.logp > 5:
                violated_reasons.append(f"LogP={best.logp:.2f} > 5.0")
            if best.hbd > 5:
                violated_reasons.append(f"HBD={best.hbd} > 5")
            if best.hba > 10:
                violated_reasons.append(f"HBA={best.hba} > 10")
            lip_compliance_str = (
                "Complies with Lipinski Rule of 5"
                if not violated_reasons
                else f"Sub-optimal ({len(violated_reasons)} Lipinski violation{'s' if len(violated_reasons) > 1 else ''}: {', '.join(violated_reasons)})"
            )
            if best.binding_affinity < 0:
                affinity_note = " (Screening hit; optimization recommended)" if best.binding_affinity > -7.0 else " (Potent lead)"
            else:
                affinity_note = f" (DiffDock confidence: {best.diffdock_confidence:.3f}; kcal/mol N/A)"
        else:
            lip_compliance_str = "N/A"
            affinity_note = ""

        total_pains = sum(len(c.pains_alerts) for c in top_leads)
        leads_with_pains = sum(1 for c in top_leads if c.pains_alerts)
        upper_target = f"{target.name} {target.gene}".upper()
        if "KRAS" in upper_target:
            cellular_assay = "SOS1-catalyzed nucleotide exchange (BODIPY-GDP / HTRF) and cellular pERK inhibition assay in mutant KRAS cell line."
        elif "MPRO" in upper_target or "SARS" in upper_target:
            cellular_assay = "FRET peptide cleavage enzymatic IC50 assay and cellular antiviral CPE/replicon assay."
        elif any(k in upper_target for k in ("EGFR", "BRAF", "HER2", "ERBB2", "ABL")):
            cellular_assay = "NanoBRET cellular kinase target engagement and phospho-substrate inhibition assay in mutant cell line."
        else:
            cellular_assay = "Cellular target engagement (CETSA / HiBiT) and downstream pathway pharmacodynamic assay."

        summary_md = f"""# Drug Candidate Selection Dossier: {target.name}
**Target:** {target.name} ({target.gene}) | **UniProt:** {target.uniprot_id} | **PDB:** {target.pdb_id}  
**Date of Selection:** {timestamp_str}  
**Generated by:** BioNeMo NIM Autonomous Discovery Benchmark Suite  

> [!NOTE]
> **Illustrative In Silico Screening Output (Not For Clinical Use):** This dossier summarizes computational screening hypotheses generated by a sequential rule-based pipeline (and heuristic/RDKit fallbacks where live NIMs are inactive). 
> All predicted affinities and ADMET classifications require independent wet-lab biophysical confirmation (SPR/MST) and GLP toxicology profiling.

---

## 1. Executive Summary & Clinical Rationale
Targeting **{target.name}** represents an active therapeutic avenue in translational discovery. 
{target.description}

Using a sequential multi-agent computational workflow (RDKit cheminformatics, ADMET filtering, and docking/conformer scoring), we screened {screened_count} derivatives seeded from **{target.reference_ligand_name}**.

### Key Discovery Highlights:
- **Nominated Lead:** `{best.id if best else "N/A"}`
- **Predicted Binding Free Energy (\\Delta G):** **{best.binding_affinity if best else 0.0:.2f} kcal/mol**{affinity_note}
- **Drug-likeness (QED):** **{best.qed if best else 0.0:.3f}** ({lip_compliance_str})
- **Synthetic Accessibility Score:** **{best.sascore if best else 0.0:.2f} / 10**
- **Target Pocket Residue Contacts:** {", ".join(best.contact_residues if best else [])}

---

## 2. Top Lead Candidates Ranked by Multi-Objective Pareto Frontier

| Lead ID | SMILES | $\\Delta G$ (kcal/mol) | QED | MW (g/mol) | LogP | SAScore | Pareto? | ADMET Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
"""
        for lead in top_leads:
            pareto_badge = "★ YES" if lead.is_pareto_optimal else "No"
            summary_md += f"| **{lead.id}** | `{lead.smiles[:28]}...` | **{lead.binding_affinity:.2f}** | {lead.qed:.3f} | {lead.mw:.1f} | {lead.logp:.2f} | {lead.sascore:.2f} | {pareto_badge} | `{lead.admet_verdict}` |\n"

        summary_md += f"""
---

## 3. ADMET & Liability Assessment
- **Blood-Brain Barrier (BBB) Permeability:** {sum(1 for c in top_leads if c.bbb_permeable)} of top {len(top_leads)} leads meet CNS permeability heuristics.
- **Cardiotoxicity (hERG Alert):** {sum(1 for c in top_leads if c.herg_liability)} flagged liabilities.
- **PAINS Motifs:** {total_pains} reactive/assay-interfering alert(s) across {leads_with_pains} of {len(top_leads)} final leads.

---

## 4. Recommended Experimental Next Steps (In Vitro & In Vivo)
1. **Chemical Synthesis**: Solubilization and solution/solid-phase synthesis targeting the core scaffold of `{best.id if best else "top lead"}`.
2. **Biophysical Validation**: Surface Plasmon Resonance (SPR) and Microscale Thermophoresis (MST) to determine $K_D$ dissociation constant against recombinant {target.name}.
3. **Cellular Target Engagement**: {cellular_assay}

---

## 🧬 Pipeline Architecture & Acknowledgements
- **Architected and Engineered by**: [Jorwalzzz](https://github.com/Jorwalzzz)
- **Generative Molecular Modeling & Docking**: Accelerated via NVIDIA BioNeMo™ & NIM™ microservices (MolMIM, DiffDock, ESM-2).
- **Cheminformatics & Structural Foundations**: Powered by RDKit, RCSB Protein Data Bank, and 3Dmol.js.
"""
        return DossierReport(
            target=target,
            top_leads=top_leads,
            screened_count=screened_count,
            passed_admet_count=passed_admet,
            docked_count=docked_count,
            pareto_leads_count=pareto_count,
            executive_summary=summary_md,
            agent_audit_log=audit_log,
            timestamp=timestamp_str,
        )
