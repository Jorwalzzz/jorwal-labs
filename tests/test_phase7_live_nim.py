"""Hermetic unit tests for Phase 7: live NVIDIA NIM chat council & ESM-2 resistance scoring."""

from __future__ import annotations

import json
import math
from unittest.mock import MagicMock

import pytest

from bionemo_benchmark.agents.orchestrator import AgenticScientistOrchestrator
from bionemo_benchmark.agents.resistance_engine import (
    ResistanceEscapeEngine,
    _apply_point_mutation,
    _cosine_distance,
    _mean_pool_embedding,
)
from bionemo_benchmark.core.client import (
    ChatCompletionResponse,
    DiffDockPose,
    DiffDockResponse,
    ESM2Response,
    LatencyProfile,
    NimBioClient,
)
from bionemo_benchmark.core.models import MoleculeCandidate, TargetProfile


def _make_mock_http_response(
    status_code: int,
    payload: dict | None = None,
    reason: str = "OK",
    headers: dict[str, str] | None = None,
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.reason = reason
    resp.headers = headers or {}
    if payload is not None:
        resp.json.return_value = payload
    else:
        resp.json.side_effect = ValueError("No JSON body")
    return resp


class TestNimChatCompletion:
    def test_chat_mock_mode_returns_deterministic_fallback(self):
        client = NimBioClient(mock=True)
        res = client.chat_completion([{"role": "user", "content": "Review candidate."}])
        assert res.is_mock is True
        assert res.provenance == "deterministic_fallback"
        assert res.content == ""
        assert res.latency.request_id is None
        assert res.error == "mock_mode"

    def test_chat_live_success_with_real_request_id(self, monkeypatch):
        client = NimBioClient(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            llm_model="meta/llama-3.3-70b-instruct",
        )
        fake_resp = _make_mock_http_response(
            200,
            {
                "model": "meta/llama-3.3-70b-instruct",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "content": "Grounded review complete.",
                                    "rationale": "Matches supplied metrics.",
                                }
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 42, "completion_tokens": 18},
            },
        )
        fake_latency = LatencyProfile(
            total_latency_ms=145.2,
            status_code=200,
            request_id="nvcf-real-req-abc123",
            latency_source="header:nvcf-reqid",
        )
        monkeypatch.setattr(
            client, "_execute_with_backoff", lambda **kwargs: (fake_resp, fake_latency)
        )
        res = client.chat_completion([{"role": "user", "content": "Summarize."}])
        assert res.is_mock is False
        assert res.provenance == "LIVE"
        assert res.latency.request_id == "nvcf-real-req-abc123"
        assert res.usage["prompt_tokens"] == 42
        assert "Grounded review complete." in res.content

    def test_chat_live_without_request_id_never_forges_id(self, monkeypatch):
        client = NimBioClient(api_key="nvapi-unit-test-key-0000000000", mock=False)
        fake_resp = _make_mock_http_response(
            200,
            {"choices": [{"message": {"content": '{"content": "ok"}'}}]},
        )
        fake_latency = LatencyProfile(total_latency_ms=90.0, status_code=200, request_id=None)
        monkeypatch.setattr(
            client, "_execute_with_backoff", lambda **kwargs: (fake_resp, fake_latency)
        )
        res = client.chat_completion([{"role": "user", "content": "Summarize."}])
        assert res.is_mock is False
        assert res.provenance == "LIVE_UNVERIFIED_ID"
        assert res.latency.request_id is None

    def test_chat_malformed_and_429_fall_back_and_strict_raises(self, monkeypatch):
        client = NimBioClient(api_key="nvapi-secret-leak-check-12345678", mock=False)
        bad_resp = _make_mock_http_response(200, {"choices": [{}]})
        monkeypatch.setattr(
            client,
            "_execute_with_backoff",
            lambda **kwargs: (bad_resp, LatencyProfile(total_latency_ms=20.0, status_code=200)),
        )
        res = client.chat_completion([{"role": "user", "content": "Summarize."}])
        assert res.is_mock is True
        assert res.provenance == "deterministic_fallback"
        assert "missing message.content" in (res.error or "")

        resp_429 = _make_mock_http_response(429, None, reason="Too Many Requests")
        monkeypatch.setattr(
            client,
            "_execute_with_backoff",
            lambda **kwargs: (resp_429, LatencyProfile(total_latency_ms=50.0, status_code=429)),
        )
        res_429 = client.chat_completion([{"role": "user", "content": "Summarize."}])
        assert res_429.is_mock is True
        assert res_429.provenance == "deterministic_fallback"
        assert "429" in (res_429.error or "")

        def _boom(**kwargs):
            raise RuntimeError("boom nvapi-secret-leak-check-12345678")

        monkeypatch.setattr(client, "_execute_with_backoff", _boom)
        res_err = client.chat_completion([{"role": "user", "content": "Summarize."}])
        assert res_err.is_mock is True
        assert "nvapi-secret-leak-check-12345678" not in (res_err.error or "")

        monkeypatch.setenv("NIM_BENCHMARK_STRICT", "1")
        with pytest.raises(RuntimeError, match="STRICT mode"):
            client.chat_completion([{"role": "user", "content": "Summarize."}])

        mock_client = NimBioClient(mock=True)
        with pytest.raises(RuntimeError, match="STRICT mode"):
            mock_client.chat_completion([{"role": "user", "content": "Summarize."}])

    def test_execute_with_backoff_parses_nvcf_reqid_header(self, monkeypatch):
        client = NimBioClient(api_key="nvapi-unit-test-key-0000000000", mock=False)
        fake_http = _make_mock_http_response(
            200,
            {"choices": [{"message": {"content": "ok"}}]},
            headers={"nvcf-reqid": "nvcf-header-xyz-789"},
        )
        monkeypatch.setattr(client.session, "request", lambda **kwargs: fake_http)
        resp, lat = client._execute_with_backoff(
            "POST", client.chat_endpoint, {"messages": []}
        )
        assert resp.status_code == 200
        assert lat.request_id == "nvcf-header-xyz-789"

    def test_chat_validates_messages(self):
        client = NimBioClient(mock=True)
        with pytest.raises(ValueError, match="non-empty list"):
            client.chat_completion([])
        with pytest.raises(ValueError, match="role"):
            client.chat_completion([{"role": "tool", "content": "hi"}])


