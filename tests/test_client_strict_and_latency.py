"""Tests for NimBioClient latency_source provenance and strict-mode PDB guard."""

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


def test_execute_with_backoff_records_header_vs_fallback_latency_source(monkeypatch) -> None:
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

    mock_resp_no_hdr = MagicMock()
    mock_resp_no_hdr.status_code = 200
    mock_resp_no_hdr.headers = {}
    mock_resp_no_hdr.content = b"{}"

    monkeypatch.setattr(client.session, "request", lambda **kwargs: mock_resp_no_hdr)
    _, lat_fb = client._execute_with_backoff(
        "POST", "https://health.api.nvidia.com/v1/biology/nvidia/esm2-650m", {}
    )
    assert lat_fb.latency_source == "estimated_75_25_fallback"


def test_dock_complex_strict_mode_rejects_missing_3d_pdb(monkeypatch) -> None:
    monkeypatch.setenv("NIM_BENCHMARK_STRICT", "1")
    monkeypatch.setattr("bionemo_benchmark.core.client.os.path.exists", lambda _p: False)
    client = NimBioClient(api_key="nvapi-test-key-1234567890", mock=False)

    with pytest.raises(RuntimeError, match="refusing synthetic 1D CA backbone fallback"):
        client.dock_complex(
            protein_sequence="MQIFVKTLTGKTITLEVEPS",
            ligand_smiles="CC(=O)Oc1ccccc1C(=O)O",
            protein_pdb=None,
        )
