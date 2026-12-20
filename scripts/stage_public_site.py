#!/usr/bin/env python3
"""Stage the allowlisted static public site into `_site/` for GitHub Pages and Cloudflare Workers."""

from __future__ import annotations

import fnmatch
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = REPO_ROOT / "_site"
BIONEMO_DIR = SITE_DIR / "bionemo"

ROOT_ALLOWLIST_FILES: tuple[str, ...] = (
    "index.html",
    "cockpit.html",
    "app.min.css",
    "cockpit.css",
)

ALLOWLIST_DIRS: tuple[str, ...] = (
    "assets",
    "css",
    "js",
    "vendor",
)

DATA_ALLOWLIST_FILES: tuple[str, ...] = (
    "data/sample_complexes.json",
    "data/screened_candidates_summary.csv",
)

PUBLIC_RESULTS_ALLOWLIST: tuple[str, ...] = (
    "results/benchmark_summary.json",
    "results/CANDIDATE_SELECTION_DOSSIER.md",
    "results/FDA_IND_Section2_Briefing_KRAS_G12D.pdf",
    "results/ot2_synthesis_protocol_KRAS_G12D.py",
    "results/wetlab_sop_card_KRAS_G12D.md",
    "results/top_leads_docked.sdf",
    "results/assets/brand_logo.svg",
    "results/assets/brand_logo_prism.svg",
)

FORBIDDEN_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".github",
        ".venv",
        "venv",
        "src",
        "tests",
        "scripts",
        "tools",
        "scratch",
        "__pycache__",
        "node_modules",
        "runs",
    }
)

FORBIDDEN_FILE_PATTERNS: tuple[str, ...] = (
    "blueprint.yaml",
    "benchmark_summary.csv",
    ".env*",
    ".dev.vars*",
    ".auth_secret",
    ".trial_secret",
    ".owner_boot_token",
    "*_auth.json",
    "*_ledger.json",
    "feedback_submissions.json",
    "*.db",
    "*.db-wal",
    "*.db-shm",
    "*.sqlite*",
    "Dockerfile*",
    "docker-compose.yml",
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    ".gitignore",
    ".dockerignore",
    ".assetsignore",
    ".antigravityignore",
    ".zenodo.json",
    "Thumbs.db",
    ".DS_Store",
)

