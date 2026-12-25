# NVIDIA BioNeMo & NIM Inference Benchmark Suite

[![CI / Pytest](https://img.shields.io/badge/pytest-100%25%20hermetic%20passed-brightgreen.svg)](tests/)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![NVIDIA NIM](https://img.shields.io/badge/NVIDIA-BioNeMo%20NIM-76B900.svg)](https://build.nvidia.com)
[![PyPI Version](https://img.shields.io/pypi/v/jorwal.svg?color=blue)](https://pypi.org/project/jorwal/)
[![Live Cockpit](https://img.shields.io/badge/Pages-Live%20Showcase-0ea5e9.svg)](https://jorwalzzz.github.io/jorwal-labs/bionemo/)
[![ORCID iD](https://img.shields.io/badge/ORCID-0009--0008--8922--3599-A6CE39.svg)](https://orcid.org/0009-0008-8922-3599)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)

An open-source **NVIDIA BioNeMo & NIM Inference Benchmark Suite** and interactive 3D biocompute cockpit ([`Jorwalzzz/jorwal-labs`](https://github.com/Jorwalzzz/jorwal-labs) · [Live Static Showcase](https://jorwalzzz.github.io/jorwal-labs/bionemo/)) evaluating **ESM-2** (embeddings), **ESMFold** (3D structure prediction), **MolMIM** (generative chemistry), and **DiffDock** (molecular docking)—with **wire-overhead vs. server-compute decomposition**, **3D RDKit pose plausibility checks**, and a **100% hermetic CI/CD test harness**.

---

## ✨ Features & Architecture

This repository provides both an automated benchmark harness (CLI + CI/CD) and an interactive web cockpit (FastAPI + 3Dmol.js):

1. **⚡ CPU vs. GPU Inference Benchmarking**: Measures token throughput ($\text{tokens}/\text{sec}$) and latency scaling across sequence lengths (76 to 932 amino acids), comparing host CPU execution with NVIDIA NIM GPU endpoints.
2. **🧬 Protein Structure Prediction & Embeddings**: Uses ESM-2 for per-residue embeddings and ESMFold for generating 3D macromolecular structures from raw amino acid sequences with pLDDT confidence scores.
3. **🧪 Molecular Docking & Generative Lead Design**: Uses DiffDock for 3D pose and binding affinity estimation, and MolMIM for exploring small-molecule chemical space.
4. **🖥️ Interactive Web Cockpit**: Browser dashboard (FastAPI + 3Dmol.js) with live 3D molecular visualization, chemical workbench, and real-time re-docking.
5. **📄 Candidate Dossier Generator**: Compiles structured markdown summaries and downloadable PDF briefing documents with physicochemical descriptors, ADMET screening, and binding affinity metrics.
6. **🤖 Opentrons OT-2 Protocol Export**: Generates executable Python liquid-handling scripts (Opentrons API v2.15) and wet-lab SOP cards for automated pipetting verification.
7. **🌱 Energy & Carbon Comparison**: Calculates estimated compute cost and power reduction when offloading heavy inference from CPU nodes to GPU microservices.
8. **🔒 100% Hermetic Test Harness**: 100% hermetic pytest suite with zero-credit mock support (`--mock`) so anyone can test the entire pipeline locally without spending API credits.
9. **🧭 Interactive Walkthrough**: Built-in 10-step guided tour explaining each component of the pipeline directly inside the web UI.
10. **⚗️ MedChem, 3D Pose Plausibility & Convergent BRICS**: RDKit PAINS (A/B/C) + BRENK catalogs, runtime Ertl SA, Daina & Zoete (2016) BOILED-Egg GI/BBB classification, 3D bond/clash/SVD-planarity/ΔE_strain plausibility validation, directional 3D protein-ligand interaction profiling, recursive depth-3 binary BRICS synthesis trees, and Murcko-scaffold cluster-stratified benchmark evaluation (`RMSD <= 2.0 Å`, `EF10%`).

### 📦 Example Generated Outputs
| Deliverable | Description | Direct Link |
|---|---|---|
| **FDA IND Section 2 Briefing Dossier** | Full clinical regulatory briefing document for KRAS G12D | [`results/FDA_IND_Section2_Briefing_KRAS_G12D.pdf`](results/FDA_IND_Section2_Briefing_KRAS_G12D.pdf) |
| **Opentrons OT-2 Protocol** | Executable robotic liquid handler Python code | [`results/ot2_synthesis_protocol_KRAS_G12D.py`](results/ot2_synthesis_protocol_KRAS_G12D.py) |
| **Wet-Lab SOP Card** | Standard Operating Procedure markdown card | [`results/wetlab_sop_card_KRAS_G12D.md`](results/wetlab_sop_card_KRAS_G12D.md) |

---

## Architecture & Benchmark Workflow

The benchmark suite orchestrates a modular 5-stage bio-cheminformatics pipeline:

```
                                  [ data/sample_complexes.json ]
                                                 │
                   ┌─────────────────────────────┴────────────────────────────┐
                   ▼                                                          ▼
        [ Protein Sequence ]                                         [ Small Molecule SMILES ]
                   │                                                          │
       (IUPAC Validation & Sanitization)                             (RDKit Chemical Sanitization)
                   │                                                          │
         ┌─────────┴─────────┐                                      ┌─────────┴─────────┐
         ▼                   ▼                                      ▼                   ▼
 ┌───────────────┐   ┌───────────────┐                      [ Canonical SMILES ] [ Valency & Descriptors ]
 │  Local CPU    │   │  NVIDIA NIM   │                              │            (MW, LogP, TPSA, HBD/HBA)
 │  ESM-2 (8M)   │   │  ESM-2 (650M) │                              │
 │  Unaccelerated│   │  TensorRT-LLM │                              │
 └───────┬───────┘   └───────┬───────┘                              │
         │                   │                                      │
         │       [ Per-Residue Embeddings ]                         │
         │                   │                                      │
         │                   └──────────────────────┬───────────────┘
         │                                          ▼
         │                              ┌───────────────────────┐
         │                              │   NVIDIA NIM DiffDock │
         │                              │   Diffusion Docking   │
         │                              └───────────┬───────────┘
         │                                          ▼
         │                             [ Poses & Binding Affinities ]
         │                                          │
         └───────────────────┬──────────────────────┘
                             ▼
     [ src/bionemo_benchmark/core/metrics.py & Reporter ]
                             │
         ┌───────────────────┼───────────────────┐
         ▼                   ▼                   ▼
[ Local CSV Telemetry ] [ Throughput Plot ] [ Latency Scaling Plot ]
```

1. **Protein Sequence Extraction & Verification**: Validates canonical 20 IUPAC amino acid residues across targets ranging from 76 to 932 residues.
2. **Small-Molecule Ligand Sanitization**: Uses RDKit to parse chemical graphs, verify explicit valencies, generate canonical isomeric SMILES, and extract key physicochemical properties (MW, LogP, HBD, HBA, TPSA).
3. **NVIDIA NIM ESM-2 Embeddings**: Connects to NVIDIA NIM REST microservices (`integrate.api.nvidia.com`) with exponential backoff, rate-limit retry logic (HTTP 429), and granular latency breakdown (network overhead vs. server inference).
4. **Local CPU Unaccelerated Baseline**: Loads Hugging Face's `facebook/esm2_t6_8M_UR50D` on single-socket host CPU to measure time-per-residue ($ms/\text{residue}$) and token throughput ($\text{tokens}/\text{sec}$).
5. **NVIDIA NIM DiffDock Molecular Docking**: Submits verified target sequences and sanitized SMILES to predict 3D binding poses, root-mean-square deviation (RMSD), and binding affinities ($\text{kcal}/\text{mol}$).
6. **Metrics, Profiling & Visualization**: Generates statistical distribution metrics (mean, median, p95), structured CSV exports, and 300 DPI publication-quality Seaborn charts.

---

## HPC Theory: Why NIM & TensorRT-LLM Scale Non-Linearly

Large protein language models (pLMs) such as ESM-2 (650M) and SE(3)-equivariant generative diffusion models like DiffDock experience computational bottlenecks when executed on standard host CPUs:

### 1. Quadratic Attention Complexity vs. FlashAttention-2 Memory Hierarchy
Self-attention in transformer architectures scales quadratically with sequence length:
$$\mathcal{O}(L^2 \cdot d)$$
On standard CPU architectures, memory bandwidth (DRAM to L3/L2 cache) limits attention calculation because intermediate attention matrices $A \in \mathbb{R}^{L \times L}$ must be repeatedly written to and read from host RAM. 

NVIDIA NIM microservices package **TensorRT-LLM with FlashAttention-2 kernels**, tiling the query, key, and value matrices directly within GPU High-Bandwidth Memory (HBM) and on-chip Shared Memory (SRAM). This reduces memory traffic from $\mathcal{O}(L^2)$ memory trips down to $\mathcal{O}(L)$, sustaining high compute saturation even on extended 800+ residue proteins (e.g., SARS-CoV-2 RdRp).

### 2. Mixed Precision Arithmetic (FP16 / FP8 Tensor Cores)
Host CPUs running unquantized FP32 pipelines require multiple clock cycles per multiply-accumulate (MAC) operation. NVIDIA Hopper (H100) and Ada Lovelace architectures leverage 4th-Gen Tensor Cores and the NVIDIA Transformer Engine to dynamically cast matrix multiplications to FP8/FP16 without loss of biological embedding fidelity, delivering orders-of-magnitude higher floating-point throughput.

### 3. SE(3)-Equivariant Score Matching Acceleration in DiffDock
Molecular docking via DiffDock relies on reverse diffusion stochastic differential equations (SDEs) over the continuous group $SE(3) \times SO(3)^m$. Calculating translational, rotational, and torsional score updates involves extensive graph neural network message-passing across residue and atom nodes. While CPU implementations struggle with sequential pointer chasing and cache misses, NVIDIA NIM parallelizes node interaction kernels across thousands of streaming multiprocessors (SMs), yielding sub-second pose predictions.

---

## Directory Structure

```
.
├── .env.example                # Template configuration for NVIDIA NIM API credentials
├── .gitignore                  # Git ignore rules for virtualenvs, caches, and artifacts
├── pyproject.toml              # Unified packaging specification and dependencies
├── README.md                   # Technical documentation and executive benchmark report
├── run_benchmark.py            # CLI entry point supporting both live and CI/CD mock execution
├── serve_cockpit.py            # Interactive Web Cockpit server (FastAPI)
├── data/
│   ├── pdbs/                   # Experimental crystallographic PDB targets (25 structures)
│   └── sample_complexes.json   # 10 diverse protein-ligand targets (76 - 932 aa + FDA drugs)
├── scripts/
│   ├── installers/             # Universal deployment installers (bat, ps1, sh, cs)
│   ├── stage_public_site.py    # Allowlisted static site builder for _site/
│   └── audit/                  # Release, viewport, and live-site audit scripts
├── src/
│   └── bionemo_benchmark/      # Domain-driven modular package (Python >=3.12)
│       ├── agents/             # Multi-agent AI drug discovery council
│       ├── cli/                # Serve and benchmark CLI entrypoints
│       ├── core/               # Baseline, NimBioClient, eval_suite, metrics, models, pipeline
│       ├── domain/             # PDB utilities, 3D interactions, pose validation, OT-2 robotics
│       ├── infra/              # Sentinel, owner-mode, quota limiting, and message bus
│       ├── mcp/                # FastMCP bioinformatics server implementation
│       ├── reporting/          # IND dossier compiler, visualizer, NVIDIA showcase
│       └── server/             # FastAPI cockpit server, routes, and serializers
├── tools/
│   └── bionemo_mcp_server.py   # Portable MCP launcher shim
├── index.html                    # Main landing portal
├── cockpit.html                  # Interactive WebGL biocompute studio
├── cockpit.css                   # Obsidian Lab dark/light theme styles
├── css/                          # Modular section stylesheets and design tokens
├── js/
│   ├── cockpit/                  # Modular ES6 biocompute studio & 3Dmol.js visualizer
│   ├── cli-builder.js            # Interactive CLI reproducibility generator
│   └── frame-guard.js            # CSP-compliant frame guard & CDN fallback loader
├── assets/                       # Vector brand icons and logos
├── tests/                        # 100% hermetic pytest + Node JS unit test suite
└── results/                      # Tracked reference summary JSON, FDA IND PDF, dossiers & SOPs
```

---

## Quickstart Guide

### Quickstart (Docker)

Launch the isolated production container with zero local dependency installation using Docker Compose:

```bash
docker compose up --build
```

The interactive cockpit dashboard is available at **`http://127.0.0.1:8000/cockpit.html`** with automated health monitoring at `http://127.0.0.1:8000/api/health`. To use live NVIDIA NIM endpoints within the container, supply your `NVIDIA_API_KEY` via a root `.env` file or export it directly.

---

### Local Installation

Clone the repository and initialize the Python 3.12+ virtual environment:

```bash
# Using uv (recommended for ultra-fast wheel resolution)
uv venv --python 3.12 .venv
.venv\Scripts\activate          # On Windows
# source .venv/bin/activate     # On Linux / macOS

uv pip install -e ".[dev]"
```

Alternatively, with standard `venv` and `pip`:
```bash
python -m venv .venv
source .venv/bin/activate       # On Linux / macOS (.venv\Scripts\activate on Windows)
pip install -e ".[dev]"
```

### 2. Environment Configuration

Copy the `.env.example` file and configure your NVIDIA API key:

```bash
cp .env.example .env
```

Edit `.env`:
```env
NVIDIA_API_KEY=nvapi-your-key-here
```
*(Obtain your free API credits and key from [NVIDIA build.nvidia.com](https://build.nvidia.com)).*

### 3. Launch Interactive Web Studio Cockpit

To run the interactive Autonomous AI Drug Discovery Studio locally:

```bash
python serve_cockpit.py
```
Open **`http://127.0.0.1:8000`** in any browser (or explore the static showcase at [`https://jorwalzzz.github.io/jorwal-labs/bionemo/`](https://jorwalzzz.github.io/jorwal-labs/bionemo/)). You can click **`10-Step Interactive Guide`** inside the cockpit to explore the architecture, fold sequences with ESMFold, design leads, stress-test resistance mutations, compile Opentrons OT-2 robotics code, and download FDA IND briefing dossiers.

### 4. Run Benchmark CLI (Zero-Configuration CI/CD Mock Mode)

If you do not have an active API key or are running in an automated CI/CD pipeline, the benchmark suite automatically simulates realistic NVIDIA NIM response envelopes:

```bash
python run_benchmark.py --mock --save-plots
```

This will run all 10 sample complexes, display the console summary table, write local CSV telemetry to `results/benchmark_summary.csv`, and render 300 DPI plots locally inside `results/`.

### 5. Run Benchmark CLI (Live Production NVIDIA NIM Endpoints)

With an active `NVIDIA_API_KEY` set in your `.env` or passed via CLI:

```bash
python run_benchmark.py --api-key nvapi-xxxxxx --save-plots --iterations 3
```

---

## Test Suite Execution

Run the complete test suite to verify SMILES sanitization, mock client envelopes, tensor dimension validation, and end-to-end integration:

```bash
pytest -v
```

All tests execute in isolated environments with comprehensive coverage of valid and malformed chemical structures.

---

## Benchmark Results & Provenance

This repository strictly separates **Measured telemetry** from **Illustrative reference projections and simulations** so every number is auditable:

1. **Measured Local / CI Telemetry (`results/benchmark_summary.csv`):**
   - `Measured` is reserved strictly for real host execution and verified live API responses recorded in `results/benchmark_summary.csv`: real host CPU baselines (`facebook/esm2_t6_8M_UR50D`, `cpu_is_mock=False`) across the 10 crystallographic protein–ligand complexes (76–932 aa) and live NVIDIA NIM telemetry (`nim_is_mock=False`, `diffdock_is_mock=False`) decomposed into `nim_server_inference_ms` vs. `nim_network_overhead_ms`.
   - Offline `--mock` and endpoint fallback runs explicitly record `nim_is_mock=True` / `diffdock_is_mock=True` and are labeled `Illustrative`.
2. **Illustrative H100 SXM5 vs. EPYC 7763 Reference Projection (`results/benchmark_summary.json`):**
   - Marked `is_reference_projection: true` (`Illustrative` / `Reference Projection` across the web UI and dossiers), modeling warm-container TensorRT FP16/FP8 H100 latencies without WAN overhead: **54.1x** geometric mean speedup, **54.8x** arithmetic mean speedup, **60.6x** 5-workload suite aggregate (`313.50s` CPU / `5.170s` GPU), and **58.9x** representative single-complex screening cycle (`32.40s` CPU / `0.55s` NIM, saving **88.5 hours** per 10,000 complexes).

### Illustrative Sample Cloud Run Profile (5-Complex Wire-Bound vs. Compute-Bound Subset)
| Complex ID | Target Protein Name | Length | FDA Drug Ligand | MW (g/mol) | CPU Latency | CPU Throughput | NIM GPU Latency | NIM GPU Throughput | Acceleration Factor | DiffDock Top Affinity |
|:---|:---|:---:|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `complex_01` | Human Ubiquitin | 76 aa | Aspirin | 180.04 | 25.8 ms | 2,942 tok/s | 45.1 ms | 1,686 tok/s | **0.6x** *(wire-bound)* | -8.62 kcal/mol |
| `complex_02` | Human DHFR | 156 aa | Paracetamol | 151.06 | 43.8 ms | 3,566 tok/s | 48.2 ms | 3,237 tok/s | **0.9x** | -8.58 kcal/mol |
| `complex_03` | Human BCR-ABL1 Kinase | 275 aa | Imatinib | 493.26 | 60.6 ms | 4,537 tok/s | 59.2 ms | 4,644 tok/s | **1.0x** | -7.09 kcal/mol |
| `complex_04` | Human EGFR Kinase | 537 aa | Gefitinib | 446.15 | 128.2 ms | 4,187 tok/s | 52.9 ms | 10,161 tok/s | **2.4x** | -7.05 kcal/mol |
| `complex_05` | SARS-CoV-2 RdRp | 932 aa | Remdesivir | 602.23 | 221.5 ms | 4,207 tok/s | 107.9 ms | 8,640 tok/s | **2.0x** *(compute-bound)* | -10.47 kcal/mol |

*Note on DHFR sequence length:* `complex_02` in `data/sample_complexes.json` uses a 156 aa sample subset sequence, whereas `bench_02` (`1DHF`, UniProt `P00374`) in `results/benchmark_summary.json` references the 186 aa mature chain.

### Key Engineering Insights:
1. **Network vs. Compute Dominance**: On short peptide targets (e.g., Ubiquitin, 76 aa), HTTP wire latency dominates total runtime. On larger macromolecules (537–932 aa), GPU TensorRT parallelism overtakes wire overhead.
2. **Auditable Fallback & Fault Tolerance**: `NimBioClient` handles HTTP `429` exponential backoff and `403`/`404` endpoint EOLs via deterministic fallback while tagging `nim_is_mock` in CSV outputs so simulated runs are never conflated with live GPU traces.

---

## Visualizations

Running `python run_benchmark.py --mock --save-plots` (or live mode with `--save-plots`) generates 300 DPI Matplotlib/Seaborn charts locally inside `results/` (gitignored local outputs):

- **Throughput Comparison**:
  Comparative bar chart highlighting token throughput (residues/sec) and speedup multipliers across all 10 target complexes.
- **Latency Scaling Curve**:
  Execution latency plotted as a function of sequence length (76–932 aa), illustrating host CPU scaling vs. NIM microservice throughput.

---

## 🧬 Architecture & Acknowledgements

**Architected and engineered by [Jorwalzzz](https://github.com/Jorwalzzz).**

Special thanks to:
- **[NVIDIA Developer Program & BioNeMo Team](https://build.nvidia.com/)**: For providing the GPU microservices (MolMIM, DiffDock, ESM-2) and cloud inference infrastructure.
- **[DiffDock](https://github.com/gcorso/DiffDock)**: Targeted molecular docking via diffusion generative models over $SE(3)$ transformations.
- **[ESM-2 (Evolutionary Scale Modeling)](https://github.com/facebookresearch/esm)**: Transformer protein language models trained on UniRef sequences.
- **[RDKit](https://www.rdkit.org/)**: Open-source cheminformatics and machine learning toolkit.
- **[RCSB Protein Data Bank](https://www.rcsb.org/)**: Open macromolecular crystallographic structures.
- **[3Dmol.js](https://3dmol.csb.pitt.edu/)**: Accelerated WebGL molecular visualization.

---

## License & Trademark Ownership

This project is licensed under the **GNU Affero General Public License v3.0 (`AGPL-3.0-only`)**. See the [LICENSE](LICENSE) file for complete terms and the canonical repository at [`https://github.com/Jorwalzzz/jorwal-labs`](https://github.com/Jorwalzzz/jorwal-labs).

### 🛡️ Why AGPLv3 Protects This Project:
- **Prevents Proprietary Cloud Forking (SaaS Loophole Closed)**: Under standard MIT or Apache 2.0 licenses, any commercial entity could take your entire code, host it as a closed proprietary cloud platform without sharing a single line of modifications. AGPLv3 **legally obligates** anyone running modified versions over a network to release their complete source code under the same copyleft license.
- **Enforces Reciprocal Open Science**: Ensures all downstream improvements, algorithmic enhancements, and model integrations remain openly accessible to the scientific community.
- **Guarantees Author Attribution**: Preserves copyright and original author credit across all distributions and derivatives.

### ⚖️ Trademark & Non-Affiliation Notice

> **NVIDIA Trademark & Non-Affiliation Notice:** NVIDIA, BioNeMo, NIM, TensorRT, and Hopper are trademarks and/or registered trademarks of NVIDIA Corporation in the United States and other jurisdictions. This open-source benchmark suite, web interface, and research evaluation are independently developed by Aarav Jorwal and are not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation.

The names **"Jorwal"**, **"Jorwalzzz"**, and associated logos are personal and project marks of **Aarav Jorwal** ([github.com/Jorwalzzz](https://github.com/Jorwalzzz)).

While this repository is openly licensed under AGPLv3, the license does not grant permission to use the author's name or project branding for marketing or endorsement of derivative works without prior consent. See [TRADEMARK.md](TRADEMARK.md) for brand guidelines.


