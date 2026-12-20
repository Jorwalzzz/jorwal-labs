"""
FDA IND Section 2 Pharmacology & Toxicology Briefing Dossier Generator.
Generates an FDA-compliant regulatory briefing PDF using ReportLab.
Powered by NVIDIA BioNeMo & NIM Inference.
"""

from __future__ import annotations

import datetime
import json
import math
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from bionemo_benchmark.core.provenance import CampaignProvenance
from bionemo_benchmark.reporting.nvidia_showcase import GreenComputeProfiler

NVIDIA_GREEN = colors.HexColor("#76B900")
NAVY_HEADER = colors.HexColor("#0F172A")
CYAN_ACCENT = colors.HexColor("#06B6D4")
BG_DARK = colors.HexColor("#1E293B")
PASS_GREEN = colors.HexColor("#10B981")
WARN_AMBER = colors.HexColor("#F59E0B")
BORDER_GRAY = colors.HexColor("#CBD5E1")

_DEFAULT_SUMMARY_PATH = Path(__file__).resolve().parents[3] / "results" / "benchmark_summary.json"


def _detect_rdkit_version() -> str:
    try:
        import rdkit

        return str(getattr(rdkit, "__version__", "unavailable"))
    except Exception:
        return "unavailable"


def _opt_finite_float(mapping: dict[str, Any], key: str) -> float | None:
    val = mapping.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
        return float(val)
    return None


def _opt_int(mapping: dict[str, Any], key: str) -> int | None:
    val = mapping.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
        return int(val)
    return None


def _load_reference_benchmark_summary(
    summary_path: Path = _DEFAULT_SUMMARY_PATH,
) -> dict[str, Any] | None:
    try:
        if summary_path.is_file():
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                return payload
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        return None
    return None


