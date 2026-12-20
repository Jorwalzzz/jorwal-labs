#!/usr/bin/env python3
"""
PDB Dataset Footprint Auditor & Fetcher for BioNeMo NIM Benchmark Suite.

Audits, verifies, and synchronizes the 10 reference crystallographic PDBs in `data/pdbs/`
consumed by the Discovery Cockpit, Stage B 3D Pose Lab, and benchmark suites.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# Add src to sys.path to access security sentinel
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from bionemo_benchmark.infra.security_sentinel import SafeSanitizer

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_PDBS_DIR = BASE_DIR / "data" / "pdbs"

RCSB_URL_TEMPLATE = "https://files.rcsb.org/download/{pdb_id}.pdb"
MAX_PDB_BYTES = 5 * 1024 * 1024  # 5 MB cap


@dataclass(frozen=True)
class PDBMetadata:
    pdb_id: str
    target_name: str
    indication: str
    expected_size_kb: float
    expected_sha256: str


ACTIVE_PDBS: tuple[PDBMetadata, ...] = (
    PDBMetadata("1DLS", "Dihydrofolate Reductase", "Oncology / Antibacterial", 120.6, "c0cd123e131133b432cf9fcfef8d1eac6051ff9fe68aef1b9619d49285e071a2"),
    PDBMetadata("1IEP", "Abl Tyrosine Kinase", "Chronic Myeloid Leukemia", 357.0, "7333147ff6c12f4d89fd3358dadbeac2c596c91528686566709c8634e5fd19a4"),
    PDBMetadata("1M17", "EGFR Kinase Domain", "Non-Small Cell Lung Cancer", 201.1, "cf01d6e6e09470ca62ee728a4d9a5de2450d655070b4cbef1437a28fcba70f45"),
    PDBMetadata("1UBQ", "Ubiquitin", "Structural Reference Standard", 48.2, "a8f971543cf43e20ebf93c5400fad9343541aaaded617c259cef2ca926838003"),
    PDBMetadata("2ITZ", "EGFR L858R Mutant", "NSCLC EGFR L858R (Gefitinib)", 251.8, "bc785148bb64d4223774f5dfa4b899223b222ca0aa36be5a4498d46ca8110cbe"),
    PDBMetadata("3IKA", "EGFR T790M Mutant", "Drug-Resistant NSCLC (WZ4002)", 449.1, "9f67b9cb377e8a93dc5a04448df5eccc25107b94d7a6eaabe92146348b1b2f0e"),
    PDBMetadata("3PP0", "HER2 Kinase Domain", "Breast & Gastric Cancers", 828.3, "5777cc9437500804c18035cb908eae5eda95fe39dca6110f796745deff81bcdd"),
    PDBMetadata("4MNE", "BRAF:MEK1 Complex", "MAPK Pathway / Oncology", 1559.3, "499755ec1d52291af9fa5bbc4cf547fde601f18f15d50efcfd0a4d328fec4240"),
    PDBMetadata("7BQY", "SARS-CoV-2 Mpro Protease", "COVID-19 Antiviral Target", 445.0, "29180ac0aadcabcc77e65dde3f09ca5ae9eead89e766243b7a670c66f4ec5911"),
    PDBMetadata("7BV2", "SARS-CoV-2 RNA Polymerase", "Viral Replication Target", 687.7, "7d28912eba0f442e3428837739dce2e39d58ae37090ad383be64ecab68991119"),
    PDBMetadata("7RPZ", "KRAS G12D Mutant", "Oncogenic Driver (MRTX1133)", 314.8, "6dae3273f94ab03890b77a28c5440416da6df9065eae8e69cb19b35a17333dff"),
    PDBMetadata("8AZV", "KRAS Wild-Type (BI-2865)", "Pan-KRAS Non-Covalent Target", 220.9, "7e86931aeef2a806bcc23b6ac02bc72a51da0dc118656ad465ed0a8037f02712"),
)


def compute_sha256(filepath: Path) -> str:
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _download_pdb_verified(meta: PDBMetadata, dest_path: Path) -> int:
    """Download a PDB via SSRF-hardened SafeSanitizer with 5 MB cap, atomic replace, and SHA-256 verification."""
    clean_id = SafeSanitizer.validate_pdb_id(meta.pdb_id)
    url = SafeSanitizer.validate_outbound_url(RCSB_URL_TEMPLATE.format(pdb_id=clean_id))
    resp = SafeSanitizer.safe_http_request(
        "GET",
        url,
        headers={"User-Agent": "BioNeMo-PDB-Fetcher/1.0"},
        timeout=15.0,
        stream=True,
    )
    try:
        if resp.status_code != 200:
            raise RuntimeError(f"RCSB returned HTTP {resp.status_code} for {clean_id}")
        hasher = hashlib.sha256()
        total_read = 0
        fd, tmp_name = tempfile.mkstemp(prefix=f".{clean_id}_", suffix=".pdb.tmp", dir=str(dest_path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total_read += len(chunk)
                    if total_read > MAX_PDB_BYTES:
                        raise ValueError(f"PDB payload for {clean_id} exceeds {MAX_PDB_BYTES} byte limit.")
                    hasher.update(chunk)
                    f.write(chunk)
            actual_sha = hasher.hexdigest()
            if actual_sha != meta.expected_sha256:
                raise ValueError(
                    f"SHA-256 mismatch for {clean_id}: expected {meta.expected_sha256[:12]}, got {actual_sha[:12]}"
                )
            os.replace(tmp_path, dest_path)
        except Exception:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
            raise
        return total_read
    finally:
        with contextlib.suppress(Exception):
            resp.close()


def audit_pdbs(download_missing: bool = False) -> int:
    """Verify presence and SHA-256 integrity of all required PDB structures."""
    DATA_PDBS_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 80)
    print(f"PDB DATASET FOOTPRINT AUDIT | Directory: {DATA_PDBS_DIR}")
    print("=" * 80)
    print(f"{'PDB ID':<8} {'Target Name':<28} {'Size (KB)':<12} {'Status':<10} {'SHA-256 (Prefix)':<16}")
    print("-" * 80)

    total_bytes = 0
    missing_count = 0

    for meta in ACTIVE_PDBS:
        pdb_path = DATA_PDBS_DIR / f"{meta.pdb_id}.pdb"
        if pdb_path.is_file():
            size_bytes = pdb_path.stat().st_size
            total_bytes += size_bytes
            sha_hex = compute_sha256(pdb_path)
            if sha_hex != meta.expected_sha256:
                print(f"{meta.pdb_id:<8} {meta.target_name:<28} {size_bytes / 1024:>9.1f} KB  MISMATCH   {sha_hex[:12]:<16}")
                missing_count += 1
            else:
                print(f"{meta.pdb_id:<8} {meta.target_name:<28} {size_bytes / 1024:>9.1f} KB  PRESENT    {sha_hex[:12]:<16}")
        else:
            if download_missing:
                print(f"{meta.pdb_id:<8} {meta.target_name:<28} {'MISSING':>9}     DOWNLOADING...", end="\r")
                try:
                    clean_id = SafeSanitizer.validate_pdb_id(meta.pdb_id)
                    safe_path = SafeSanitizer.validate_safe_path(f"{clean_id}.pdb", DATA_PDBS_DIR)
                    size_bytes = _download_pdb_verified(meta, safe_path)
                    total_bytes += size_bytes
                    print(f"{meta.pdb_id:<8} {meta.target_name:<28} {size_bytes / 1024:>9.1f} KB  FETCHED    {meta.expected_sha256[:12]:<16}")
                except Exception as exc:
                    print(f"{meta.pdb_id:<8} {meta.target_name:<28} {'FAILED':>9}     ERROR      {exc}")
                    missing_count += 1
            else:
                print(f"{meta.pdb_id:<8} {meta.target_name:<28} {'MISSING':>9}     NOT FOUND  —")
                missing_count += 1

    print("-" * 80)
    print(f"Total Dataset Footprint: {total_bytes / (1024 * 1024):.2f} MB across {len(ACTIVE_PDBS) - missing_count}/{len(ACTIVE_PDBS)} PDBs.")
    print("=" * 80)
    return 0 if missing_count == 0 else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit and download reference PDB structures.")
    parser.add_argument("--fetch", action="store_true", help="Download missing PDB files from RCSB.")
    args = parser.parse_args()
    code = audit_pdbs(download_missing=args.fetch)
    sys.exit(code)


if __name__ == "__main__":
    main()
