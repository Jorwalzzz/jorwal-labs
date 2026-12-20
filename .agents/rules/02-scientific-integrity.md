---
trigger: always_on
description: Scientific integrity, epistemic tagging (Measured vs. Illustrative), dynamic mathematical metric derivations, AGPLv3 licensing, and NVIDIA non-affiliation disclaimers.
---

# Scientific Integrity, Parity & Regulatory Compliance

## 1. Epistemic Tagging & Visual Separation
- **Measured (Empirical Telemetry):**
  - Reserved strictly for real local/CI execution telemetry recorded in `results/benchmark_summary.csv` (`cpu_is_mock=False` for host CPU measurements, or `nim_is_mock=False` / `diffdock_is_mock=False` for live NVIDIA NIM API responses).
  - Styling requirement: Solid green signal badges (`#76F5A2` dark / `#059669` light-mode WCAG `>=4.5:1`, `background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.3)`).
- **Illustrative (Reference Projection / Simulated Outputs):**
  - Applies to all H100 80GB SXM5 / AMD EPYC 7763 reference projection metrics in `results/benchmark_summary.json` (`is_reference_projection: true`), projected campaign savings, demo calculations, simulated token streams, deterministic fallbacks, and synthetic 3D backbone coordinates.
  - Styling requirement: Dashed ember/amber badge (`#FF8A4C` dark / `#B45309` light-mode WCAG `>=4.5:1`, `background: rgba(255, 138, 76, 0.15); border: 1px dashed rgba(255, 138, 76, 0.5)`).
- **Rule of Truth:** Never label a simulated, interpolated, or reference-projected metric as "Measured" or "Empirical".

## 2. Dynamic Metric Derivation & Scientific Parity
- **Single Source of Truth:** All headline statistics, speedups, latencies, and savings in the UI and dossiers must derive directly from `results/benchmark_summary.json` (`Illustrative` / `Reference Projection`). Never hard-code conflicting numbers in HTML, documentation, or marketing copy.
- **Mathematical Formulations (Reference Projection):**
  - **Geometric Mean Speedup (5-Workload Suite):**
    $$\text{GeoMean} = \left(\prod_{i=1}^{n} S_i\right)^{\frac{1}{n}} = \exp\left(\frac{1}{n}\sum_{i=1}^{n} \ln(S_i)\right) = \mathbf{54.1\text{x}}$$
  - **Arithmetic Mean Speedup (5-Workload Suite):**
    $$\text{Mean} = \frac{1}{n}\sum_{i=1}^{n} S_i = \mathbf{54.8\text{x}}$$
  - **5-Workload Aggregate Compute Reduction Ratio (`totals` in `benchmark_summary.json`):**
    $$\text{Aggregate Ratio} = \frac{\sum t_{\text{CPU}}}{\sum t_{\text{GPU}}} = \frac{313.50\text{s}}{5.170\text{s}} \approx \mathbf{60.6\text{x}}$$
  - **Representative Single-Complex Screening Cycle Speedup (`headline_metric` in `benchmark_summary.json`):**
    $$\text{Cycle Speedup} = \frac{t_{\text{CPU,cycle}}}{t_{\text{NIM,cycle}}} = \frac{32.40\text{s}}{0.55\text{s}} \approx \mathbf{58.9\text{x}}$$
  - **End-to-End Cycle Time Saved (per 10,000 complexes, Representative Cycle):**
    $$\Delta T_{10\text{k}} = \frac{(t_{\text{CPU,cycle}} - t_{\text{NIM,cycle}}) \times 10{,}000}{3600} = \frac{(32.40\text{s} - 0.55\text{s}) \times 10{,}000}{3600} = 88.47 \approx \mathbf{88.5}\text{ hours}$$
    (CPU wall time: `90.0 hours`; H100 NIM wall time: `91.7 minutes` / `1.53 hours`).
- **Audit Verification:** `scripts/audit/audit_release.py` enforces mathematical parity across `index.html`, `cockpit.html`, and `results/benchmark_summary.json`. Any divergence constitutes a blocking release failure.

## 3. Legal Attribution, Licensing & Trademark Compliance
- **AGPLv3 License Preservation:**
  - The repository and web cockpit are licensed under the GNU Affero General Public License v3.0 (`AGPL-3.0-only`).
  - The license reference and source repository link (`https://github.com/Jorwalzzz/jorwal-labs`) must remain visible in all public web footers, CLI help strings, and exported dossiers.
- **Hermetic Test Suite Status:**
  - Preserve the hermetic test badge across headers and badges, matching 100% of the collected hermetic pytest suite passing (without stale hardcoded counts).
- **Mandatory NVIDIA Non-Affiliation Disclaimer:**
  - The complete legal notice must appear prominently on all public entrypoints (`index.html`, `cockpit.html`, `README.md`, exported reports):
  > **NVIDIA Trademark & Non-Affiliation Notice:** NVIDIA, BioNeMo, NIM, TensorRT, and Hopper are trademarks and/or registered trademarks of NVIDIA Corporation in the United States and other jurisdictions. This open-source benchmark suite, web interface, and research evaluation are independently developed by Aarav Jorwal and are not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation.