class TestOrchestratorCouncilLLM:
    def test_council_uses_live_validated_json_and_falls_back_on_invalid_json(self, tmp_path):
        calls = {"n": 0}

        class _MixedClient(NimBioClient):
            def chat_completion(self, messages, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    return ChatCompletionResponse(
                        content='```json\n{"content": "Live scout briefing for KRAS G12D.", "rationale": "PDB verified."}\n```',
                        model="meta/llama-3.3-70b-instruct",
                        latency=LatencyProfile(
                            total_latency_ms=112.0,
                            status_code=200,
                            request_id="nvcf-council-01",
                        ),
                        is_mock=False,
                        provenance="LIVE",
                    )
                return ChatCompletionResponse(
                    content="NOT VALID JSON",
                    model="meta/llama-3.3-70b-instruct",
                    latency=LatencyProfile(
                        total_latency_ms=80.0,
                        status_code=200,
                        request_id="nvcf-council-02",
                    ),
                    is_mock=False,
                    provenance="LIVE",
                )

        fake_client = _MixedClient(api_key="nvapi-unit-test-key-0000000000", mock=False)
        events = []
        orch = AgenticScientistOrchestrator(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            nim_client=fake_client,
            on_council_dialogue=events.append,
        )
        # Keep sub-agents deterministic/offline while exercising live council chat path.
        orch.target_scout.mock = True
        orch.generative_chemist.mock = True
        orch.docking_agent.mock = True

        orch.run_discovery_campaign(
            target_query="KRAS G12D",
            num_candidates=3,
            rounds=1,
            output_dir=str(tmp_path),
        )
        assert orch.last_council_provenance["mode"] == "HYBRID_FALLBACK"
        assert orch.last_council_provenance["live_turns"] == 1
        assert orch.last_council_provenance["fallback_turns"] >= 1
        scout_event = events[0]
        assert scout_event.content == "Live scout briefing for KRAS G12D."
        assert scout_event.metadata["reasoning_source"] == "LIVE"
        assert scout_event.metadata["is_illustrative"] is False
        assert scout_event.metadata["nim_request_id"] == "nvcf-council-01"
        fallback_events = [e for e in events[1:] if e.metadata.get("reasoning_source") == "deterministic_fallback"]
        assert fallback_events
        assert all(e.metadata["is_illustrative"] is True for e in fallback_events)

    def test_offline_council_tags_all_turns_deterministic_fallback(self, tmp_path):
        events = []
        orch = AgenticScientistOrchestrator(mock=True, on_council_dialogue=events.append)
        orch.run_discovery_campaign(
            target_query="KRAS G12D",
            num_candidates=3,
            rounds=1,
            output_dir=str(tmp_path),
        )
        assert orch.last_council_provenance["mode"] == "deterministic_fallback"
        assert orch.last_council_provenance["live_turns"] == 0
        assert orch.last_council_provenance["unverified_turns"] == 0
        assert orch.last_council_provenance["fallback_turns"] >= 4

    def test_council_unverified_id_only_never_promoted_to_live(self, tmp_path):
        class _UnverifiedClient(NimBioClient):
            def chat_completion(self, messages, **kwargs):
                return ChatCompletionResponse(
                    content='{"content": "Commentary without request ID.", "rationale": "ok"}',
                    model="meta/llama-3.3-70b-instruct",
                    latency=LatencyProfile(total_latency_ms=50.0, status_code=200, request_id=None),
                    is_mock=False,
                    provenance="LIVE_UNVERIFIED_ID",
                )

        orch = AgenticScientistOrchestrator(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            nim_client=_UnverifiedClient(api_key="nvapi-unit-test-key-0000000000", mock=False),
        )
        orch.target_scout.mock = True
        orch.generative_chemist.mock = True
        orch.docking_agent.mock = True
        orch.run_discovery_campaign(target_query="KRAS G12D", num_candidates=2, rounds=1, output_dir=str(tmp_path))
        assert orch.last_council_provenance["live_turns"] == 0
        assert orch.last_council_provenance["unverified_turns"] >= 4
        assert orch.last_council_provenance["mode"] == "LIVE_UNVERIFIED_ID"


class TestResistanceEngineESM2AndRedock:
    def test_cosine_distance_and_mean_pool_math(self):
        vec_wt = _mean_pool_embedding([[1.0, 0.0], [1.0, 0.0]])
        vec_mut = _mean_pool_embedding([[0.0, 1.0], [0.0, 1.0]])
        assert vec_wt == [1.0, 0.0]
        assert vec_mut == [0.0, 1.0]
        dist, l2_delta = _cosine_distance(vec_wt, vec_mut)
        assert math.isclose(dist, 1.0, rel_tol=1e-6)
        assert math.isclose(l2_delta, math.sqrt(2.0), rel_tol=1e-5)

        same_dist, same_l2 = _cosine_distance([2.0, 4.0], [2.0, 4.0])
        assert math.isclose(same_dist, 0.0, abs_tol=1e-6)
        assert math.isclose(same_l2, 0.0, abs_tol=1e-6)
        assert _cosine_distance([0.0, 0.0], [1.0, 0.0]) is None
        assert _mean_pool_embedding([[1.0, float("nan")]]) is None

    def test_apply_point_mutation(self):
        # Exact WT residue match succeeds; mismatch fails closed.
        mut_seq, label = _apply_point_mutation("MTEYKLVVVGADGVGKSALT", "G12D -> D12C")
        assert mut_seq is not None
        assert mut_seq[11] == "C"
        assert label == "D12C"

        miss_seq, miss_reason = _apply_point_mutation("MTEYKLVVVGADGVGKSALT", "G12D -> G12C")
        assert miss_seq is None
        assert miss_reason is not None and miss_reason.startswith("residue_mismatch")

        # Sequences >512 aa (e.g. BRAF V600E 766 aa) are NOT truncated before mutation site.
        braf_like = ("A" * 599) + "V" + ("A" * 166)
        mut_braf, braf_label = _apply_point_mutation(braf_like, "V600E")
        assert mut_braf is not None and mut_braf[599] == "E" and braf_label == "V600E"

    def test_real_kras_g12d_registry_sequence_uses_d12c_mutation_token(self):
        from bionemo_benchmark.agents.target_scout import TARGET_REGISTRY

        kras_seq = TARGET_REGISTRY["KRAS G12D"]["canonical_sequence"]
        assert kras_seq[11] == "D"
        seen_seqs: list[str] = []

        class _CapturingEsmClient(NimBioClient):
            def __init__(self):
                super().__init__(api_key="nvapi-unit-test-key-0000000000", mock=False)

            def get_esm2_embeddings(self, sequence: str) -> ESM2Response:
                seen_seqs.append(sequence)
                vec = [[1.0, 0.0]] if len(seen_seqs) == 1 else [[0.9, 0.43589]]
                return ESM2Response(
                    embeddings=vec,
                    sequence_length=len(sequence),
                    hidden_dim=2,
                    latency=LatencyProfile(
                        total_latency_ms=30.0,
                        status_code=200,
                        request_id=f"nvcf-kras-{len(seen_seqs)}",
                    ),
                    is_mock=False,
                )

        target = TargetProfile(
            name="KRAS G12D",
            gene="KRAS",
            uniprot_id="P01116",
            pdb_id="7RPZ",
            description="Registry KRAS G12D",
            canonical_sequence=kras_seq,
            pocket_residues=["Asp12", "Gln61", "Tyr96"],
            reference_ligand_name="MRTX1133",
            reference_ligand_smiles="CCO",
        )
        lead = MoleculeCandidate(id="L1", smiles="CCO", parent_smiles="CCO", binding_affinity=-9.0)
        engine = ResistanceEscapeEngine(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            client=_CapturingEsmClient(),
        )
        scan = engine.scan_and_evolve(lead=lead, target=target)
        assert len(seen_seqs) == 2
        assert seen_seqs[0][11] == "D"
        assert seen_seqs[1][11] == "C"
        assert scan.provenance == "LIVE"
        assert scan.nim_request_id == "nvcf-kras-2"
        assert scan.embedding_delta_metric is not None
        assert scan.is_illustrative is True

    def test_live_esm2_cosine_delta_and_diffdock_redock_provenance(self):
        class _LiveStubClient(NimBioClient):
            def __init__(self):
                super().__init__(api_key="nvapi-unit-test-key-0000000000", mock=False)
                self.esm_calls = 0

            def get_esm2_embeddings(self, sequence: str) -> ESM2Response:
                self.esm_calls += 1
                vec = [[1.0, 0.0, 0.0]] if self.esm_calls == 1 else [[0.8, 0.6, 0.0]]
                return ESM2Response(
                    embeddings=vec,
                    sequence_length=len(sequence),
                    hidden_dim=3,
                    latency=LatencyProfile(
                        total_latency_ms=45.0,
                        status_code=200,
                        request_id=f"nvcf-esm-{self.esm_calls}",
                    ),
                    is_mock=False,
                )

            def dock_complex(self, protein_sequence, ligand_smiles, protein_pdb=None, num_poses=1):
                return DiffDockResponse(
                    poses=[
                        DiffDockPose(
                            rank=1,
                            confidence_score=0.42,
                            predicted_affinity_kcal_mol=None,
                            rmsd=0.0,
                            sdf_data="",
                        )
                    ],
                    num_poses=1,
                    top_affinity_kcal_mol=None,
                    latency=LatencyProfile(
                        total_latency_ms=210.0,
                        status_code=200,
                        request_id="nvcf-dd-99",
                    ),
                    is_mock=False,
                )

        target = TargetProfile(
            name="KRAS G12D",
            gene="KRAS",
            uniprot_id="P01116",
            pdb_id="7RPZ",
            description="Test target",
            canonical_sequence="MTEYKLVVVGADGVGKSALTIQLIQNHFVDEYDPTIEDSY",
            pocket_residues=["Asp12", "Gln61", "Tyr96"],
            reference_ligand_name="MRTX1133",
            reference_ligand_smiles="CCO",
            pdb_text="ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 90.00           C\nEND\n",
        )
        lead = MoleculeCandidate(id="L1", smiles="CCO", parent_smiles="CCO", binding_affinity=-9.0)
        engine = ResistanceEscapeEngine(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            client=_LiveStubClient(),
        )
        scan = engine.scan_and_evolve(lead=lead, target=target)
        assert scan.provenance == "LIVE"
        assert scan.is_illustrative is True
        assert scan.nim_calls_made == 3
        assert scan.nim_request_id == "nvcf-esm-2"
        assert math.isclose(scan.embedding_delta_metric, 0.2, rel_tol=1e-5)
        assert scan.scoring_method == "esm2_cosine_delta+diffdock_wt_scaffold_redock"
        assert "0.420" in scan.structural_mechanism
        assert "kcal/mol not estimated from logit" in scan.structural_mechanism

    def test_diffdock_req_id_cannot_validate_missing_esm2_req_ids(self):
        class _MixedIdClient(NimBioClient):
            def get_esm2_embeddings(self, sequence: str) -> ESM2Response:
                return ESM2Response(
                    embeddings=[[1.0, 0.0]],
                    sequence_length=len(sequence),
                    hidden_dim=2,
                    latency=LatencyProfile(total_latency_ms=10.0, status_code=200, request_id=None),
                    is_mock=False,
                )

            def dock_complex(self, protein_sequence, ligand_smiles, protein_pdb=None, num_poses=1):
                return DiffDockResponse(
                    poses=[DiffDockPose(rank=1, confidence_score=0.5, predicted_affinity_kcal_mol=None)],
                    num_poses=1,
                    top_affinity_kcal_mol=None,
                    latency=LatencyProfile(total_latency_ms=50.0, status_code=200, request_id="nvcf-dd-only"),
                    is_mock=False,
                )

        target = TargetProfile(
            name="KRAS G12D",
            gene="KRAS",
            uniprot_id="P01116",
            pdb_id="7RPZ",
            description="Test target",
            canonical_sequence="MTEYKLVVVGADGVGKSALTIQLIQNHFVDEYDPTIEDSY",
            pocket_residues=["Asp12"],
            reference_ligand_name="MRTX1133",
            reference_ligand_smiles="CCO",
            pdb_text="ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 90.00           C\nEND\n",
        )
        lead = MoleculeCandidate(id="L1", smiles="CCO", parent_smiles="CCO", binding_affinity=-9.0)
        engine = ResistanceEscapeEngine(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            client=_MixedIdClient(api_key="nvapi-unit-test-key-0000000000", mock=False),
        )
        scan = engine.scan_and_evolve(lead=lead, target=target)
        assert scan.provenance == "HYBRID"
        assert scan.is_illustrative is True

    def test_resistance_route_rejects_missing_smiles_and_bad_baseline(self):
        from fastapi.testclient import TestClient

        from serve_cockpit import app

        client = TestClient(app)
        r_no_smi = client.post(
            "/api/resistance/evolve",
            json={"target": "KRAS G12D", "smiles": ""},
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert r_no_smi.status_code == 400
        assert r_no_smi.json()["error"] == "INVALID_SMILES"

        r_bad_aff = client.post(
            "/api/resistance/evolve",
            json={"target": "KRAS G12D", "smiles": "CCO", "baseline_affinity": "not-a-number"},
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert r_bad_aff.status_code == 400
        assert r_bad_aff.json()["error"] == "INVALID_AFFINITY"

    def test_live_esm2_without_request_id_downgrades_to_hybrid(self):
        class _NoIdClient(NimBioClient):
            def get_esm2_embeddings(self, sequence: str) -> ESM2Response:
                return ESM2Response(
                    embeddings=[[1.0, 0.0]],
                    sequence_length=len(sequence),
                    hidden_dim=2,
                    latency=LatencyProfile(total_latency_ms=10.0, status_code=200, request_id=None),
                    is_mock=False,
                )

        target = TargetProfile(
            name="KRAS G12D",
            gene="KRAS",
            uniprot_id="P01116",
            pdb_id="7RPZ",
            description="Test target",
            canonical_sequence="MTEYKLVVVGADGVGKSALTIQLIQNHFVDEYDPTIEDSY",
            pocket_residues=["Asp12"],
            reference_ligand_name="MRTX1133",
            reference_ligand_smiles="CCO",
        )
        lead = MoleculeCandidate(id="L1", smiles="CCO", parent_smiles="CCO", binding_affinity=-9.0)
        engine = ResistanceEscapeEngine(
            api_key="nvapi-unit-test-key-0000000000",
            mock=False,
            client=_NoIdClient(api_key="nvapi-unit-test-key-0000000000", mock=False),
        )
        scan = engine.scan_and_evolve(lead=lead, target=target)
        assert scan.provenance == "HYBRID"
        assert scan.is_illustrative is True
        assert scan.nim_request_id is None
        assert scan.nim_calls_made == 2