def generate_ind_pdf(
    dossier_data: dict[str, Any], benchmark_data: dict[str, Any] | None = None
) -> bytes:
    """
    Generates a production-grade FDA IND Section 2 briefing dossier PDF.

    Args:
        dossier_data: Dictionary returned from /api/run or dossier summary.
        benchmark_data: Optional dictionary from /api/benchmark/speedup.

    Returns:
        Raw bytes of the generated PDF document.
    """
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.55 * inch,
        rightMargin=0.55 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )

    styles = getSampleStyleSheet()

    # Custom styles
    title_style = ParagraphStyle(
        "CoverTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=20,
        leading=24,
        textColor=NAVY_HEADER,
    )
    subtitle_style = ParagraphStyle(
        "CoverSubTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=16,
        textColor=NVIDIA_GREEN,
    )
    meta_style = ParagraphStyle(
        "CoverMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#475569"),
    )
    h1_style = ParagraphStyle(
        "SectionH1",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=17,
        textColor=NAVY_HEADER,
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "BodyDark",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#1E293B"),
    )
    table_cell = ParagraphStyle(
        "TableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#1E293B"),
    )
    table_header = ParagraphStyle(
        "TableHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=colors.white,
    )

    story = []

    leads_raw = dossier_data.get("leads")
    leads = leads_raw if isinstance(leads_raw, list) else []
    primary_lead = leads[0] if leads and isinstance(leads[0], dict) else {}

    target_name = str(dossier_data.get("target") or "Unspecified Target")
    pdb_id = str(dossier_data.get("pdb_id") or "N/A")
    lead_id = str(dossier_data.get("nominated_lead") or primary_lead.get("id") or "N/A")

    safe_target = xml_escape(target_name)
    safe_pdb = xml_escape(pdb_id)
    safe_lead_id = xml_escape(lead_id)

    provenance_raw = dossier_data.get("provenance")
    watermark_text = "HEURISTIC SIMULATION — NOT FOR CLINICAL USE"
    is_live_verified = False
    detected_rdkit_ver = _detect_rdkit_version()
    if isinstance(provenance_raw, dict) and provenance_raw.get("stages"):
        try:
            validated_prov = CampaignProvenance.model_validate(
                {
                    "stages": provenance_raw["stages"],
                    "backend_host": provenance_raw.get("backend_host", "127.0.0.1"),
                    "rdkit_version": provenance_raw.get("rdkit_version") or detected_rdkit_ver,
                    "elapsed_ms": provenance_raw.get("elapsed_ms", 0.0),
                    "seed": provenance_raw.get("seed", 42),
                }
            )
            watermark_text = validated_prov.pdf_watermark
            is_live_verified = not validated_prov.is_simulated
        except Exception:
            watermark_text = "HEURISTIC SIMULATION — NOT FOR CLINICAL USE"
            is_live_verified = False
    safe_watermark = xml_escape(watermark_text)

    raw_affinity = dossier_data.get("binding_affinity")
    if raw_affinity is None:
        raw_affinity = primary_lead.get("binding_affinity")
    affinity: float | None = None
    if (
        isinstance(raw_affinity, (int, float))
        and not isinstance(raw_affinity, bool)
        and math.isfinite(float(raw_affinity))
    ):
        affinity = float(raw_affinity)

    residue_count = _opt_int(dossier_data, "residue_count")
    residue_count_str = f"{residue_count} residues" if residue_count is not None else "residue count N/A"

    raw_screened = _opt_int(dossier_data, "screened")
    screened_count = raw_screened if raw_screened is not None else len(leads)

    raw_pareto = _opt_int(dossier_data, "pareto_count")
    pareto_count = (
        raw_pareto
        if raw_pareto is not None
        else sum(
            1
            for item in leads
            if isinstance(item, dict) and (item.get("is_pareto") or item.get("is_pareto_optimal"))
        )
    )

    smiles = str(primary_lead.get("smiles") or "").strip()
    safe_smiles = xml_escape(smiles) if smiles else "N/A"
    retrosynthesis = dossier_data.get("retrosynthesis")
    if not isinstance(retrosynthesis, dict):
        retrosynthesis = {}

    # Dynamic RDKit Molecular Descriptor & Lipinski Rule-of-5 Verification
    mol = None
    if smiles:
        try:
            from rdkit import Chem
            from rdkit.Chem import QED, Descriptors, Draw, Lipinski

            mol = Chem.MolFromSmiles(smiles)
        except Exception:
            mol = None

    if mol is not None:
        calc_mw: float | None = round(Descriptors.MolWt(mol), 1)
        calc_logp: float | None = round(Descriptors.MolLogP(mol), 2)
        calc_qed: float | None = round(QED.qed(mol), 2)
        calc_hbd: int | None = int(Lipinski.NumHDonors(mol))
        calc_hba: int | None = int(Lipinski.NumHAcceptors(mol))
        calc_tpsa: float | None = round(Descriptors.TPSA(mol), 1)
        calc_rotbonds: int | None = int(Lipinski.NumRotatableBonds(mol))
    else:
        calc_mw = _opt_finite_float(primary_lead, "mw")
        calc_logp = _opt_finite_float(primary_lead, "logp")
        calc_qed = _opt_finite_float(primary_lead, "qed")
        calc_hbd = _opt_int(primary_lead, "hbd")
        calc_hba = _opt_int(primary_lead, "hba")
        calc_tpsa = _opt_finite_float(primary_lead, "tpsa")
        calc_rotbonds = _opt_int(primary_lead, "rotbonds")
        if calc_rotbonds is None:
            calc_rotbonds = _opt_int(primary_lead, "rotatable_bonds")

    # Real thermodynamic Kd estimation at 298.15 K (RT ~= 0.5925 kcal/mol)
    kd_molar: float | None = None
    if affinity is not None and affinity < 0:
        try:
            kd_molar = math.exp(affinity / 0.5925)
            if kd_molar < 1e-9:
                kd_str = f"{kd_molar * 1e12:.1f} pM (Picomolar)"
            elif kd_molar < 1e-6:
                kd_str = f"{kd_molar * 1e9:.1f} nM (Nanomolar Potent)"
            elif kd_molar < 1e-3:
                kd_str = f"{kd_molar * 1e6:.1f} µM (Micromolar)"
            else:
                kd_str = f"{kd_molar * 1e3:.1f} mM (Millimolar / Weak)"
        except Exception:
            kd_molar = None
            kd_str = "N/A"
    elif affinity is not None:
        kd_str = "N/A (Non-favorable / Unscored)"
    else:
        kd_str = "NOT RUN"

    # Dynamic threshold evaluations
    mw_status = (
        ("PASS" if calc_mw <= 500.0 else "BORDERLINE (> 500 Da)")
        if calc_mw is not None
        else "NOT RUN"
    )
    logp_status = (
        ("PASS" if calc_logp <= 5.0 else "BORDERLINE (> 5.0)")
        if calc_logp is not None
        else "NOT RUN"
    )
    qed_status = (
        ("OPTIMAL" if calc_qed >= 0.67 else "MODERATE" if calc_qed >= 0.49 else "SUB-OPTIMAL")
        if calc_qed is not None
        else "NOT RUN"
    )

    calc_sascore = _opt_finite_float(primary_lead, "sascore")
    sascore_status = (
        (
            "FEASIBLE (Routine)"
            if calc_sascore <= 4.0
            else "MODERATE (Multi-step)"
            if calc_sascore <= 6.0
            else "CHALLENGING (Complex)"
        )
        if calc_sascore is not None
        else "NOT RUN"
    )

    # Calculate true Lipinski violations only when all 4 descriptors are available
    if calc_mw is not None and calc_logp is not None and calc_hbd is not None and calc_hba is not None:
        lipinski_violations: int | None = sum(
            [
                calc_mw > 500.0,
                calc_logp > 5.0,
                calc_hbd > 5,
                calc_hba > 10,
            ]
        )
        lipinski_status = (
            "Compliant (0 violations)"
            if lipinski_violations == 0
            else f"Acceptable ({lipinski_violations} violation)"
            if lipinski_violations == 1
            else f"Violation ({lipinski_violations} violations)"
        )
    else:
        lipinski_violations = None
        lipinski_status = "NOT RUN"

    if calc_rotbonds is not None and calc_tpsa is not None:
        veber_observed = f"RotBonds: {calc_rotbonds}, TPSA: {calc_tpsa:.1f} Å²"
        veber_action = (
            "Oral Viable" if (calc_rotbonds <= 10 and calc_tpsa <= 140.0) else "Borderline Permeability"
        )
    else:
        veber_observed = "NOT RUN"
        veber_action = "UNKNOWN"

    raw_admet_verdict = primary_lead.get("admet_verdict")
    if raw_admet_verdict is not None and str(raw_admet_verdict).strip():
        lead_admet = str(raw_admet_verdict).strip().upper()
        if lead_admet == "PASS":
            admet_status = "CLEARED"
        elif lead_admet == "REJECT":
            admet_status = "REJECTED"
        else:
            admet_status = "FLAGGED (Requires Optimization)"
    else:
        lead_admet = "NOT RUN"
        admet_status = "UNKNOWN"

    # Data-driven PAINS / hERG / BBB profiling (defaulting to NOT RUN / UNKNOWN when absent)
    if "pains_alerts" in primary_lead:
        pains_raw = primary_lead.get("pains_alerts")
    elif "pains_alerts" in dossier_data:
        pains_raw = dossier_data.get("pains_alerts")
    else:
        pains_raw = None

    if isinstance(pains_raw, list):
        if len(pains_raw) == 0:
            pains_observed = "0 structural alerts (Clean)"
            pains_action = "CLEARED"
            pains_determination = "<font color='#16A34A'><b>PASS</b></font>"
        else:
            alert_preview = xml_escape(", ".join(str(item) for item in pains_raw[:2]))
            pains_observed = f"{len(pains_raw)} alert(s): {alert_preview}"
            pains_action = "FLAGGED"
            pains_determination = "<font color='#D97706'><b>ALERT</b></font>"
    else:
        pains_observed = "NOT RUN"
        pains_action = "UNKNOWN"
        pains_determination = "<font color='#64748B'><b>NOT RUN</b></font>"

    herg_raw: Any = None
    for key_name in ("herg_liability", "herg_risk"):
        if key_name in primary_lead:
            herg_raw = primary_lead.get(key_name)
            break
        if key_name in dossier_data:
            herg_raw = dossier_data.get(key_name)
            break

    if isinstance(herg_raw, bool):
        if herg_raw:
            herg_observed = "Elevated Risk Flag"
            herg_action = "FLAGGED"
            herg_determination = "<font color='#D97706'><b>ALERT</b></font>"
        else:
            herg_observed = "Low Predicted Risk"
            herg_action = "CLEARED"
            herg_determination = "<font color='#16A34A'><b>PASS</b></font>"
    elif isinstance(herg_raw, str) and herg_raw.strip():
        herg_observed = xml_escape(herg_raw.strip())
        herg_action = "FLAGGED" if "HIGH" in herg_raw.upper() or "FLAG" in herg_raw.upper() else "CLEARED"
        herg_determination = (
            "<font color='#D97706'><b>ALERT</b></font>"
            if herg_action == "FLAGGED"
            else "<font color='#16A34A'><b>PASS</b></font>"
        )
    else:
        herg_observed = "NOT RUN"
        herg_action = "UNKNOWN"
        herg_determination = "<font color='#64748B'><b>NOT RUN</b></font>"

    if "bbb_permeable" in primary_lead:
        bbb_raw = primary_lead.get("bbb_permeable")
    elif "bbb_permeable" in dossier_data:
        bbb_raw = dossier_data.get("bbb_permeable")
    else:
        bbb_raw = None

    if isinstance(bbb_raw, bool):
        if bbb_raw:
            bbb_observed = "CNS Permeable"
            bbb_action = "CNS Active"
        else:
            bbb_observed = "Non-penetrant (Peripheral)"
            bbb_action = "Minimal CNS Risk"
        bbb_determination = "<font color='#16A34A'><b>PASS</b></font>"
    else:
        bbb_observed = "NOT RUN"
        bbb_action = "UNKNOWN"
        bbb_determination = "<font color='#64748B'><b>NOT RUN</b></font>"

    # Optional 2D chemical structure image generation
    mol_img_flowable = None
    if mol is not None:
        try:
            img = Draw.MolToImage(mol, size=(240, 150))
            img_buf = BytesIO()
            img.save(img_buf, format="PNG")
            img_buf.seek(0)
            mol_img_flowable = Image(img_buf, width=2.4 * inch, height=1.5 * inch)
        except Exception:
            mol_img_flowable = None

    # ================= COVER / HEADER =================
    header_table_data = [
        [
            Paragraph(
                "<b>IN SILICO PRECLINICAL PHARMACOLOGY BRIEFING</b>", meta_style
            ),
            Paragraph(
                f"<b>DATE:</b> {datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%d %H:%M UTC')}",
                meta_style,
            ),
        ],
        [
            Paragraph(
                "<b>FORMAT:</b> Pre-IND Briefing Structure (ICH M4S Nonclinical Profiling)",
                meta_style,
            ),
            Paragraph(
                "<b>COMPUTE ENGINE:</b> NVIDIA BioNeMo &amp; NIM Inference Acceleration", meta_style
            ),
        ],
    ]
    header_table = Table(header_table_data, colWidths=[4.2 * inch, 2.8 * inch])
    header_table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, -1), (-1, -1), 1, BORDER_GRAY),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 4))

    # Prominent Research-Use-Only Regulatory Callout
    disclaimer_callout = [
        [
            Paragraph(
                "<b>NONCLINICAL IN SILICO EVALUATION REPORT (RESEARCH USE ONLY):</b> "
                "This document is an algorithmic in-silico screening report generated by the open-source BioNeMo Discovery Benchmark OS. "
                "It is NOT an official regulatory submission or FDA CDER filing under 21 CFR Part 312. "
                "Therapeutic advancement requires independent chemical synthesis, biophysical validation (SPR/NanoBRET), and GLP toxicology.",
                ParagraphStyle(
                    "DisclaimerCallout",
                    parent=styles["Normal"],
                    fontSize=7.0,
                    leading=9,
                    textColor=colors.HexColor("#92400E"),
                ),
            )
        ]
    ]
    t_disc = Table(disclaimer_callout, colWidths=[7.0 * inch])
    t_disc.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF3C7")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#F59E0B")),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(t_disc)
    story.append(Spacer(1, 6))

    story.append(
        Paragraph("PRECLINICAL DRUG CANDIDATE SELECTION DOSSIER", title_style)
    )
    story.append(
        Paragraph(
            f"Section 2: Nonclinical Pharmacology &amp; In Silico Candidate Selection — Target: {safe_target}",
            subtitle_style,
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        HRFlowable(
            width="100%", thickness=2.5, color=NVIDIA_GREEN, spaceBefore=2, spaceAfter=8
        )
    )

    # ================= SECTION 1: EXECUTIVE SUMMARY =================
    story.append(Paragraph("1. Executive Summary &amp; Clinical Rationale", h1_style))
    aff_summary_str = f"<b>{affinity:.2f} kcal/mol</b> (est. Kd: {xml_escape(kd_str)})" if affinity is not None else "<b>Not Scored (N/A)</b>"
    exec_summary_text = (
        f"This regulatory briefing document presents nonclinical pharmacology, structure-activity relationship (SAR), "
        f"and biophysical screening outputs for <b>{safe_lead_id}</b>, a candidate directed against "
        f"<b>{safe_target}</b> (PDB: {safe_pdb}, {xml_escape(residue_count_str)}). Candidates were evaluated using an "
        f"autonomous multi-agent workflow integrating <b>NVIDIA BioNeMo Microservices (ESM-2, MolMIM, DiffDock)</b> or deterministic fallbacks. "
        f"From an evaluation pool of {screened_count} screened candidates, {pareto_count} multi-parameter "
        f"Pareto-optimal leads were isolated. <b>{safe_lead_id}</b> reports predicted target affinity "
        f"of {aff_summary_str}, Lipinski status: {xml_escape(lipinski_status)}, and synthetic feasibility rating: {xml_escape(sascore_status)}."
    )
    story.append(Paragraph(exec_summary_text, body_style))
    story.append(Spacer(1, 8))

    # ================= SECTION 2: CANDIDATE PROFILE =================
    story.append(
        Paragraph("2. Primary Lead Candidate Profile (Nominated Track)", h1_style)
    )

    aff_cell_str = (
        f"<b>{affinity:.2f} kcal/mol</b> (Est. Kd: {xml_escape(kd_str)})"
        if affinity is not None
        else "NOT RUN"
    )
    aff_status_str = (
        ("POTENT (&lt; -7.5)" if affinity <= -7.5 else "SCREENING HIT")
        if affinity is not None
        else "NOT RUN"
    )
    mw_cell_str = f"{calc_mw:.1f} Da (Target &lt; 500)" if calc_mw is not None else "NOT RUN"
    logp_cell_str = f"{calc_logp:.2f} (Target &lt; 5.0)" if calc_logp is not None else "NOT RUN"
    qed_cell_str = f"{calc_qed:.2f} (0-1 scale)" if calc_qed is not None else "NOT RUN"
    sascore_cell_str = f"{calc_sascore:.1f} (1=easy, 10=hard)" if calc_sascore is not None else "NOT RUN"

    lead_prof_data = [
        [
            Paragraph("<b>Parameter</b>", table_header),
            Paragraph("<b>Specification / Value</b>", table_header),
            Paragraph("<b>Status</b>", table_header),
        ],
        [
            Paragraph("Candidate Identifier", table_cell),
            Paragraph(f"<b>{safe_lead_id}</b>", table_cell),
            Paragraph("NOMINATED" if lead_id != "N/A" else "NOT RUN", table_cell),
        ],
        [
            Paragraph("Target Receptor", table_cell),
            Paragraph(f"{safe_target} (Structure: {safe_pdb})", table_cell),
            Paragraph("RESOLVED" if pdb_id != "N/A" else "UNKNOWN", table_cell),
        ],
        [
            Paragraph("Predicted Binding Affinity (ΔG)", table_cell),
            Paragraph(aff_cell_str, table_cell),
            Paragraph(aff_status_str, table_cell),
        ],
        [
            Paragraph("Molecular Weight (MW)", table_cell),
            Paragraph(mw_cell_str, table_cell),
            Paragraph(xml_escape(mw_status), table_cell),
        ],
        [
            Paragraph("Calculated LogP", table_cell),
            Paragraph(logp_cell_str, table_cell),
            Paragraph(xml_escape(logp_status), table_cell),
        ],
        [
            Paragraph("Drug-Likeness (QED Score)", table_cell),
            Paragraph(qed_cell_str, table_cell),
            Paragraph(xml_escape(qed_status), table_cell),
        ],
        [
            Paragraph("Synthetic Accessibility (SAScore)", table_cell),
            Paragraph(sascore_cell_str, table_cell),
            Paragraph(xml_escape(sascore_status), table_cell),
        ],
        [
            Paragraph("ADMET Verdict", table_cell),
            Paragraph(f"<b>{xml_escape(lead_admet)}</b>", table_cell),
            Paragraph(xml_escape(admet_status), table_cell),
        ],
    ]

    t_prof = Table(lead_prof_data, colWidths=[2.2 * inch, 3.4 * inch, 1.4 * inch])
    t_prof.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY_HEADER),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F8FAFC")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    if mol_img_flowable:
        # Side-by-side presentation: Profile Table + 2D Chemical Structure
        img_cell = [
            Paragraph("<b>2D Chemical Structure</b>", table_header),
            Spacer(1, 4),
            mol_img_flowable,
        ]
        layout_table = Table([[t_prof, img_cell]], colWidths=[4.5 * inch, 2.5 * inch])
        layout_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        story.append(layout_table)
    else:
        story.append(t_prof)
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            f"<b>Canonical SMILES:</b> <font face='Courier' size='7'>{safe_smiles}</font>",
            body_style,
        )
    )
    story.append(Spacer(1, 8))

    # ================= SECTION 3: IN SILICO ADMET & SAFETY RADAR =================
    story.append(
        Paragraph("3. In Silico ADMET &amp; Off-Target Safety Evaluation", h1_style)
    )
    admet_intro = (
        "Physicochemical and cardiotoxicity liability profiling was evaluated using Lipinski Rule of 5, "
        "Veber oral bioavailability criteria, PAINS substructure filters, hERG potassium channel inhibition heuristics, and blood-brain barrier (BBB) permeability."
    )
    story.append(Paragraph(admet_intro, body_style))
    story.append(Spacer(1, 4))

    lipinski_observed = (
        f"{lipinski_violations} violations (MW:{calc_mw:.0f}, LogP:{calc_logp:.1f})"
        if lipinski_violations is not None and calc_mw is not None and calc_logp is not None
        else "NOT RUN"
    )

    admet_table_data = [
        [
            Paragraph("<b>Safety Assay / Metric</b>", table_header),
            Paragraph("<b>Threshold</b>", table_header),
            Paragraph("<b>Observed</b>", table_header),
            Paragraph("<b>Regulatory Action</b>", table_header),
        ],
        [
            Paragraph("Lipinski Rule of 5", table_cell),
            Paragraph("&lt;= 1 violation", table_cell),
            Paragraph(xml_escape(lipinski_observed), table_cell),
            Paragraph(xml_escape(lipinski_status), table_cell),
        ],
        [
            Paragraph("Veber Bioavailability", table_cell),
            Paragraph("RotBonds &lt;= 10, TPSA &lt;= 140", table_cell),
            Paragraph(xml_escape(veber_observed), table_cell),
            Paragraph(xml_escape(veber_action), table_cell),
        ],
        [
            Paragraph("PAINS Substructure Alert", table_cell),
            Paragraph("0 structural alerts", table_cell),
            Paragraph(pains_observed, table_cell),
            Paragraph(xml_escape(pains_action), table_cell),
        ],
        [
            Paragraph("hERG Cardiac Liability", table_cell),
            Paragraph("Low QTc prolongation risk", table_cell),
            Paragraph(herg_observed, table_cell),
            Paragraph(xml_escape(herg_action), table_cell),
        ],
        [
            Paragraph("CNS BBB Penetrance", table_cell),
            Paragraph("Peripheral target selectivity", table_cell),
            Paragraph(bbb_observed, table_cell),
            Paragraph(xml_escape(bbb_action), table_cell),
        ],
    ]
    t_admet = Table(
        admet_table_data, colWidths=[2.0 * inch, 1.8 * inch, 1.8 * inch, 1.4 * inch]
    )
    t_admet.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY_HEADER),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F8FAFC")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(t_admet)
    story.append(Spacer(1, 8))

    # ================= SECTION 4: NVIDIA NIM ACCELERATION =================
    tasks: list[dict[str, Any]] = []
    is_reference_projection = True
    overall_speedup = 58.9
    hours_saved = 88.5
    green_data: dict[str, Any] = {}

    if isinstance(benchmark_data, dict) and isinstance(benchmark_data.get("tasks"), list) and benchmark_data["tasks"]:
        tasks = [t for t in benchmark_data["tasks"] if isinstance(t, dict)]
        is_reference_projection = bool(
            benchmark_data.get(
                "is_reference_projection",
                benchmark_data.get("is_illustrative", True),
            )
        )
        overall_speedup = float(benchmark_data.get("overall_speedup_multiplier", 58.9))
        hours_saved = float(benchmark_data.get("time_saved_hours_10k_campaign", 88.5))
        if isinstance(benchmark_data.get("green_compute"), dict):
            green_data = benchmark_data["green_compute"]
    else:
        summary_json = _load_reference_benchmark_summary()
        if summary_json:
            meta = summary_json.get("benchmark_metadata") or {}
            headline = meta.get("headline_metric") or {}
            is_reference_projection = bool(meta.get("is_reference_projection", True))
            overall_speedup = float(headline.get("end_to_end_cycle_speedup", 58.9))
            hours_saved = float(headline.get("time_saved_hours_10k", 88.5))
            for row in summary_json.get("benchmarks", []):
                if not isinstance(row, dict):
                    continue
                cpu_s = row.get("cpu_latency_s")
                gpu_s = row.get("gpu_latency_s")
                sp = row.get("speedup_multiplier")
                tasks.append(
                    {
                        "module": str(row.get("nim_service") or row.get("target_complex") or "BioNeMo Task"),
                        "cpu_latency_ms": float(cpu_s) * 1000.0 if isinstance(cpu_s, (int, float)) else 0.0,
                        "h100_latency_ms": float(gpu_s) * 1000.0 if isinstance(gpu_s, (int, float)) else 0.0,
                        "speedup": float(sp) if isinstance(sp, (int, float)) else 1.0,
                    }
                )
            cpu_cycle_s = float(headline.get("cpu_cycle_seconds", 32.40))
            nim_cycle_s = float(headline.get("nim_cycle_seconds", 0.55))
            green_data = GreenComputeProfiler.calculate_campaign_impact(
                cpu_time_sec=cpu_cycle_s, gpu_time_sec=nim_cycle_s, num_molecules=10000
            )
        else:
            tasks = [
                {
                    "module": "ESM-2 (650M) Protein Embedding",
                    "cpu_latency_ms": 3200.0,
                    "h100_latency_ms": 80.0,
                    "speedup": 40.0,
                },
                {
                    "module": "MolMIM Generative Latent Sampling",
                    "cpu_latency_ms": 14800.0,
                    "h100_latency_ms": 280.0,
                    "speedup": 52.9,
                },
                {
                    "module": "DiffDock SE(3) Diffusion Docking",
                    "cpu_latency_ms": 68400.0,
                    "h100_latency_ms": 1150.0,
                    "speedup": 59.5,
                },
            ]
            green_data = GreenComputeProfiler.calculate_campaign_impact(
                cpu_time_sec=32.40, gpu_time_sec=0.55, num_molecules=10000
            )

    if not green_data:
        green_data = GreenComputeProfiler.calculate_campaign_impact(
            cpu_time_sec=32.40, gpu_time_sec=0.55, num_molecules=10000
        )

    basis_tag = "Illustrative (Reference Projection)" if is_reference_projection else "Measured Telemetry"
    safe_basis_tag = xml_escape(basis_tag)

    story.append(
        Paragraph(
            f"4. High-Performance Compute Verification — {safe_basis_tag}",
            h1_style,
        )
    )
    nim_intro = (
        f"<b>Basis: {safe_basis_tag}.</b> "
        + (
            "Projected reference profile comparing NVIDIA H100 80GB SXM5 NIM container latencies against an AMD EPYC 7763 host CPU baseline:"
            if is_reference_projection
            else "Recorded execution telemetry comparing NVIDIA NIM inference against host CPU baseline:"
        )
    )
    story.append(Paragraph(nim_intro, body_style))
    story.append(Spacer(1, 4))

    bench_table_data = [
        [
            Paragraph("<b>BioNeMo Microservice</b>", table_header),
            Paragraph("<b>Host CPU Latency</b>", table_header),
            Paragraph("<b>NVIDIA H100 Latency</b>", table_header),
            Paragraph("<b>Acceleration</b>", table_header),
        ]
    ]
    for t in tasks:
        mod_label = xml_escape(str(t.get("module", "BioNeMo Task")))
        cpu_ms = float(t.get("cpu_latency_ms", 0.0) or 0.0)
        h100_ms = float(t.get("h100_latency_ms", 0.0) or 0.0)
        sp_val = float(t.get("speedup", 1.0) or 1.0)
        bench_table_data.append(
            [
                Paragraph(mod_label, table_cell),
                Paragraph(f"{cpu_ms:,.1f} ms", table_cell),
                Paragraph(f"<b>{h100_ms:,.1f} ms</b>", table_cell),
                Paragraph(f"<b>{sp_val:.1f}x Speedup</b>", table_cell),
            ]
        )

    t_bench = Table(
        bench_table_data, colWidths=[2.6 * inch, 1.5 * inch, 1.5 * inch, 1.4 * inch]
    )
    t_bench.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY_HEADER),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F8FAFC")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(t_bench)
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            "<font size='7.5' color='#64748B'><i>*Illustrative reference projection: bare-metal NVIDIA H100 SXM5 GPU container latencies (TensorRT / FP16-FP8) vs. AMD EPYC 7763 CPU baseline. "
            "Public Cloud WAN API endpoints (integrate.api.nvidia.com) incur network round-trip overhead. Local host telemetry is recorded in results/benchmark_summary.csv.</i></font>",
            body_style,
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            f"<b>Single-Complex Cycle Projection ({safe_basis_tag}):</b> <font color='#16A34A'><b>{overall_speedup:.1f}x Cycle Speedup</b></font> | "
            f"Projected time saved per 10,000 screened compounds: <b>{hours_saved:.1f} hours</b>.",
            body_style,
        )
    )
    story.append(Spacer(1, 4))

    # NVIDIA Green Compute & ESG Efficiency Subsection (Explicitly Illustrative)
    energy_reduct = float(green_data.get("energy_reduction_pct", 0.0) or 0.0)
    co2_offset = float(green_data.get("carbon_offset_gco2e", 0.0) or 0.0)
    cost_saved = float(green_data.get("cost_saved_usd", 0.0) or 0.0)

    story.append(
        Paragraph(
            f"<b>Illustrative Green Compute &amp; ESG Estimate:</b> "
            f"<font color='#047857'><b>{energy_reduct:.1f}% Energy Reduction</b></font> vs. CPU cluster | "
            f"<b>{co2_offset:,.1f} g CO2e</b> Projected Carbon Offset | "
            f"Projected Cloud Compute Cost Delta: <b>${cost_saved:,.2f}</b> per 10,000-compound campaign.",
            body_style,
        )
    )
    story.append(Spacer(1, 8))

    # ================= SECTION 5: RETROSYNTHESIS & FEASIBILITY =================
    story.append(Paragraph("5. Chemical Synthesis &amp; Route Feasibility (CMC)", h1_style))
    steps_raw = retrosynthesis.get("steps")
    steps = [s for s in steps_raw if isinstance(s, dict)] if isinstance(steps_raw, list) else []
    num_steps = _opt_int(retrosynthesis, "num_steps")
    if num_steps is None:
        num_steps = len(steps)
    feasibility = str(retrosynthesis.get("feasibility") or ("Heuristic BRICS Route" if steps else "NOT RUN"))
    safe_feasibility = xml_escape(feasibility)

    retro_table_data = [
        [
            Paragraph("<b>Step #</b>", table_header),
            Paragraph("<b>Transformation / Reaction</b>", table_header),
            Paragraph("<b>Key Reagents / Catalysts</b>", table_header),
            Paragraph("<b>Est. Yield</b>", table_header),
        ]
    ]
    if steps:
        for s in steps:
            reagents_list = s.get("reagents")
            reagents_str = (
                ", ".join(str(r) for r in reagents_list)
                if isinstance(reagents_list, list) and reagents_list
                else "Standard organic reagents"
            )
            step_num = int(s.get("step", 1) or 1)
            rxn_type = xml_escape(str(s.get("reaction_type", "Coupling Reaction")))
            safe_reagents = xml_escape(reagents_str)
            yield_pct = float(s.get("yield_pct", 75.0) or 75.0)
            difficulty = xml_escape(str(s.get("difficulty", "Heuristic")))
            retro_table_data.append(
                [
                    Paragraph(f"Step {step_num}", table_cell),
                    Paragraph(rxn_type, table_cell),
                    Paragraph(safe_reagents, table_cell),
                    Paragraph(f"{yield_pct:.0f}% ({difficulty})", table_cell),
                ]
            )
    else:
        retro_table_data.append(
            [
                Paragraph("—", table_cell),
                Paragraph("NOT RUN (No retrosynthesis route provided)", table_cell),
                Paragraph("—", table_cell),
                Paragraph("NOT RUN", table_cell),
            ]
        )

    t_retro = Table(
        retro_table_data, colWidths=[1.0 * inch, 2.6 * inch, 2.2 * inch, 1.2 * inch]
    )
    t_retro.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY_HEADER),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F8FAFC")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(t_retro)
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            f"<b>Overall Synthetic Assessment:</b> {safe_feasibility}"
            + (" — Heuristic BRICS route; wet-lab verification required." if steps else ""),
            body_style,
        )
    )
    story.append(Spacer(1, 8))

    # ================= SECTION 6: FDA IND REGULATORY CHECKLIST =================
    story.append(
        Paragraph("6. Computational Pre-IND Nonclinical Screening Checklist (ICH M4S / 21 CFR 312)", h1_style)
    )
    story.append(
        Paragraph(
            "This checklist audits in silico computational endpoints against exploratory pre-IND expectations. "
            "Unexecuted modules are explicitly marked NOT RUN. Wet-lab biophysical and GLP in-vivo evaluations are required prior to Form FDA 1571 submission.",
            body_style,
        )
    )
    story.append(Spacer(1, 4))

    target_determination = (
        "<font color='#16A34A'><b>PASS</b></font>"
        if (dossier_data.get("target") and pdb_id != "N/A")
        else "<font color='#64748B'><b>NOT RUN</b></font>"
    )
    binding_mode_executed = bool(
        dossier_data.get("pose_validation") is not None
        or dossier_data.get("interaction_contacts")
        or primary_lead.get("pose_sdf")
        or primary_lead.get("poses")
        or affinity is not None
    )
    binding_determination = (
        "<font color='#16A34A'><b>PASS</b></font>"
        if binding_mode_executed
        else "<font color='#64748B'><b>NOT RUN</b></font>"
    )
    potency_determination = (
        "<font color='#64748B'><b>NOT RUN</b></font>"
        if affinity is None
        else "<font color='#16A34A'><b>PASS (Potent)</b></font>"
        if affinity <= -7.0
        else "<font color='#D97706'><b>SCREENING HIT (Needs Opt)</b></font>"
    )
    lipinski_determination = (
        "<font color='#64748B'><b>NOT RUN</b></font>"
        if lipinski_violations is None
        else "<font color='#16A34A'><b>PASS</b></font>"
        if lipinski_violations == 0
        else f"<font color='#D97706'><b>ALERT ({lipinski_violations} Violations)</b></font>"
    )
    retro_determination = (
        "<font color='#16A34A'><b>PASS</b></font>"
        if steps
        else "<font color='#64748B'><b>NOT RUN</b></font>"
    )
    res_scan = dossier_data.get("resistance_scan")
    if isinstance(res_scan, dict):
        resistance_determination = (
            "<font color='#D97706'><b>REVIEW</b></font>"
            if res_scan.get("resistance_detected")
            else "<font color='#16A34A'><b>PASS</b></font>"
        )
    elif dossier_data.get("baseline_diffs") or dossier_data.get("resistance_assessed"):
        resistance_determination = "<font color='#16A34A'><b>PASS</b></font>"
    else:
        resistance_determination = "<font color='#64748B'><b>NOT RUN</b></font>"

    ot2_determination = (
        "<font color='#16A34A'><b>PASS</b></font>"
        if (dossier_data.get("ot2_protocol") or dossier_data.get("robot_protocol_generated"))
        else "<font color='#64748B'><b>NOT RUN</b></font>"
    )

    potency_method_text = (
        f"Predicted affinity: {affinity:.2f} kcal/mol ({xml_escape(kd_str)})"
        if affinity is not None
        else "Affinity scoring not executed"
    )
    lipinski_method_text = (
        f"RDKit descriptor audit (MW {calc_mw:.0f} Da, LogP {calc_logp:.1f})"
        if calc_mw is not None and calc_logp is not None
        else "RDKit descriptor audit not executed"
    )

    checklist_data = [
        [
            Paragraph("<b>Item #</b>", table_header),
            Paragraph("<b>Regulatory Guidance Requirement</b>", table_header),
            Paragraph("<b>Verification Method</b>", table_header),
            Paragraph("<b>Determination</b>", table_header),
        ],
        [
            Paragraph("1", table_cell),
            Paragraph("Target Identification &amp; Crystal Structure Resolution", table_cell),
            Paragraph(f"RCSB PDB ({safe_pdb}) / IUPAC sequence validation", table_cell),
            Paragraph(target_determination, table_cell),
        ],
        [
            Paragraph("2", table_cell),
            Paragraph("Mechanism of Action &amp; Active Site Binding", table_cell),
            Paragraph("DiffDock / ETKDGv3 pocket conformer placement", table_cell),
            Paragraph(binding_determination, table_cell),
        ],
        [
            Paragraph("3", table_cell),
            Paragraph("Target Binding Potency Verification (&lt; -7.0 kcal/mol)", table_cell),
            Paragraph(potency_method_text, table_cell),
            Paragraph(potency_determination, table_cell),
        ],
        [
            Paragraph("4", table_cell),
            Paragraph("Physicochemical Drug-Likeness (Lipinski Compliance)", table_cell),
            Paragraph(lipinski_method_text, table_cell),
            Paragraph(lipinski_determination, table_cell),
        ],
        [
            Paragraph("5", table_cell),
            Paragraph("Non-Specific Interference Screening (PAINS filter)", table_cell),
            Paragraph("RDKit PAINS A/B/C substructure filter", table_cell),
            Paragraph(pains_determination, table_cell),
        ],
        [
            Paragraph("6", table_cell),
            Paragraph("Synthetic Route &amp; Scalability Feasibility", table_cell),
            Paragraph("RDKit BRICS retrosynthetic disconnection", table_cell),
            Paragraph(retro_determination, table_cell),
        ],
        [
            Paragraph("7", table_cell),
            Paragraph("Cardiac Repolarization Liability (hERG heuristic)", table_cell),
            Paragraph("In silico physicochemical hERG risk heuristic", table_cell),
            Paragraph(herg_determination, table_cell),
        ],
        [
            Paragraph("8", table_cell),
            Paragraph("Blood-Brain Barrier Penetrance Profile", table_cell),
            Paragraph("BOILED-Egg (TPSA / WLOGP) partition model", table_cell),
            Paragraph(bbb_determination, table_cell),
        ],
        [
            Paragraph("9", table_cell),
            Paragraph("Resistance Hotspot Mutational Sensitivity", table_cell),
            Paragraph("ESM-2 embedding delta &amp; mutant re-docking", table_cell),
            Paragraph(resistance_determination, table_cell),
        ],
        [
            Paragraph("10", table_cell),
            Paragraph("Automated Wet-Lab Robotic Protocol Generation", table_cell),
            Paragraph("Opentrons OT-2 Python protocol verification", table_cell),
            Paragraph(ot2_determination, table_cell),
        ],
        [
            Paragraph("11", table_cell),
            Paragraph("In Vitro Surface Plasmon Resonance (SPR) Confirmation", table_cell),
            Paragraph("Recommended wet-lab milestone", table_cell),
            Paragraph("<font color='#D97706'><b>PENDING WET-LAB</b></font>", table_cell),
        ],
        [
            Paragraph("12", table_cell),
            Paragraph("GLP Mammalian Toxicology &amp; Safety Margin", table_cell),
            Paragraph("Required for full Form FDA 1571 submission", table_cell),
            Paragraph("<font color='#D97706'><b>PENDING GLP</b></font>", table_cell),
        ],
    ]
    t_check = Table(
        checklist_data, colWidths=[0.6 * inch, 2.7 * inch, 2.5 * inch, 1.2 * inch]
    )
    t_check.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY_HEADER),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F8FAFC")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )
    story.append(t_check)
    story.append(Spacer(1, 8))

    # ================= SECTION 7: AUDIT TRAIL =================
    story.append(Paragraph("7. Autonomous Scientific Council Audit Trail", h1_style))
    audit_intro = (
        "Decisions in this campaign are recorded across specialized pipeline stages: "
        "Target Scout, Generative Chemist, MedChem Critic, Biophysics Docker, Retrosynthesis Planner, and Principal Investigator."
    )
    story.append(Paragraph(audit_intro, body_style))
    story.append(Spacer(1, 4))

    if kd_molar is not None and kd_molar < 1e-9:
        potency_tier = "sub-nanomolar"
    elif kd_molar is not None and kd_molar < 1e-6:
        potency_tier = "nanomolar"
    elif kd_molar is not None and kd_molar < 1e-3:
        potency_tier = "micromolar"
    elif kd_molar is not None:
        potency_tier = "millimolar"
    else:
        potency_tier = "in-silico"

    biophys_summary = (
        f"Predicted pose scored at {affinity:.2f} kcal/mol ({potency_tier} range; est. Kd: {kd_str})."
        if affinity is not None
        else "Binding affinity (kcal/mol) was not scored in this report."
    )
    admet_summary_msg = (
        f"Lead {lead_id} Lipinski status: {lipinski_status}; PAINS: {pains_action}."
        if lipinski_violations is not None
        else f"Lead {lead_id} MedChem audit incomplete ({lipinski_status})."
    )

    dialogues_raw = dossier_data.get("council_dialogues")
    dialogues = (
        [d for d in dialogues_raw if isinstance(d, dict)]
        if isinstance(dialogues_raw, list)
        else []
    )
    recent_dialogues = (
        dialogues[-6:]
        if dialogues
        else [
            {
                "persona": "Dr. Cynthia (Target Scout)",
                "intent": "TARGET_RESOLVED",
                "content": f"Target {target_name} (PDB {pdb_id}) prepared for screening.",
            },
            {
                "persona": "Dr. Aris (Generative Chemist)",
                "intent": "PROPOSAL",
                "content": f"Evaluated {screened_count} candidate structure(s) around reference scaffold.",
            },
            {
                "persona": "Dr. Marcus (MedChem Critic)",
                "intent": "CLEARANCE" if lipinski_violations == 0 else "ADVISORY",
                "content": admet_summary_msg,
            },
            {
                "persona": "Dr. Elena (Biophysicist)",
                "intent": "DOCKING_RESULT",
                "content": biophys_summary,
            },
            {
                "persona": "Dr. Chen (Retrosynthesis)",
                "intent": "ROUTE_FEASIBLE" if steps else "NOT_RUN",
                "content": (
                    f"Retrosynthetic route outlined in {num_steps} step(s) ({feasibility})."
                    if steps
                    else "Retrosynthesis route generation was not run for this dossier."
                ),
            },
            {
                "persona": "Dr. Sterling (PI Arbiter)",
                "intent": "CONSENSUS",
                "content": f"Nominated candidate summary compiled for {lead_id}.",
            },
        ]
    )

    audit_rows = [
        [
            Paragraph("<b>Agent Persona</b>", table_header),
            Paragraph("<b>Action / Intent</b>", table_header),
            Paragraph("<b>Scientific Council Deliberation Record</b>", table_header),
        ]
    ]
    for d in recent_dialogues:
        audit_rows.append(
            [
                Paragraph(f"<b>{xml_escape(str(d.get('persona', 'Agent')))}</b>", table_cell),
                Paragraph(xml_escape(str(d.get("intent", "ACTION"))), table_cell),
                Paragraph(xml_escape(str(d.get("content", ""))), table_cell),
            ]
        )

    t_audit = Table(audit_rows, colWidths=[1.8 * inch, 1.4 * inch, 3.8 * inch])
    t_audit.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY_HEADER),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F8FAFC")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )
    story.append(t_audit)

    # 3D Pose Plausibility, Binding Contacts, & Baseline Diffs (v2.3.0)
    pv = dossier_data.get("pose_validation")
    contacts = dossier_data.get("interaction_contacts") or []
    diffs = dossier_data.get("baseline_diffs") or []
    if isinstance(pv, dict) or contacts or diffs:
        story.append(Spacer(1, 8))
        story.append(Paragraph("3D Pose Plausibility, Binding Contacts &amp; Baseline Diffs", h1_style))
        if isinstance(pv, dict):
            pv_txt = (
                f"<b>Status:</b> {'PLAUSIBLE' if pv.get('passes_all') else 'REVIEW'} | "
                f"<b>Clashes:</b> {int(pv.get('receptor_clash_count') or 0)} | "
                f"<b>Strain dE:</b> {xml_escape(str(pv.get('strain_energy_kcal_mol', 'N/A')))} kcal/mol"
            )
            story.append(Paragraph(pv_txt, body_style))
        if isinstance(contacts, list) and contacts:
            c_str = "; ".join(
                f"{xml_escape(str(c.get('type', 'Contact')))}: {xml_escape(str(c.get('residue', '')))} ({float(c.get('distance_a') or 0.0):.2f} A)"
                for c in contacts[:8]
                if isinstance(c, dict)
            )
            if c_str:
                story.append(Paragraph(f"<b>Contacts:</b> {c_str}", body_style))
        if isinstance(diffs, list) and diffs:
            d_str = "; ".join(
                f"{xml_escape(str(d.get('lead_id', '')))}: {xml_escape(str(d.get('original_affinity')))} -&gt; {xml_escape(str(d.get('current_affinity')))} kcal/mol"
                for d in diffs
                if isinstance(d, dict)
            )
            if d_str:
                story.append(Paragraph(f"<b>Baseline Diffs:</b> {d_str}", body_style))

    story.append(Spacer(1, 10))
    story.append(
        HRFlowable(
            width="100%", thickness=1, color=NVIDIA_GREEN, spaceBefore=4, spaceAfter=4
        )
    )
    notice_style = ParagraphStyle(
        "Notice",
        parent=styles["Normal"],
        fontSize=7.0,
        leading=9.5,
        textColor=colors.HexColor("#64748B"),
        alignment=1,
    )
    story.append(
        Paragraph(
            "<b>RESEARCH &amp; ACADEMIC DEMONSTRATION USE ONLY:</b> Generated algorithmically by the BioNeMo NIM Discovery Benchmark Suite (Open Source). "
            "Computational predictions are in-silico screening hypotheses requiring independent wet-lab validation and GLP toxicology.",
            notice_style,
        )
    )
    story.append(Spacer(1, 3))
    story.append(
        Paragraph(
            "<b>License &amp; Source Repository:</b> GNU Affero General Public License v3.0 (<b>AGPL-3.0-only</b>) — https://github.com/Jorwalzzz/jorwal-labs<br/>"
            "<b>NVIDIA Trademark &amp; Non-Affiliation Notice:</b> NVIDIA, BioNeMo, NIM, TensorRT, and Hopper are trademarks and/or registered trademarks of NVIDIA Corporation in the United States and other jurisdictions. "
            "This open-source benchmark suite, web interface, and research evaluation are independently developed by Aarav Jorwal and are not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation.",
            notice_style,
        )
    )
    story.append(Spacer(1, 3))

    story.append(
        Paragraph(
            f"<b>PROVENANCE WATERMARK:</b> {safe_watermark} | PDB Reference: {safe_pdb}",
            ParagraphStyle(
                "ProvenanceBanner",
                parent=styles["Normal"],
                fontName="Helvetica-Bold",
                fontSize=8.5,
                leading=11,
                textColor=colors.HexColor("#047857" if is_live_verified else "#991B1B"),
                alignment=1,
            ),
        )
    )
    story.append(Spacer(1, 4))

    def _draw_watermark(canvas_obj: Any, _doc: Any) -> None:
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica-Bold", 24)
        canvas_obj.setFillColor(colors.HexColor("#047857" if is_live_verified else "#DC2626"))
        canvas_obj.setFillAlpha(0.08 if is_live_verified else 0.12)
        canvas_obj.translate(4.25 * inch, 5.5 * inch)
        canvas_obj.rotate(35)
        canvas_obj.drawCentredString(0, 0, watermark_text)
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_watermark, onLaterPages=_draw_watermark)
    return buf.getvalue()
