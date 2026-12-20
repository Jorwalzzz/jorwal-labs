"""Tests for NimBioClient latency_source provenance, live DiffDock affinity contract, and PDB guard."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from bionemo_benchmark.core.client import NimBioClient


def test_mock_latency_source_is_tagged() -> None:
    client = NimBioClient(mock=True)
    esm_resp = client.get_esm2_embeddings("MQIFVKTLTGKTITLEVEPS")
    assert esm_resp.latency.latency_source == "mock_simulation"

    dock_resp = client.dock_complex("MQIFVKTLTGKTITLEVEPS", "CC(=O)Oc1ccccc1C(=O)O")
    assert dock_resp.latency.latency_source == "mock_simulation"
    assert dock_resp.top_affinity_kcal_mol is not None and dock_resp.top_affinity_kcal_mol < 0.0


def test_execute_with_backoff_records_header_vs_unknown_latency_source(monkeypatch) -> None:
    client = NimBioClient(api_key="nvapi-test-key-1234567890", mock=False)

    mock_resp_header = MagicMock()
    mock_resp_header.status_code = 200
    mock_resp_header.headers = {"nv-latency-ms": "12.5", "nv-request-id": "req-123"}
    mock_resp_header.content = b"{}"

    monkeypatch.setattr(client.session, "request", lambda **kwargs: mock_resp_header)
    _, lat_hdr = client._execute_with_backoff(
        "POST", "https://health.api.nvidia.com/v1/biology/nvidia/esm2-650m", {}
    )
    assert lat_hdr.latency_source == "header:nv-latency-ms"
    assert lat_hdr.server_inference_ms == 12.5
    assert lat_hdr.request_id == "req-123"

    mock_resp_no_hdr = MagicMock()
    mock_resp_no_hdr.status_code = 200
    mock_resp_no_hdr.headers = {}
    mock_resp_no_hdr.content = b"{}"

    monkeypatch.setattr(client.session, "request", lambda **kwargs: mock_resp_no_hdr)
    _, lat_fb = client._execute_with_backoff(
        "POST", "https://health.api.nvidia.com/v1/biology/nvidia/esm2-650m", {}
    )
    assert lat_fb.latency_source == "unknown"
    assert lat_fb.server_inference_ms is None
    assert lat_fb.network_overhead_ms is None
    assert lat_fb.request_id is None


def test_dock_complex_rejects_missing_3d_pdb_in_live_mode(monkeypatch) -> None:
    monkeypatch.setattr("bionemo_benchmark.core.client.os.path.exists", lambda _p: False)
    client = NimBioClient(api_key="nvapi-test-key-1234567890", mock=False)

    # Non-strict live mode must also refuse 1UBQ / 1D CA fallback
    monkeypatch.setenv("NIM_BENCHMARK_STRICT", "0")
    with pytest.raises(RuntimeError, match="refusing silent fallback or synthetic 1D CA backbone fallback"):
        client.dock_complex(
            protein_sequence="MQIFVKTLTGKTITLEVEPS",
            ligand_smiles="CC(=O)Oc1ccccc1C(=O)O",
            protein_pdb=None,
        )

    # Strict mode likewise rejects missing 3D PDB
    monkeypatch.setenv("NIM_BENCHMARK_STRICT", "1")
    with pytest.raises(RuntimeError, match="refusing silent fallback or synthetic 1D CA backbone fallback"):
        client.dock_complex(
            protein_sequence="MQIFVKTLTGKTITLEVEPS",
            ligand_smiles="CC(=O)Oc1ccccc1C(=O)O",
            protein_pdb="   ",
        )


def test_live_diffdock_reports_none_affinity_and_raw_confidence(monkeypatch) -> None:
    client = NimBioClient(api_key="nvapi-test-key-1234567890", mock=False)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"nv-request-id": "dd-live-001"}
    mock_resp.content = b"{}"
    mock_resp.json.return_value = {
        "status": "success",
        "position_confidence": [[-0.45, -1.20]],
        "ligand_positions": [["pose1_sdf", "pose2_sdf"]],
    }
    monkeypatch.setattr(client.session, "request", lambda **_kwargs: mock_resp)

    pdb_3d = "ATOM      1  CA  MET A   1      27.340  24.430   2.610  1.00  9.67           C\nEND\n"
    resp = client.dock_complex(
        protein_sequence="M",
        ligand_smiles="CC(=O)Oc1ccccc1C(=O)O",
        protein_pdb=pdb_3d,
        num_poses=2,
    )
    assert resp.is_mock is False
    assert resp.top_affinity_kcal_mol is None
    assert resp.num_poses == 2
    assert resp.poses[0].confidence_score == -0.45
    assert resp.poses[0].predicted_affinity_kcal_mol is None
    assert resp.poses[1].predicted_affinity_kcal_mol is None


def test_dynamic_strict_mode_base_url_and_context_manager(monkeypatch) -> None:
    monkeypatch.setenv("NIM_BENCHMARK_STRICT", "1")
    with NimBioClient(
        api_key="nvapi-test-key-1234567890",
        base_url="https://health.api.nvidia.com/v1/",
        mock=False,
    ) as client:
        assert client.esm2_endpoint == "https://health.api.nvidia.com/v1/biology/nvidia/esm2-650m"
        assert client.diffdock_endpoint == "https://health.api.nvidia.com/v1/biology/mit/diffdock"

        fail_resp = MagicMock()
        fail_resp.status_code = 500
        fail_resp.reason = "Internal Server Error"
        fail_resp.headers = {}
        monkeypatch.setattr(client.session, "request", lambda **_kwargs: fail_resp)

        with pytest.raises(RuntimeError, match="STRICT mode"):
            client.get_esm2_embeddings("MQIFVKTLTG")
