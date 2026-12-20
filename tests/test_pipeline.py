"""
Unit and Integration Test Suite for BioNeMo & NIM Inference Benchmark.

Tests:
1. RDKit SMILES sanitization and valency validation (valid molecules vs invalid/hypervalent SMILES).
2. NimBioClient mock responses, status codes, and latency profiling.
3. ESM-2 output tensor shape and hidden dimension integrity.
4. DiffDock molecular docking response envelope, pose rankings, and binding affinity values.
5. LocalCPUBaseline latency, throughput, and memory tracking.
6. End-to-end pipeline execution across complex samples.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bionemo_benchmark.core.baseline import BaselineProfileResult, LocalCPUBaseline
from bionemo_benchmark.core.client import DiffDockResponse, ESM2Response, NimBioClient
from bionemo_benchmark.core.pipeline import (
    BenchmarkPipeline,
    ComplexBenchmarkRecord,
)


class TestSmilesSanitization:
    """Tests RDKit small-molecule sanitization and valency checks."""

    def test_valid_fda_smiles(self):
        # Aspirin
        aspirin_smiles = "CC(=O)Oc1ccccc1C(=O)O"
        result = BenchmarkPipeline.sanitize_ligand_smiles(aspirin_smiles)
        assert result.is_valid is True
        assert result.canonical_smiles == "CC(=O)Oc1ccccc1C(=O)O"
        assert result.molecular_formula == "C9H8O4"
        assert (
            result.molecular_weight is not None
            and abs(result.molecular_weight - 180.16) < 0.5
        )
        assert result.error_message is None

    def test_imatinib_smiles(self):
        # Imatinib
        imatinib = "Cc1ccc(NC(=O)c2ccc(CN3CCN(C)CC3)cc2)cc1Nc4nccc(-c5cccnc5)n4"
        result = BenchmarkPipeline.sanitize_ligand_smiles(imatinib)
        assert result.is_valid is True
        assert (
            result.molecular_weight is not None
            and abs(result.molecular_weight - 493.6) < 1.0
        )
        assert result.num_hbd == 2
        assert result.num_hba == 7

    def test_invalid_syntax_smiles(self):
        # Malformed SMILES
        bad_smiles = "C1CC(INVALID)C"
        result = BenchmarkPipeline.sanitize_ligand_smiles(bad_smiles)
        assert result.is_valid is False
        assert result.canonical_smiles == ""
        assert result.error_message is not None

    def test_hypervalent_nitrogen_valency_failure(self):
        # Chemically impossible 6-valent carbon / nitrogen
        hypervalent = "C(=O)(=O)(=O)(=O)C"
        result = BenchmarkPipeline.sanitize_ligand_smiles(hypervalent)
        assert result.is_valid is False
        assert (
            "Explicit valence" in result.error_message
            or "sanitization" in result.error_message.lower()
        )

    def test_empty_smiles_handling(self):
        result = BenchmarkPipeline.sanitize_ligand_smiles("")
        assert result.is_valid is False
        assert "Empty" in result.error_message


class TestSequenceValidation:
    """Tests protein sequence sanitization and IUPAC checking."""

    def test_valid_canonical_sequence(self):
        seq = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
        cleaned = NimBioClient.validate_protein_sequence(seq)
        assert cleaned == seq

    def test_sequence_with_whitespace_and_lowercase(self):
        seq = "  mqifvkt ltgkt \n itleve  "
        cleaned = NimBioClient.validate_protein_sequence(seq)
        assert cleaned == "MQIFVKTLTGKTITLEVE"

    def test_non_canonical_amino_acid_rejected(self):
        bad_seq = "MQIFBZX123"
        with pytest.raises(ValueError, match="invalid non-canonical amino acid"):
            NimBioClient.validate_protein_sequence(bad_seq)

    def test_empty_sequence_rejected(self):
        with pytest.raises(ValueError, match="cannot be empty"):
            NimBioClient.validate_protein_sequence("   ")


class TestNimBioClientMock:
    """Tests NimBioClient mock simulation behavior."""

    @pytest.fixture
    def client(self):
        return NimBioClient(mock=True)

    def test_esm2_mock_envelope(self, client):
        seq = "MQIFVKTLTGKTITLEVE"
        resp: ESM2Response = client.get_esm2_embeddings(seq)
        assert resp.is_mock is True
        assert resp.sequence_length == len(seq)
        assert resp.hidden_dim == 1280
        assert len(resp.embeddings) == len(seq)
        assert len(resp.embeddings[0]) == 1280
        assert resp.latency.total_latency_ms > 0
        assert resp.latency.server_inference_ms > 0
        assert resp.latency.status_code == 200

    def test_diffdock_mock_envelope(self, client):
        seq = "MQIFVKTLTGKTITLEVE"
        smiles = "CC(=O)Oc1ccccc1C(=O)O"
        resp: DiffDockResponse = client.dock_complex(seq, smiles, num_poses=5)
        assert resp.is_mock is True
        assert resp.num_poses == 5
        assert len(resp.poses) == 5
        assert resp.poses[0].rank == 1
        assert resp.top_affinity_kcal_mol < 0.0  # Exothermic binding affinity
        assert resp.latency.total_latency_ms > 0


class TestLocalCPUBaseline:
    """Tests CPU baseline execution and profiling."""

    def test_baseline_execution_mock_or_real(self):
        baseline = LocalCPUBaseline(mock_fallback=True)
        seq = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEG"
        res: BaselineProfileResult = baseline.benchmark_sequence(
            seq, warmup_runs=0, benchmark_runs=1
        )
        assert res.sequence_length == len(seq)
        assert res.total_cpu_latency_ms > 0.0
        assert res.ms_per_residue > 0.0
        assert res.tokens_per_sec > 0.0
        assert len(res.tensor_shape) == 3  # [batch, seq_len, hidden]


class TestBenchmarkPipelineEndToEnd:
    """Tests end-to-end integration across the orchestrator pipeline."""

    def test_evaluate_single_complex(self):
        client = NimBioClient(mock=True)
        baseline = LocalCPUBaseline(mock_fallback=True)
        pipeline = BenchmarkPipeline(nim_client=client, cpu_baseline=baseline)

        sample = {
            "id": "test_01",
            "target_name": "Ubiquitin",
            "uniprot_id": "P62988",
            "residue_count": 25,
            "sequence": "MQIFVKTLTGKTITLEVEPSDTIEN",
            "drug_name": "Aspirin",
            "drug_indication": "Pain relief",
            "smiles": "CC(=O)Oc1ccccc1C(=O)O",
        }

        record: ComplexBenchmarkRecord = pipeline.evaluate_complex(
            sample, benchmark_runs=1
        )
        assert record.complex_id == "test_01"
        assert record.ligand_validation.is_valid is True
        assert record.nim_tokens_per_sec > 0
        assert record.cpu_tokens_per_sec > 0
        assert record.speedup_factor > 0
        assert record.diffdock_poses_count == 5
        assert record.diffdock_top_affinity_kcal_mol < 0.0

        # Validate dictionary serialization
        flat_dict = record.to_dict()
        assert flat_dict["complex_id"] == "test_01"
        assert flat_dict["is_smiles_valid"] is True
        assert "speedup_factor" in flat_dict

    def test_evaluate_single_complex_live_none_affinity_and_num_poses(self, monkeypatch):
        from unittest.mock import MagicMock

        client = NimBioClient(api_key="nvapi-test-key-1234567890", mock=False)
        baseline = LocalCPUBaseline(mock_fallback=True)
        pipeline = BenchmarkPipeline(nim_client=client, cpu_baseline=baseline)

        def fake_request(method: str, url: str, **_kwargs):
            resp = MagicMock()
            resp.status_code = 200
            resp.headers = {"nv-request-id": "live-req-01"}
            resp.content = b"{}"
            if "esm2" in url:
                resp.json.return_value = {
                    "model": "nvidia/esm2-650m",
                    "data": [{"embedding": [[0.1, 0.2]] * 25}],
                }
            else:
                resp.json.return_value = {
                    "status": "success",
                    "position_confidence": [[-0.35, -0.95]],
                    "ligand_positions": [["sdf1", "sdf2"]],
                }
            return resp

        monkeypatch.setattr(client.session, "request", fake_request)
        sample = {
            "id": "test_live_01",
            "target_name": "Ubiquitin",
            "uniprot_id": "P62988",
            "pdb_id": "1UBQ",
            "residue_count": 25,
            "sequence": "MQIFVKTLTGKTITLEVEPSDTIEN",
            "drug_name": "Aspirin",
            "drug_indication": "Pain relief",
            "smiles": "CC(=O)Oc1ccccc1C(=O)O",
        }
        record = pipeline.evaluate_complex(sample, benchmark_runs=1, num_poses=2)
        assert record.diffdock_is_mock is False
        assert record.diffdock_poses_count == 2
        assert record.diffdock_top_affinity_kcal_mol is None
        assert record.diffdock_top_confidence == -0.35
        assert record.nim_latency_source == "unknown"
        assert record.nim_server_inference_ms is None
        assert record.to_dict()["diffdock_top_affinity_kcal_mol"] is None


class TestPdbUtils:
    """Tests PDB fetching, atom filtering, and synthetic backbone generation."""

    def test_sanitize_pdb_atom_records(self):
        from bionemo_benchmark.domain.pdb_utils import sanitize_pdb_atom_records

        raw = "HEADER  TEST PROTEIN\nATOM      1  N   MET A   1      27.340  24.430   2.610  1.00  9.67           N\nHETATM 9999  O   HOH A 200      12.000  10.000   5.000  1.00 15.00           O\nEND\n"
        sanitized = sanitize_pdb_atom_records(raw)
        assert "ATOM" in sanitized
        assert "HETATM" not in sanitized
        assert "HEADER" not in sanitized
        assert sanitized.strip().endswith("END")

    def test_generate_synthetic_backbone(self):
        from bionemo_benchmark.domain.pdb_utils import generate_synthetic_backbone

        seq = "MQIFVKTLTG"
        pdb_str = generate_synthetic_backbone(seq)
        lines = [line for line in pdb_str.splitlines() if line.startswith("ATOM")]
        assert len(lines) == len(seq)
        assert "CA" in lines[0]
        assert pdb_str.strip().endswith("END")

    def test_resolve_protein_structure_cached_or_synthetic(self):
        from bionemo_benchmark.domain.pdb_utils import resolve_protein_structure

        # 1UBQ should be in cache or fetched
        pdb_out = resolve_protein_structure(pdb_id="1UBQ", sequence="MQIFVKTLTG")
        assert "ATOM" in pdb_out
        assert len(pdb_out.splitlines()) > 5

        # Synthetic fallback
        synthetic_out = resolve_protein_structure(sequence="ACDEFGHIKL")
        assert "ATOM" in synthetic_out
        assert "CA" in synthetic_out


class TestPhase2ARegressions:
    """Regression coverage for baseline, metrics CSV/empty guards, EF10, and run_benchmark."""

    def test_baseline_empty_sequence_and_mismatch_metadata(self):
        baseline = LocalCPUBaseline(mock_fallback=True)
        with pytest.raises(ValueError, match="cannot be empty"):
            baseline.benchmark_sequence("   ")

        res = baseline.benchmark_sequence("MQIFVKTLTG", warmup_runs=0, benchmark_runs=1)
        assert res.metadata.get("model_size_mismatch") is True
        assert "8M" in str(res.metadata.get("baseline_model_params"))

    def test_metrics_empty_records_and_csv_cwe1236_sanitization(self, tmp_path):
        from bionemo_benchmark.core.metrics import BenchmarkReporter
        from bionemo_benchmark.core.pipeline import LigandValidationResult

        empty_reporter = BenchmarkReporter([], output_dir=str(tmp_path))
        stats = empty_reporter.get_aggregate_stats()
        assert stats["speedup_stats"]["mean"] == 0.0

        malicious_record = ComplexBenchmarkRecord(
            complex_id="=cmd|' /C calc'!A0",
            target_name="+SUM(A1:A2)",
            uniprot_id="P62988",
            residue_count=10,
            drug_name="@HYPERLINK()",
            drug_indication="Test",
            ligand_validation=LigandValidationResult(
                raw_smiles="CCO", canonical_smiles="CCO", is_valid=True, molecular_weight=46.07
            ),
            nim_total_latency_ms=10.0,
            nim_server_inference_ms=None,
            nim_network_overhead_ms=None,
            nim_ms_per_residue=1.0,
            nim_tokens_per_sec=1000.0,
            nim_hidden_dim=1280,
            nim_is_mock=False,
            cpu_tokenization_ms=1.0,
            cpu_forward_pass_ms=20.0,
            cpu_total_latency_ms=21.0,
            cpu_ms_per_residue=2.1,
            cpu_tokens_per_sec=476.0,
            cpu_peak_memory_mb=12.0,
            cpu_tensor_shape="(1, 12, 320)",
            cpu_is_mock=True,
            speedup_factor=2.1,
            throughput_improvement_ratio=2.1,
            diffdock_latency_ms=50.0,
            diffdock_poses_count=2,
            diffdock_top_affinity_kcal_mol=None,
            diffdock_top_confidence=-0.4,
            diffdock_is_mock=False,
            nim_latency_source="unknown",
        )
        reporter = BenchmarkReporter([malicious_record], output_dir=str(tmp_path))
        csv_path = reporter.export_csv("cwe1236.csv")
        csv_text = Path(csv_path).read_text(encoding="utf-8")
        assert "'=cmd" in csv_text
        assert "'+SUM" in csv_text
        assert "'@HYPERLINK" in csv_text

    def test_eval_suite_lower_is_better_and_non_numeric(self):
        from bionemo_benchmark.core.eval_suite import (
            ScaffoldEvaluatedRecord,
            compute_ef10,
        )

        recs = [
            ScaffoldEvaluatedRecord(smiles="c1ccccc1", rmsd=1.0, is_active=True, score=-11.2),
            ScaffoldEvaluatedRecord(smiles="c1ccncc1", rmsd=2.5, is_active=False, score=-6.0),
            ScaffoldEvaluatedRecord(smiles="c1ccsc1", rmsd=2.8, is_active=False, score=-5.5),
            ScaffoldEvaluatedRecord(smiles="c1ccoc1", rmsd=3.1, is_active=False, score=-5.0),
        ]
        assert compute_ef10(recs, lower_is_better=True) == 4.0
        assert compute_ef10(recs, lower_is_better=False) == 0.0

        bad_recs = [
            ScaffoldEvaluatedRecord(smiles="c1ccccc1", rmsd=1.0, is_active=True, score="bad"),  # type: ignore[arg-type]
        ]
        assert compute_ef10(bad_recs) is None

    def test_run_benchmark_path_validation_and_none_safe_table(self, tmp_path, capsys):
        import run_benchmark
        from bionemo_benchmark.core.pipeline import LigandValidationResult

        with pytest.raises(ValueError, match="Path traversal detected"):
            run_benchmark._validate_output_dir("../../etc/passwd")
        assert run_benchmark._validate_output_dir(str(tmp_path)) == str(tmp_path.resolve())

        rec = ComplexBenchmarkRecord(
            complex_id="c_live",
            target_name="Ubiquitin",
            uniprot_id="P62988",
            residue_count=76,
            drug_name="Aspirin",
            drug_indication="Test",
            ligand_validation=LigandValidationResult(
                raw_smiles="CCO", canonical_smiles="CCO", is_valid=True, molecular_weight=46.07
            ),
            nim_total_latency_ms=10.0,
            nim_server_inference_ms=None,
            nim_network_overhead_ms=None,
            nim_ms_per_residue=0.13,
            nim_tokens_per_sec=7600.0,
            nim_hidden_dim=1280,
            nim_is_mock=False,
            cpu_tokenization_ms=1.0,
            cpu_forward_pass_ms=20.0,
            cpu_total_latency_ms=21.0,
            cpu_ms_per_residue=0.28,
            cpu_tokens_per_sec=3619.0,
            cpu_peak_memory_mb=12.0,
            cpu_tensor_shape="(1, 78, 320)",
            cpu_is_mock=True,
            speedup_factor=2.1,
            throughput_improvement_ratio=2.1,
            diffdock_latency_ms=50.0,
            diffdock_poses_count=2,
            diffdock_top_affinity_kcal_mol=None,
            diffdock_top_confidence=-0.42,
            diffdock_is_mock=False,
            nim_latency_source="unknown",
        )
        run_benchmark.print_results_table([rec])
        out = capsys.readouterr().out
        assert "N/A (conf -0.42)" in out