ROOT_REDIRECT_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Jorwal Labs</title>
  <meta http-equiv="refresh" content="0; url=./bionemo/">
  <style>
    body {
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background: #05070A;
      color: #F4F7FA;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    }
    main { text-align: center; padding: 2rem; }
    a {
      color: #76F5A2;
      text-decoration: none;
      font-weight: 600;
    }
    a:hover { text-decoration: underline; }
  </style>
</head>
<body>
  <main>
    <h1>Jorwal Labs</h1>
    <p>Redirecting to <a href="./bionemo/">BioNeMo NIM Benchmark Studio</a>…</p>
  </main>
</body>
</html>
"""


def _copy_file_checked(src: Path, dst: Path) -> None:
    if not src.is_file():
        raise FileNotFoundError(f"Required allowlisted file missing: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _copy_dir_clean(src_dir: Path, dst_dir: Path) -> int:
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Required allowlisted directory missing: {src_dir}")
    copied = 0
    for item in sorted(src_dir.rglob("*")):
        rel = item.relative_to(src_dir)
        if any(part.startswith(".") or part in FORBIDDEN_DIR_NAMES for part in rel.parts):
            continue
        if item.is_dir():
            continue
        if any(fnmatch.fnmatch(item.name, pat) for pat in FORBIDDEN_FILE_PATTERNS):
            continue
        target = dst_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied += 1
    return copied


def verify_staged_site(site_dir: Path) -> list[str]:
    """Scan `_site/` and return any violation descriptions; empty list means clean."""
    violations: list[str] = []
    if not site_dir.is_dir():
        return [f"Staged site directory missing: {site_dir}"]

    nojekyll = site_dir / ".nojekyll"
    root_index = site_dir / "index.html"
    bionemo_dir = site_dir / "bionemo"
    if not nojekyll.is_file():
        violations.append("Missing _site/.nojekyll")
    if not root_index.is_file():
        violations.append("Missing _site/index.html")
    if not bionemo_dir.is_dir():
        violations.append("Missing _site/bionemo/")
        return violations

    allowed_data_rels = set(DATA_ALLOWLIST_FILES)
    allowed_result_rels = set(PUBLIC_RESULTS_ALLOWLIST)

    for entry in sorted(site_dir.rglob("*")):
        rel_site = entry.relative_to(site_dir)
        rel_posix = rel_site.as_posix()

        # Check dotfiles/dotdirs anywhere except exact `_site/.nojekyll`
        if any(part.startswith(".") for part in rel_site.parts) and rel_posix != ".nojekyll":
            violations.append(f"Forbidden dotfile or dotdir staged: {rel_posix}")
            continue

        if any(part in FORBIDDEN_DIR_NAMES for part in rel_site.parts):
            violations.append(f"Forbidden directory staged: {rel_posix}")
            continue

        if entry.is_dir():
            continue

        if any(fnmatch.fnmatch(entry.name, pat) for pat in FORBIDDEN_FILE_PATTERNS):
            violations.append(f"Forbidden file pattern staged: {rel_posix}")
            continue

        if rel_site.parts[0] == "bionemo":
            rel_bionemo = Path(*rel_site.parts[1:]).as_posix()
            if rel_bionemo.startswith("data/"):
                is_pdb = (
                    rel_bionemo.startswith("data/pdbs/")
                    and rel_bionemo.endswith(".pdb")
                    and len(Path(rel_bionemo).parts) == 3
                )
                if rel_bionemo not in allowed_data_rels and not is_pdb:
                    violations.append(f"Unallowlisted data file staged: {rel_posix}")
            elif rel_bionemo.startswith("results/") and rel_bionemo not in allowed_result_rels:
                violations.append(f"Unallowlisted results file staged: {rel_posix}")

    for required_file in (*ROOT_ALLOWLIST_FILES, *DATA_ALLOWLIST_FILES, *PUBLIC_RESULTS_ALLOWLIST):
        if not (bionemo_dir / required_file).is_file():
            violations.append(f"Required allowlisted artifact missing from stage: bionemo/{required_file}")

    return violations


def stage_public_site(repo_root: Path = REPO_ROOT, site_dir: Path = SITE_DIR) -> int:
    """Rebuild `_site/` from the explicit public allowlist and verify post-conditions."""
    if site_dir.exists():
        shutil.rmtree(site_dir)

    bionemo_dir = site_dir / "bionemo"
    bionemo_dir.mkdir(parents=True, exist_ok=True)

    (site_dir / ".nojekyll").write_text("", encoding="utf-8")
    (site_dir / "index.html").write_text(ROOT_REDIRECT_HTML, encoding="utf-8")

    total_files = 2

    for rel_file in ROOT_ALLOWLIST_FILES:
        _copy_file_checked(repo_root / rel_file, bionemo_dir / rel_file)
        total_files += 1

    for rel_dir in ALLOWLIST_DIRS:
        total_files += _copy_dir_clean(repo_root / rel_dir, bionemo_dir / rel_dir)

    for rel_file in DATA_ALLOWLIST_FILES:
        _copy_file_checked(repo_root / rel_file, bionemo_dir / rel_file)
        total_files += 1

    pdb_src_dir = repo_root / "data" / "pdbs"
    if not pdb_src_dir.is_dir():
        raise FileNotFoundError(f"Required PDB directory missing: {pdb_src_dir}")
    pdb_files = sorted(p for p in pdb_src_dir.glob("*.pdb") if p.is_file())
    if not pdb_files:
        raise FileNotFoundError(f"No .pdb files found in {pdb_src_dir}")
    for pdb_file in pdb_files:
        _copy_file_checked(pdb_file, bionemo_dir / "data" / "pdbs" / pdb_file.name)
        total_files += 1

    for rel_file in PUBLIC_RESULTS_ALLOWLIST:
        _copy_file_checked(repo_root / rel_file, bionemo_dir / rel_file)
        total_files += 1

    violations = verify_staged_site(site_dir)
    if violations:
        for msg in violations:
            print(f"[STAGE ERROR] {msg}", file=sys.stderr)
        return 1

    print(f"[STAGE OK] Staged {total_files} allowlisted public files into {site_dir}")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    return stage_public_site()


if __name__ == "__main__":
    raise SystemExit(main())
