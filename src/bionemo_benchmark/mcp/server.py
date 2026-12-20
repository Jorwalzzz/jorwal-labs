"""
NVIDIA BioNeMo MCP Server for Antigravity IDE.

Provides native Model Context Protocol (MCP) tools for interacting with:
- NVIDIA BioNeMo & NIM microservices (ESM-2 embeddings, DiffDock molecular docking)
- RDKit cheminformatics (SMILES sanitization, valency, molecular descriptors)
- Macromolecular sequence & PDB preprocessing (IUPAC validation, residue counting)
- BioNeMo benchmark runner and metric profiling
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import requests

from bionemo_benchmark.agents.admet_critic import ADMETCriticAgent
from bionemo_benchmark.agents.retrosynthesis_agent import RetrosynthesisAgent
from bionemo_benchmark.core.client import CANONICAL_AMINO_ACIDS, NimBioClient
from bionemo_benchmark.core.models import MoleculeCandidate
from bionemo_benchmark.core.pipeline import BenchmarkPipeline
from bionemo_benchmark.domain.interactions import InteractionProfiler
from bionemo_benchmark.domain.pdb_utils import (
    extract_sequence_from_pdb,
    generate_synthetic_backbone,
    sanitize_pdb_atom_records,
)
from bionemo_benchmark.domain.pose_validation import PosePlausibilityValidator
from bionemo_benchmark.infra.security_sentinel import (
    BiosecurityScreener,
    SafeSanitizer,
    SecretScrubber,
)

MAX_PDB_BYTES = 5_242_880
_RESTRICTED_DATA_FILES = frozenset(
    {
        "users_auth.json",
        "trial_ledger.json",
        "feedback_submissions.json",
        "owner_auth.json",
    }
)


def _scrub_error(err: Exception | str) -> str:
    return SecretScrubber.scrub(str(err))


def _screen_biosecurity(target_name: str = "", sequence: str | None = None) -> str | None:
    is_safe, reason = BiosecurityScreener.screen_target(target_name, sequence=sequence)
    if not is_safe:
        return SecretScrubber.scrub(reason or "BIOSECURITY_RESTRICTION: Execution halted.")
    return None


def _screen_pdb_biosecurity(pdb_text: str, label: str = "") -> str | None:
    header_lines = [
        line.strip()
        for line in pdb_text.splitlines()[:100]
        if line.startswith(("HEADER", "TITLE", "COMPND"))
    ]
    target_label = " ".join(header_lines) if header_lines else label
    if err := _screen_biosecurity(target_label):
        return err

    atom_lines = [line for line in pdb_text.splitlines() if line.startswith("ATOM  ")]
    chains = {line[21] for line in atom_lines if len(line) >= 22}
    for ch in sorted(chains):
        ch_seq = extract_sequence_from_pdb(pdb_text, chain_id=ch)
        if ch_seq and (err := _screen_biosecurity(target_label, sequence=ch_seq[:5000])):
            return err
    return None

PROJECT_ROOT = Path(__file__).resolve().parent
while PROJECT_ROOT.parent != PROJECT_ROOT and not (PROJECT_ROOT / "pyproject.toml").exists():
    PROJECT_ROOT = PROJECT_ROOT.parent

try:
    from mcp.server.fastmcp import FastMCP
except (ImportError, ModuleNotFoundError):
    try:
        from mcp.server.mcpserver import MCPServer as FastMCP
    except (ImportError, ModuleNotFoundError):
        class FastMCP:  # type: ignore
            def __init__(self, name="bionemo-tools", **kwargs):
                self.name = name

            def tool(self, *args, **kwargs):
                def decorator(func):
                    return func
                return decorator

            def run(self, *args, **kwargs) -> None:
                print(
                    "Error: 'mcp' Python SDK is not installed. "
                    "Install optional dev dependencies (e.g. `pip install 'mcp>=1.2.0,<2'`) to run the MCP server.",
                    file=sys.stderr,
                )
                raise SystemExit(1)

mcp = FastMCP("bionemo-tools")


@mcp.tool()
def bionemo_validate_sequence(sequence: str) -> dict[str, Any]:
    """
    Validate and profile a protein amino acid sequence for NVIDIA BioNeMo / ESM-2.
    
    Args:
        sequence: Single-letter amino acid sequence (IUPAC format).
        
    Returns:
        Dictionary with validation status, clean sequence, length, and residue frequency.
    """
    try:
        clean_seq = NimBioClient.validate_protein_sequence(sequence)
        if bio_err := _screen_biosecurity("sequence_validation", sequence=clean_seq):
            return {
                "valid": False,
                "error": bio_err,
                "allowed_canonical_amino_acids": sorted(CANONICAL_AMINO_ACIDS),
            }
        counts = {aa: clean_seq.count(aa) for aa in sorted(set(clean_seq))}
        est_mw_kda = round((len(clean_seq) * 110.0) / 1000.0, 2)
        return {
            "valid": True,
            "length": len(clean_seq),
            "estimated_mw_kda": est_mw_kda,
            "residue_counts": counts,
            "sanitized_sequence": clean_seq[:60] + ("..." if len(clean_seq) > 60 else ""),
            "full_sequence": clean_seq,
        }
    except Exception as exc:
        return {
            "valid": False,
            "error": _scrub_error(exc),
            "allowed_canonical_amino_acids": sorted(CANONICAL_AMINO_ACIDS),
        }


@mcp.tool()
def bionemo_sanitize_smiles(smiles: str) -> dict[str, Any]:
    """
    Validate, sanitize, and extract physicochemical descriptors for a small molecule SMILES
    before dispatching to NVIDIA NIM DiffDock or MolMIM.
    
    Args:
        smiles: Chemical structure SMILES string.
        
    Returns:
        Dictionary containing canonical SMILES, Molecular Weight, LogP, TPSA, HBD, HBA.
    """
    try:
        sanitization_result = BenchmarkPipeline.sanitize_ligand_smiles(smiles)
    except Exception as exc:
        return {
            "valid": False,
            "error": _scrub_error(exc),
        }
    if not sanitization_result.is_valid:
        return {
            "valid": False,
            "error": _scrub_error(sanitization_result.error_message or "Invalid SMILES."),
            "input_smiles": smiles,
        }
    
    return {
        "valid": True,
        "canonical_smiles": sanitization_result.canonical_smiles,
        "molecular_formula": sanitization_result.molecular_formula,
        "molecular_weight": sanitization_result.molecular_weight,
        "logp": sanitization_result.log_p,
        "tpsa": sanitization_result.tpsa,
        "h_bond_donors": sanitization_result.num_hbd,
        "h_bond_acceptors": sanitization_result.num_hba,
        "rotatable_bonds": sanitization_result.num_rotatable_bonds,
    }


@mcp.tool()
def bionemo_query_esm2_embedding(sequence: str, mock: bool = True) -> dict[str, Any]:
    """
    Query NVIDIA NIM ESM-2 (650M) for per-residue embeddings.
    
    Args:
        sequence: Valid IUPAC protein amino acid sequence.
        mock: If True, uses the realistic simulation mock (zero API credits required).
              If False, calls live NVIDIA NIM microservice using NVIDIA_API_KEY.
              
    Returns:
        Summary of sequence length, hidden dimension, latency breakdown, and embedding shape.
    """
    try:
        clean_seq = NimBioClient.validate_protein_sequence(sequence)
        if bio_err := _screen_biosecurity("esm2_embedding", sequence=clean_seq):
            return {"valid": False, "error": bio_err}
        client = NimBioClient(mock=mock)
        resp = client.get_esm2_embeddings(clean_seq)
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(exc)}

    total_ms = resp.latency.total_latency_ms
    tok_sec = round((resp.sequence_length / (total_ms / 1000.0)), 1) if total_ms > 0 else 0
    return {
        "model": resp.model,
        "is_mock": resp.is_mock,
        "sequence_length": resp.sequence_length,
        "hidden_dim": resp.hidden_dim,
        "total_latency_ms": round(total_ms, 2),
        "server_inference_ms": round(resp.latency.server_inference_ms, 2),
        "network_overhead_ms": round(resp.latency.network_overhead_ms, 2),
        "tokens_per_second": tok_sec,
    }


@mcp.tool()
def bionemo_query_diffdock(
    protein_sequence: str,
    ligand_smiles: str,
    pdb_content: str | None = None,
    mock: bool = True,
) -> dict[str, Any]:
    """
    Predict small molecule binding poses and affinities using NVIDIA NIM DiffDock.
    
    Args:
        protein_sequence: Amino acid sequence of the target protein.
        ligand_smiles: SMILES string of the small molecule drug/ligand.
        pdb_content: Optional raw PDB file string. If not provided, a synthetic backbone is generated.
        mock: If True, uses simulated realistic response. If False, calls live NIM endpoint.
        
    Returns:
        Docking results including top affinity (kcal/mol), number of poses, and latency profile.
    """
    try:
        clean_seq = NimBioClient.validate_protein_sequence(protein_sequence)
        if bio_err := _screen_biosecurity("diffdock_target", sequence=clean_seq):
            return {"error": bio_err}

        chem_res = BenchmarkPipeline.sanitize_ligand_smiles(ligand_smiles)
        if not chem_res.is_valid:
            return {"error": _scrub_error(f"Invalid SMILES: {chem_res.error_message}")}

        if pdb_content is not None:
            if not isinstance(pdb_content, str):
                return {"error": "pdb_content must be a string."}
            if pdb_content != "":
                if len(pdb_content.encode("utf-8")) > MAX_PDB_BYTES:
                    return {"error": "pdb_content exceeds 5 MB byte cap."}
                if bio_err := _screen_pdb_biosecurity(pdb_content, label="diffdock_pdb"):
                    return {"error": bio_err}
                pdb_str = sanitize_pdb_atom_records(pdb_content)
            else:
                pdb_str = generate_synthetic_backbone(clean_seq)
        else:
            pdb_str = generate_synthetic_backbone(clean_seq)

        client = NimBioClient(mock=mock)
        resp = client.dock_complex(
            protein_sequence=clean_seq,
            ligand_smiles=chem_res.canonical_smiles,
            protein_pdb=pdb_str,
        )
    except Exception as exc:
        return {"error": _scrub_error(exc)}

    poses_summary = [
        {
            "rank": p.rank,
            "confidence_score": round(p.confidence_score, 3),
            "affinity_kcal_mol": (
                round(p.predicted_affinity_kcal_mol, 2)
                if p.predicted_affinity_kcal_mol is not None
                else None
            ),
            "rmsd": round(p.rmsd, 2),
        }
        for p in resp.poses
    ]

    top_affinity = (
        round(resp.top_affinity_kcal_mol, 2)
        if resp.top_affinity_kcal_mol is not None
        else None
    )
    return {
        "model": resp.model,
        "is_mock": resp.is_mock,
        "num_poses": resp.num_poses,
        "top_affinity_kcal_mol": top_affinity,
        "poses": poses_summary,
        "latency_ms": round(resp.latency.total_latency_ms, 2),
    }


@mcp.tool()
def bionemo_run_benchmark(
    mock: bool = True,
    complexes_path: str = "data/sample_complexes.json",
) -> dict[str, Any]:
    """
    Execute the NVIDIA BioNeMo & NIM Inference Benchmark Suite across the sample complexes.

    Args:
        mock: If True, executes using zero-configuration simulated responses.
              If False, connects to live NVIDIA NIM endpoints using NVIDIA_API_KEY.
        complexes_path: Path to JSON file under data/ containing complexes (default: data/sample_complexes.json).

    Returns:
        Consolidated summary metrics table, speedup factors, and throughput.
    """
    data_dir = (PROJECT_ROOT / "data").resolve()
    try:
        json_path = SafeSanitizer.validate_safe_path(complexes_path, PROJECT_ROOT)
    except ValueError as val_err:
        return {"error": _scrub_error(val_err)}

    if not json_path.resolve().is_relative_to(data_dir):
        return {
            "error": _scrub_error(
                f"Path traversal detected: '{complexes_path}' must reside within '{data_dir}'."
            )
        }

    if (
        json_path.name.startswith(".")
        or json_path.suffix.lower() != ".json"
        or json_path.name in _RESTRICTED_DATA_FILES
    ):
        return {"error": "Access to restricted or non-JSON data file is disallowed."}

    if not json_path.exists():
        return {"error": _scrub_error(f"Complexes file not found at {json_path}")}

    try:
        with open(json_path, encoding="utf-8") as f:
            complexes = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        return {"error": _scrub_error(f"Failed to parse complexes JSON: {exc}")}

    if not isinstance(complexes, list) or not all(isinstance(c, dict) for c in complexes):
        return {"error": "Complexes JSON must be a list of complex objects."}

    for c in complexes:
        target_name = str(c.get("target_name", "") or "")
        seq = c.get("sequence")
        if bio_err := _screen_biosecurity(
            target_name, sequence=str(seq) if seq is not None else None
        ):
            return {"error": bio_err}

    try:
        pipeline = BenchmarkPipeline(mock=mock)
        records = [pipeline.evaluate_complex(c, benchmark_runs=1) for c in complexes]
    except Exception as exc:
        return {"error": _scrub_error(exc)}

    summary = []
    for r in records:
        summary.append({
            "complex_id": r.complex_id,
            "protein_name": r.target_name,
            "length_aa": r.residue_count,
            "ligand_name": r.drug_name,
            "cpu_latency_ms": round(r.cpu_total_latency_ms, 1),
            "cpu_throughput_tok_s": round(r.cpu_tokens_per_sec, 1),
            "nim_latency_ms": round(r.nim_total_latency_ms, 1),
            "nim_throughput_tok_s": round(r.nim_tokens_per_sec, 1),
            "speedup": round(r.speedup_factor, 2),
            "diffdock_top_affinity_kcal_mol": (
                round(r.diffdock_top_affinity_kcal_mol, 2)
                if r.diffdock_top_affinity_kcal_mol is not None
                else None
            ),
        })

    return {
        "status": "success",
        "mock_mode": mock,
        "num_complexes_evaluated": len(records),
        "results": summary,
    }


@mcp.tool()
def bionemo_fetch_rcsb_pdb(pdb_id: str) -> dict[str, Any]:
    """
    Fetch, clean, and validate macromolecular structures directly from RCSB PDB.
    Strips solvent, crystallographic waters, and isolates canonical protein chains.
    
    Args:
        pdb_id: 4-character PDB code (e.g. '2ITZ', '6LU7', '8AZV', '4MNE').
        
    Returns:
        Dictionary with status, clean PDB atom count, residue count, and extracted sequence.
    """
    try:
        clean_id = SafeSanitizer.validate_pdb_id(pdb_id)
    except ValueError:
        return {
            "valid": False,
            "error": _scrub_error(
                f"Invalid PDB ID format: '{pdb_id}'. Must strictly match ^[1-9][A-Za-z0-9]{{3}}$."
            ),
        }

    try:
        url = SafeSanitizer.validate_outbound_url(f"https://files.rcsb.org/download/{clean_id}.pdb")
        with requests.request(
            "GET",
            url,
            headers={"User-Agent": "BioNeMo-Antigravity/1.0"},
            timeout=10.0,
            verify=True,
            allow_redirects=False,
            stream=True,
        ) as response:
            if response.status_code != 200:
                return {
                    "valid": False,
                    "error": f"Failed to download PDB {clean_id} from RCSB: HTTP {response.status_code}",
                }
            content_length = response.headers.get("Content-Length")
            if content_length is not None:
                try:
                    if int(content_length) > MAX_PDB_BYTES:
                        return {
                            "valid": False,
                            "error": f"PDB {clean_id} exceeds 5 MB download cap.",
                        }
                except ValueError:
                    pass
            chunks: list[bytes] = []
            total_bytes = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total_bytes += len(chunk)
                if total_bytes > MAX_PDB_BYTES:
                    return {
                        "valid": False,
                        "error": f"PDB {clean_id} exceeds 5 MB download cap.",
                    }
                chunks.append(chunk)
            raw_pdb = b"".join(chunks).decode("utf-8", errors="replace")
    except Exception as exc:
        return {
            "valid": False,
            "error": _scrub_error(f"Failed to download PDB {clean_id} from RCSB: {exc!s}"),
        }

    try:
        if bio_err := _screen_pdb_biosecurity(raw_pdb, label=clean_id):
            return {"valid": False, "error": bio_err}
        clean_pdb = sanitize_pdb_atom_records(raw_pdb)
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(exc)}

    atom_lines = [line for line in clean_pdb.splitlines() if line.startswith("ATOM  ")]

    # Extract unique residue IDs
    residues = set()
    for line in atom_lines:
        if len(line) >= 26:
            residues.add((line[21], line[22:26].strip()))  # (chain, resseq)
            
    return {
        "valid": True,
        "pdb_id": clean_id,
        "total_atoms": len(atom_lines),
        "total_residues": len(residues),
        "download_url": url,
        "sanitized_pdb_preview": "\n".join(atom_lines[:15]) + ("\n..." if len(atom_lines) > 15 else ""),
    }


@mcp.tool()
def bionemo_query_esmfold(sequence: str, mock: bool = True) -> dict[str, Any]:
    """
    Predict atomic 3D protein structure from amino acid sequence via NVIDIA BioNeMo ESMFold NIM.
    
    Args:
        sequence: IUPAC protein amino acid sequence.
        mock: If True, uses zero-credit realistic simulation with predicted pLDDT confidence.
              If False, calls live NVIDIA NIM ESMFold endpoint.
              
    Returns:
        Dictionary with predicted structure status, average pLDDT confidence, and atom records.
    """
    try:
        clean_seq = NimBioClient.validate_protein_sequence(sequence)
        if bio_err := _screen_biosecurity("esmfold_target", sequence=clean_seq):
            return {"valid": False, "error": bio_err}
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(exc)}

    if mock:
        synthetic_pdb = generate_synthetic_backbone(clean_seq)
        avg_plddt = 88.5
        return {
            "model": "meta/esmfold",
            "is_mock": True,
            "sequence_length": len(clean_seq),
            "mean_plddt": avg_plddt,
            "confidence_assessment": "High confidence backbone and active pocket geometry",
            "total_atoms": len(synthetic_pdb.splitlines()),
            "estimated_latency_ms": 1420.0,
            "pdb_preview": "\n".join(synthetic_pdb.splitlines()[:10]),
        }

    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        return {"valid": False, "error": "NVIDIA_API_KEY not configured in environment"}

    try:
        url = SafeSanitizer.validate_outbound_url("https://health.api.nvidia.com/v1/biology/meta/esmfold")
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        resp = SafeSanitizer.safe_http_request(
            "POST",
            url,
            headers=headers,
            json_payload={"sequence": clean_seq},
            timeout=30.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "model": "meta/esmfold",
            "is_mock": False,
            "sequence_length": len(clean_seq),
            "data": data,
        }
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(f"NIM ESMFold call failed: {exc!s}")}


@mcp.tool()
def bionemo_compare_known_inhibitors(target_name: str, candidate_affinity_kcal_mol: float | None = None) -> dict[str, Any]:
    """
    Benchmark AI-generated candidate molecules against clinically approved reference drugs.
    
    Args:
        target_name: Target identifier or disease (e.g. 'EGFR', 'Mpro', 'HER2', 'KRAS', 'PARP1').
        candidate_affinity_kcal_mol: Optional predicted affinity of candidate (in kcal/mol, e.g. -9.5).
        
    Returns:
        Clinical reference drug benchmarks with IC50, experimental affinity, and comparative score.
    """
    database = {
        "EGFR": {
            "disease": "Non-Small Cell Lung Cancer (NSCLC)",
            "reference_drugs": [
                {"name": "Osimertinib (Tagrisso)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -9.2, "ic50_nm": 12.0, "mechanism": "Irreversible 3rd-gen T790M mutant inhibitor"},
                {"name": "Gefitinib (Iressa)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -8.7, "ic50_nm": 33.0, "mechanism": "1st-gen ATP-competitive kinase inhibitor"},
            ]
        },
        "MPRO": {
            "disease": "SARS-CoV-2 / COVID-19",
            "reference_drugs": [
                {"name": "Nirmatrelvir (Paxlovid)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -10.1, "ic50_nm": 3.2, "mechanism": "Covalent inhibitor targeting catalytic Cys145"},
                {"name": "Ensitrelvir (Xocova)", "status": "Approved (Japan)", "experimental_affinity_kcal_mol": -9.6, "ic50_nm": 13.0, "mechanism": "Non-covalent non-peptidic Mpro inhibitor"},
            ]
        },
        "HER2": {
            "disease": "HER2+ Metastatic Breast Cancer",
            "reference_drugs": [
                {"name": "Tucatinib (Tukysa)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -9.5, "ic50_nm": 6.9, "mechanism": "Highly selective HER2 kinase inhibitor"},
                {"name": "Lapatinib (Tykerb)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -9.1, "ic50_nm": 10.8, "mechanism": "Dual EGFR / HER2 reversible inhibitor"},
            ]
        },
        "KRAS": {
            "disease": "Colorectal and Pancreatic Ductal Adenocarcinoma",
            "reference_drugs": [
                {"name": "Sotorasib (Lumakras)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -8.9, "ic50_nm": 48.0, "mechanism": "Switch-II pocket covalent G12C inhibitor"},
                {"name": "MRTX1133", "status": "Clinical Trials", "experimental_affinity_kcal_mol": -9.4, "ic50_nm": 5.0, "mechanism": "Selective non-covalent G12D inhibitor"},
            ]
        },
        "PARP1": {
            "disease": "BRCA-Mutated Ovarian & Breast Cancer",
            "reference_drugs": [
                {"name": "Olaparib (Lynparza)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -10.3, "ic50_nm": 5.0, "mechanism": "NAD+ competitor inducing synthetic lethality"},
                {"name": "Niraparib (Zejula)", "status": "FDA Approved", "experimental_affinity_kcal_mol": -9.8, "ic50_nm": 3.8, "mechanism": "PARP-1/2 catalytic trapping inhibitor"},
            ]
        }
    }
    
    if not isinstance(target_name, str) or not target_name.strip():
        return {
            "found": False,
            "message": "Target name must be a non-empty string.",
            "available_targets": list(database.keys()),
        }

    if bio_err := _screen_biosecurity(target_name):
        return {
            "found": False,
            "error": bio_err,
            "available_targets": list(database.keys()),
        }

    if candidate_affinity_kcal_mol is not None and not math.isfinite(candidate_affinity_kcal_mol):
        return {
            "found": False,
            "error": "candidate_affinity_kcal_mol must be a finite number.",
            "available_targets": list(database.keys()),
        }

    key = target_name.strip().upper()
    matched_entry = database.get(key)
    if matched_entry is None:
        for k, entry in database.items():
            if k in key or (len(key) >= 3 and k.startswith(key)):
                matched_entry = entry
                break
            
    if not matched_entry:
        return {
            "found": False,
            "message": f"Target '{target_name}' not in standard clinical reference set.",
            "available_targets": list(database.keys()),
        }
        
    result = {
        "found": True,
        "target": target_name.upper(),
        "disease_indication": matched_entry["disease"],
        "clinical_reference_benchmarks": matched_entry["reference_drugs"],
    }
    
    if candidate_affinity_kcal_mol is not None:
        best_ref = min(r["experimental_affinity_kcal_mol"] for r in matched_entry["reference_drugs"])
        delta = candidate_affinity_kcal_mol - best_ref
        result["comparison"] = {
            "candidate_affinity_kcal_mol": candidate_affinity_kcal_mol,
            "best_clinical_benchmark_kcal_mol": best_ref,
            "affinity_delta_kcal_mol": round(delta, 2),
            "assessment": "Superior binding energy to clinical drug" if delta < 0 else "Comparable / sub-nanomolar range" if delta <= 0.5 else "Moderate binding energy",
        }
        
    return result


def _mcp_finite(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _mcp_finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_mcp_finite(v) for v in obj]
    return obj


@mcp.tool()
def bionemo_screen_medchem(smiles: str) -> dict[str, Any]:
    """
    Screens a SMILES molecule with RDKit PAINS A/B/C, BRENK, Ertl SA, BOILED-Egg GI/BBB,
    and multi-fragment salt stripping (max 2048 characters).
    """
    if not isinstance(smiles, str) or not smiles.strip() or len(smiles.strip()) > 2048:
        return {"valid": False, "error": "SMILES must be non-empty and <= 2048 characters."}
    try:
        clean_smi = SafeSanitizer.sanitize_chemical_smiles(smiles, max_length=2048)
        critic = ADMETCriticAgent()
        cand = MoleculeCandidate(id="MCP-SCREEN", smiles=clean_smi, parent_smiles=clean_smi)
        evaluated, _ = critic.evaluate_candidates([cand])
        res = evaluated[0]
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(exc)}
    if res.admet_verdict == "REJECT" and "SMILES parse error" in " ".join(res.admet_notes):
        return {"valid": False, "error": "Invalid SMILES chemical structure."}

    return _mcp_finite(
        {
            "valid": True,
            "smiles": clean_smi,
            "molecular_formula": res.molecular_formula,
            "mw": res.mw,
            "logp": res.logp,
            "tpsa": res.tpsa,
            "qed": res.qed,
            "sascore": res.sascore,
            "pains_alerts": res.pains_alerts,
            "brenk_alerts": res.brenk_alerts,
            "passes_lipinski": res.passes_lipinski,
            "passes_veber": res.passes_veber,
            "gi_absorption_high": res.gi_absorption_high,
            "bbb_permeable": res.bbb_permeable,
            "is_salt_desalted": res.is_salt_desalted,
            "herg_liability": res.herg_liability,
            "admet_verdict": res.admet_verdict,
            "admet_notes": res.admet_notes,
        }
    )


@mcp.tool()
def bionemo_validate_pose(
    pose_sdf: str,
    pdb_text: str = "",
    covalent_residue: str | None = None,
) -> dict[str, Any]:
    """
    Validates 3D pose plausibility (bond geometry, intra/receptor clashes, SVD ring planarity,
    and constrained H-relaxed ΔE_strain) and profiles directional 3D protein-ligand interactions.
    Enforces 1 MB SDF and 5 MB PDB byte limits.
    """
    if not isinstance(pose_sdf, str) or not pose_sdf.strip():
        return {"valid": False, "error": "pose_sdf must be a non-empty SDF block."}
    if len(pose_sdf.encode("utf-8")) > 1_048_576:
        return {"valid": False, "error": "pose_sdf exceeds 1 MB byte cap."}
    if not isinstance(pdb_text, str):
        return {"valid": False, "error": "pdb_text must be a string."}
    if len(pdb_text.encode("utf-8")) > MAX_PDB_BYTES:
        return {"valid": False, "error": "pdb_text exceeds 5 MB byte cap."}

    try:
        if pdb_text.strip() and (
            bio_err := _screen_pdb_biosecurity(pdb_text, label="pose_validation")
        ):
            return {"valid": False, "error": bio_err}

        validator = PosePlausibilityValidator()
        validation = validator.validate_pose(
            pose_sdf=pose_sdf,
            pdb_text=pdb_text,
            covalent_residue=covalent_residue,
        )
        if validation.get("error"):
            return {"valid": False, "error": _scrub_error(validation["error"])}

        profiler = InteractionProfiler()
        contacts = (
            profiler.profile_interactions(pose_sdf=pose_sdf, pdb_text=pdb_text)
            if pdb_text.strip()
            else []
        )
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(exc)}
    return _mcp_finite(
        {
            "valid": True,
            "pose_validation": validation,
            "interaction_contacts": contacts,
        }
    )


@mcp.tool()
def bionemo_plan_retrosynthesis(smiles: str) -> dict[str, Any]:
    """
    Deconstructs a target SMILES (max 2048 chars) into a depth-3 binary recursive BRICS
    synthesis tree with capped terminal building-block fragments.
    """
    if not isinstance(smiles, str) or not smiles.strip() or len(smiles.strip()) > 2048:
        return {"valid": False, "error": "SMILES must be non-empty and <= 2048 characters."}
    try:
        clean_smi = SafeSanitizer.sanitize_chemical_smiles(smiles, max_length=2048)
        agent = RetrosynthesisAgent()
        cand = MoleculeCandidate(id="MCP-RETRO", smiles=clean_smi, parent_smiles=clean_smi)
        plan = agent.plan_synthesis_route(cand)
    except Exception as exc:
        return {"valid": False, "error": _scrub_error(exc)}
    if plan.num_steps == 0:
        return {"valid": False, "error": _scrub_error(plan.overall_feasibility)}

    return _mcp_finite(
        {
            "valid": True,
            "target_smiles": plan.target_smiles,
            "num_steps": plan.num_steps,
            "feasibility": plan.overall_feasibility,
            "is_convergent": plan.is_convergent,
            "route_tree": plan.route_tree,
            "starting_materials": plan.starting_materials,
            "estimated_turnaround_days": plan.estimated_turnaround_days,
        }
    )


def main(argv: list[str] | None = None) -> None:
    """Run the BioNeMo FastMCP tool server."""
    parser = argparse.ArgumentParser(
        prog="bionemo-mcp",
        description="NVIDIA BioNeMo & RDKit Model Context Protocol (MCP) server.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "sse", "streamable-http"),
        default="stdio",
        help="MCP transport protocol to serve (default: stdio).",
    )
    args = parser.parse_args(argv)
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
