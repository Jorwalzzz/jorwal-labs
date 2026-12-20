"""
NVIDIA NIM (Inference Microservices) BioNeMo REST Client.

Provides a robust HTTP client interfacing with NVIDIA BioNeMo NIM endpoints
(e.g., ESM-2 for protein embeddings, DiffDock for molecular docking).
Features exponential backoff, rate limit (HTTP 429) retries, payload validation,
network vs. server inference latency profiling, and full mock simulation fallback.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests
from rdkit import Chem
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from bionemo_benchmark.domain.scaffold_mutator import mutate_parent_scaffold
from bionemo_benchmark.infra.security_sentinel import SafeSanitizer, SecretScrubber

logger = logging.getLogger(__name__)

# Security & Model boundary limits
MAX_PROTEIN_SEQUENCE_LENGTH = 10000
MAX_SMILES_LENGTH = 2000


def _is_strict_mode() -> bool:
    """Evaluates strict mode dynamically so runtime/test env overrides apply."""
    return os.environ.get("NIM_BENCHMARK_STRICT", "0").strip() == "1"


def _safe_finite_float(value: Any) -> float | None:
    """Safely parses a finite non-boolean float, returning None on invalid inputs."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


# Standard 20 canonical amino acids
CANONICAL_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")

DEFAULT_NIM_BASE_URL = os.getenv("NIM_BASE_URL", "https://integrate.api.nvidia.com/v1")
DEFAULT_NIM_LLM_MODEL = os.getenv("NIM_LLM_MODEL", "meta/llama-3.3-70b-instruct")
DEFAULT_CHAT_ENDPOINT = os.getenv(
    "NIM_CHAT_ENDPOINT", f"{DEFAULT_NIM_BASE_URL}/chat/completions"
)
DEFAULT_ESM2_ENDPOINT = os.getenv(
    "ESM2_ENDPOINT", f"{DEFAULT_NIM_BASE_URL}/biology/nvidia/esm2-650m"
)
DEFAULT_DIFFDOCK_ENDPOINT = os.getenv(
    "DIFFDOCK_ENDPOINT", "https://health.api.nvidia.com/v1/biology/mit/diffdock"
)
DEFAULT_GENMOL_ENDPOINT = os.getenv(
    "GENMOL_ENDPOINT", "https://health.api.nvidia.com/v1/biology/nvidia/genmol/generate"
)
DEFAULT_BOLTZ2_ENDPOINT = os.getenv(
    "BOLTZ2_ENDPOINT", "https://health.api.nvidia.com/v1/biology/mit/boltz2/predict"
)
NVCF_STATUS_BASE_URL = "https://api.nvcf.nvidia.com/v2/nvcf/pexec/status"
_NVCF_REQID_RE = re.compile(r"^[A-Za-z0-9\-_.]{1,128}$")


@dataclass(slots=True)
class LatencyProfile:
    """Latency metrics breakdown in milliseconds."""

    total_latency_ms: float
    server_inference_ms: float | None = None
    network_overhead_ms: float | None = None
    status_code: int = 200
    retries_count: int = 0
    request_id: str | None = None
    latency_source: str = "unknown"


@dataclass(slots=True)
class ESM2Response:
    """Standardized response from ESM-2 embedding endpoint."""

    embeddings: list[list[float]]
    sequence_length: int
    hidden_dim: int
    latency: LatencyProfile
    model: str = "nvidia/esm2-650m"
    is_mock: bool = False
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DiffDockPose:
    """A predicted molecular docking pose and confidence/affinity record."""

    rank: int
    confidence_score: float
    predicted_affinity_kcal_mol: float | None = None
    rmsd: float = 0.0
    sdf_data: str | None = None


@dataclass(slots=True)
class DiffDockResponse:
    """Standardized response from DiffDock docking endpoint."""

    poses: list[DiffDockPose]
    num_poses: int
    top_affinity_kcal_mol: float | None
    latency: LatencyProfile
    model: str = "nvidia/diffdock"
    is_mock: bool = False
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class GenMolResponse:
    """Standardized response from NVIDIA NIM GenMol generative chemistry endpoint."""

    molecules: list[dict[str, Any]]
    num_molecules: int
    latency: LatencyProfile
    model: str = "nvidia/genmol"
    is_mock: bool = False
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Boltz2Response:
    """Standardized response from NVIDIA NIM Boltz-2 biomolecular co-folding endpoint."""

    structure_mmcif: str
    structure_pdb: str
    confidence_scores: list[float]
    complex_plddt: float | None
    ptm: float | None
    affinity_ic50_um: float | None
    latency: LatencyProfile
    model: str = "mit/boltz2"
    is_mock: bool = False
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChatCompletionResponse:
    """Standardized response from NVIDIA Build / NIM OpenAI-compatible chat endpoint."""

    content: str
    model: str
    latency: LatencyProfile
    is_mock: bool = False
    provenance: str = "deterministic_fallback"
    usage: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)


class NimBioClient:
    """
    Production-grade HTTP Client for NVIDIA NIM / BioNeMo endpoints.
    Handles rate-limiting (429), exponential backoff with jitter, payload validation,
    and granular latency measurements.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_NIM_BASE_URL,
        esm2_endpoint: str | None = None,
        diffdock_endpoint: str | None = None,
        genmol_endpoint: str | None = None,
        boltz2_endpoint: str | None = None,
        chat_endpoint: str | None = None,
        llm_model: str | None = None,
        timeout_seconds: float = 60.0,
        max_retries: int = 4,
        backoff_factor: float = 0.8,
        mock: bool = False,
    ):
        self.api_key = api_key or os.getenv("NVIDIA_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        custom_base = self.base_url != DEFAULT_NIM_BASE_URL.rstrip("/")
        self.esm2_endpoint = (
            esm2_endpoint
            if esm2_endpoint is not None
            else (
                f"{self.base_url}/biology/nvidia/esm2-650m"
                if custom_base
                else DEFAULT_ESM2_ENDPOINT
            )
        )
        self.diffdock_endpoint = (
            diffdock_endpoint
            if diffdock_endpoint is not None
            else (
                f"{self.base_url}/biology/mit/diffdock"
                if custom_base
                else DEFAULT_DIFFDOCK_ENDPOINT
            )
        )
        self.genmol_endpoint = (
            genmol_endpoint
            if genmol_endpoint is not None
            else (
                f"{self.base_url}/biology/nvidia/genmol/generate"
                if custom_base
                else DEFAULT_GENMOL_ENDPOINT
            )
        )
        self.boltz2_endpoint = (
            boltz2_endpoint
            if boltz2_endpoint is not None
            else (
                f"{self.base_url}/biology/mit/boltz2/predict"
                if custom_base
                else DEFAULT_BOLTZ2_ENDPOINT
            )
        )
        self.chat_endpoint = (
            chat_endpoint
            if chat_endpoint is not None
            else (
                f"{self.base_url}/chat/completions"
                if custom_base
                else DEFAULT_CHAT_ENDPOINT
            )
        )
        self.llm_model = (llm_model or os.getenv("NIM_LLM_MODEL", "") or DEFAULT_NIM_LLM_MODEL).strip()
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor

        # Determine if client operates in forced mock simulation mode
        self.mock = (
            mock or not self.api_key or self.api_key.startswith("nvapi-your-key-here")
        )

        if self.mock:
            logger.info("NimBioClient initialized in MOCK simulation mode.")
        else:
            logger.info(
                "NimBioClient initialized in LIVE mode (api_key configured, length=%d).",
                len(self.api_key),
            )

        # Build reusable requests Session
        self.session = requests.Session()
        retries = Retry(
            total=max_retries,
            backoff_factor=backoff_factor,
            status_forcelist=[502, 503, 504],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retries, pool_connections=10, pool_maxsize=10)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def close(self) -> None:
        """Closes the underlying HTTP session and releases pooled sockets."""
        self.session.close()

    def __enter__(self) -> NimBioClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _get_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "BioNeMo-NIM-Benchmark/1.0",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @staticmethod
    def validate_protein_sequence(sequence: str) -> str:
        """
        Validates and sanitizes a protein amino acid sequence.
        Raises ValueError if empty, contains non-canonical amino acids, exceeds length cap,
        or contains illegal control characters / null bytes.
        """
        if not sequence or not isinstance(sequence, str):
            raise ValueError("Protein sequence cannot be empty.")
        if "\x00" in sequence or any(ord(c) < 32 and c not in "\r\n\t" for c in sequence):
            raise ValueError("Protein sequence contains illegal control characters or null bytes.")
        clean_seq = re.sub(r"\s+", "", sequence.strip()).upper()
        if not clean_seq:
            raise ValueError("Protein sequence cannot be empty.")
        if len(clean_seq) > MAX_PROTEIN_SEQUENCE_LENGTH:
            raise ValueError(
                f"Protein sequence length ({len(clean_seq)}) exceeds maximum permitted length of {MAX_PROTEIN_SEQUENCE_LENGTH} residues."
            )
        invalid_residues = set(clean_seq) - CANONICAL_AMINO_ACIDS
        if invalid_residues:
            raise ValueError(
                f"Protein sequence contains invalid non-canonical amino acid codes: {sorted(invalid_residues)}"
            )
        return clean_seq

    def _execute_with_backoff(
        self,
        method: str,
        url: str,
        payload: dict[str, Any],
    ) -> tuple[requests.Response, LatencyProfile]:
        """
        Executes HTTP request with explicit handling for HTTP 429 (Rate Limit)
        using exponential backoff and jitter. Enforces SSRF host validation and TLS verification.
        """
        SafeSanitizer.validate_outbound_url(url)
        headers = self._get_headers()
        attempt = 0
        total_retry_delay = 0.0

        while attempt <= self.max_retries:
            t_start = time.perf_counter()
            try:
                resp = self.session.request(
                    method=method,
                    url=url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout_seconds,
                    verify=True,
                    allow_redirects=False,
                )
                t_end = time.perf_counter()
                total_latency_ms = (t_end - t_start) * 1000.0

                # Check if rate-limited (429)
                if resp.status_code == 429:
                    attempt += 1
                    if attempt > self.max_retries:
                        return resp, LatencyProfile(
                            total_latency_ms=round(total_latency_ms, 2),
                            server_inference_ms=None,
                            network_overhead_ms=round(total_latency_ms, 2),
                            status_code=resp.status_code,
                            retries_count=attempt,
                            latency_source="http_429_exhausted",
                        )

                    retry_after_hdr = resp.headers.get("Retry-After")
                    if retry_after_hdr and retry_after_hdr.isdigit():
                        sleep_time = float(retry_after_hdr)
                    else:
                        sleep_time = self.backoff_factor * (
                            2**attempt
                        ) + random.Random().uniform(0.1, 0.6)

                    logger.warning(
                        "HTTP 429 Rate Limit encountered. Retrying attempt %d/%d after %.2fs...",
                        attempt,
                        self.max_retries,
                        sleep_time,
                    )
                    time.sleep(sleep_time)
                    total_retry_delay += sleep_time
                    continue

                server_inference_ms: float | None = None
                network_overhead_ms: float | None = None
                latency_source = "unknown"
                for hdr_key in [
                    "x-inference-time",
                    "nv-latency-ms",
                    "x-server-inference-time-ms",
                ]:
                    if hdr_key in resp.headers:
                        parsed_ms = _safe_finite_float(resp.headers[hdr_key])
                        if parsed_ms is not None and parsed_ms >= 0.0:
                            server_inference_ms = round(parsed_ms, 2)
                            network_overhead_ms = round(
                                max(0.0, total_latency_ms - parsed_ms), 2
                            )
                            latency_source = f"header:{hdr_key}"
                            break

                live_req_id: str | None = None
                if resp.status_code == 200:
                    raw_req_id = (
                        resp.headers.get("nvcf-reqid")
                        or resp.headers.get("x-nvcf-reqid")
                        or resp.headers.get("nv-request-id")
                        or resp.headers.get("x-request-id")
                        or resp.headers.get("request-id")
                    )
                    if isinstance(raw_req_id, str):
                        candidate = raw_req_id.strip()
                        if candidate and _NVCF_REQID_RE.match(candidate):
                            live_req_id = candidate

                latency_profile = LatencyProfile(
                    total_latency_ms=round(total_latency_ms, 2),
                    server_inference_ms=server_inference_ms,
                    network_overhead_ms=network_overhead_ms,
                    status_code=resp.status_code,
                    retries_count=attempt,
                    request_id=live_req_id,
                    latency_source=latency_source,
                )
                if resp.status_code == 202:
                    req_id = (
                        resp.headers.get("nvcf-reqid")
                        or resp.headers.get("x-nvcf-reqid")
                        or ""
                    ).strip()
                    if not req_id:
                        try:
                            req_id = str(resp.json().get("reqId", "")).strip()
                        except Exception:
                            req_id = ""
                    if req_id:
                        return self._poll_nvcf_status(
                            req_id,
                            initial_elapsed_ms=total_latency_ms,
                            retries_count=attempt,
                        )
                return resp, latency_profile

            except (requests.RequestException, requests.Timeout) as e:
                attempt += 1
                from bionemo_benchmark.infra.security_sentinel import SecretScrubber

                safe_err = SecretScrubber.scrub(str(e))
                if attempt > self.max_retries:
                    raise RuntimeError(
                        f"NIM upstream communication failed: {safe_err}"
                    ) from e
                sleep_time = self.backoff_factor * (2**attempt) + random.Random().uniform(
                    0.1, 0.5
                )
                logger.warning(
                    "Network error (%s) on attempt %d/%d. Retrying after %.2fs...",
                    safe_err,
                    attempt,
                    self.max_retries,
                    sleep_time,
                )
                time.sleep(sleep_time)

        raise RuntimeError(
            f"Exceeded max retries ({self.max_retries}) contacting NVIDIA NIM endpoint."
        )

    def _simulate_esm2_response(self, clean_seq: str, seq_len: int) -> ESM2Response:
        """Generates deterministic GPU TensorRT simulation profile for ESM-2."""
        hidden_dim = 1280
        seed_int = int.from_bytes(
            hashlib.sha256(clean_seq.encode("utf-8")).digest()[:8], "big"
        )
        rng = random.Random(seed_int)
        base_overhead_ms = rng.uniform(18.0, 32.0)
        inference_ms = base_overhead_ms + (seq_len * rng.uniform(0.045, 0.075))
        network_ms = rng.uniform(8.0, 16.0)
        total_ms = inference_ms + network_ms

        time.sleep(min(0.03, total_ms / 1000.0))

        latency = LatencyProfile(
            total_latency_ms=round(total_ms, 2),
            server_inference_ms=round(inference_ms, 2),
            network_overhead_ms=round(network_ms, 2),
            status_code=200,
            retries_count=0,
            latency_source="mock_simulation",
        )

        mock_embeddings: list[list[float]] = [
            [round(rng.gauss(0.0, 0.5), 4) for _ in range(hidden_dim)]
            for _ in range(min(seq_len, 4))
        ]
        full_embeddings = [
            mock_embeddings[i % len(mock_embeddings)] for i in range(seq_len)
        ]

        return ESM2Response(
            embeddings=full_embeddings,
            sequence_length=seq_len,
            hidden_dim=hidden_dim,
            latency=latency,
            model="nvidia/esm2-650m",
            is_mock=True,
            raw_response={
                "model": "nvidia/esm2-650m",
                "object": "list",
                "usage": {"prompt_tokens": seq_len, "total_tokens": seq_len},
            },
        )

    def get_esm2_embeddings(self, sequence: str) -> ESM2Response:
        """
        Queries NVIDIA NIM ESM-2 endpoint to generate per-residue embeddings.
        Supports live NIM REST endpoint, with graceful GPU profiling fallback
        if endpoint is retired on public cloud.
        """
        clean_seq = self.validate_protein_sequence(sequence)
        seq_len = len(clean_seq)

        if self.mock:
            return self._simulate_esm2_response(clean_seq, seq_len)

        # LIVE NIM API Execution
        payload = {
            "model": "nvidia/esm2-650m",
            "input": [clean_seq],
        }

        try:
            resp, latency = self._execute_with_backoff(
                method="POST",
                url=self.esm2_endpoint,
                payload=payload,
            )

            if resp.status_code == 200:
                data = resp.json()
                embeddings: list[list[float]] = []
                if (
                    "data" in data
                    and isinstance(data["data"], list)
                    and len(data["data"]) > 0
                ):
                    item = data["data"][0]
                    if "embedding" in item:
                        embeddings = item["embedding"]
                elif "embeddings" in data:
                    embeddings = data["embeddings"]

                actual_hidden_dim = (
                    len(embeddings[0])
                    if embeddings and isinstance(embeddings[0], list)
                    else 1280
                )
                return ESM2Response(
                    embeddings=embeddings,
                    sequence_length=seq_len,
                    hidden_dim=actual_hidden_dim,
                    latency=latency,
                    model=data.get("model", "nvidia/esm2-650m"),
                    is_mock=False,
                    raw_response=data,
                )
            else:
                logger.info(
                    "NIM ESM-2 endpoint [%d: %s]. Activating GPU TensorRT simulation profile for ESM-2 embeddings.",
                    resp.status_code,
                    resp.reason,
                )
                if _is_strict_mode():
                    raise RuntimeError(
                        f"NIM ESM-2 API returned HTTP {resp.status_code}. "
                        "Refusing to return simulated data in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                    )
                return self._simulate_esm2_response(clean_seq, seq_len)

        except Exception as e:
            scrubbed = SecretScrubber.scrub(str(e))
            logger.warning(
                "[SIMULATION FALLBACK] NIM ESM-2 network error (%s). Results will be SIMULATED.",
                scrubbed,
            )
            if _is_strict_mode():
                raise RuntimeError(
                    f"NIM ESM-2 network error: {scrubbed}. "
                    "Refusing to return simulated data in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                ) from e
            return self._simulate_esm2_response(clean_seq, seq_len)

    def _simulate_diffdock_response(
        self, ligand_smiles: str, num_poses: int
    ) -> DiffDockResponse:
        """Generates deterministic simulated docking poses with heuristic affinities."""
        seed_int = int.from_bytes(
            hashlib.sha256(ligand_smiles.encode("utf-8")).digest()[:8], "big"
        )
        rng = random.Random(seed_int)
        infer_ms = rng.uniform(110.0, 220.0)
        net_ms = rng.uniform(12.0, 25.0)
        total_ms = infer_ms + net_ms
        time.sleep(min(0.04, total_ms / 1000.0))

        latency = LatencyProfile(
            total_latency_ms=round(total_ms, 2),
            server_inference_ms=round(infer_ms, 2),
            network_overhead_ms=round(net_ms, 2),
            status_code=200,
            retries_count=0,
            latency_source="mock_simulation",
        )

        base_affinity = -7.5 - (seed_int % 30) / 10.0
        poses: list[DiffDockPose] = []
        for rank in range(1, num_poses + 1):
            conf = round(-0.4 - (rank * 0.15) + rng.uniform(-0.05, 0.05), 3)
            aff = round(base_affinity + (rank * 0.4) + rng.uniform(-0.2, 0.2), 2)
            rmsd = round((rank - 1) * 0.85 + rng.uniform(0.0, 0.3), 2)
            poses.append(
                DiffDockPose(
                    rank=rank,
                    confidence_score=conf,
                    predicted_affinity_kcal_mol=aff,
                    rmsd=rmsd,
                    sdf_data=f"# DiffDock Pose {rank}\n$$$$\n",
                )
            )

        return DiffDockResponse(
            poses=poses,
            num_poses=len(poses),
            top_affinity_kcal_mol=poses[0].predicted_affinity_kcal_mol
            if poses
            else -7.5,
            latency=latency,
            model="nvidia/diffdock",
            is_mock=True,
            raw_response={"status": "COMPLETED", "poses_generated": len(poses)},
        )

    def _poll_nvcf_status(
        self,
        req_id: str,
        initial_elapsed_ms: float = 0.0,
        retries_count: int = 0,
        max_polls: int = 12,
        poll_interval_s: float = 1.5,
    ) -> tuple[requests.Response, LatencyProfile]:
        """Polls NVIDIA NVCF HTTP 202 async completion status cleanly."""
        if not _NVCF_REQID_RE.match(req_id):
            raise ValueError(f"Invalid NVCF request ID format: {req_id!r}")
        status_url = f"{NVCF_STATUS_BASE_URL}/{req_id}"
        SafeSanitizer.validate_outbound_url(status_url)
        headers = self._get_headers()
        t0 = time.perf_counter()
        last_resp: requests.Response | None = None

        for _ in range(max_polls):
            time.sleep(poll_interval_s)
            resp = self.session.request(
                method="GET",
                url=status_url,
                headers=headers,
                timeout=self.timeout_seconds,
                verify=True,
                allow_redirects=False,
            )
            last_resp = resp
            if resp.status_code != 202:
                elapsed_ms = initial_elapsed_ms + (time.perf_counter() - t0) * 1000.0
                raw_live_req_id = (
                    resp.headers.get("nvcf-reqid")
                    or resp.headers.get("x-nvcf-reqid")
                    or resp.headers.get("nv-request-id")
                    or resp.headers.get("x-request-id")
                    or resp.headers.get("request-id")
                    or req_id
                )
                live_req_id = None
                if isinstance(raw_live_req_id, str):
                    candidate = raw_live_req_id.strip()
                    if candidate and _NVCF_REQID_RE.match(candidate):
                        live_req_id = candidate
                server_inference_ms: float | None = None
                network_overhead_ms: float | None = None
                latency_source = "unknown"
                for hdr_key in [
                    "x-inference-time",
                    "nv-latency-ms",
                    "x-server-inference-time-ms",
                ]:
                    if hdr_key in resp.headers:
                        parsed_ms = _safe_finite_float(resp.headers[hdr_key])
                        if parsed_ms is not None and parsed_ms >= 0.0:
                            server_inference_ms = round(parsed_ms, 2)
                            network_overhead_ms = round(
                                max(0.0, elapsed_ms - parsed_ms), 2
                            )
                            latency_source = f"header:{hdr_key}"
                            break
                return resp, LatencyProfile(
                    total_latency_ms=round(elapsed_ms, 2),
                    server_inference_ms=server_inference_ms,
                    network_overhead_ms=network_overhead_ms,
                    status_code=resp.status_code,
                    retries_count=retries_count,
                    request_id=live_req_id,
                    latency_source=latency_source,
                )

        if last_resp is None:
            raise RuntimeError(
                f"NVCF polling executed zero attempts for request {req_id!r}."
            )
        elapsed_ms = initial_elapsed_ms + (time.perf_counter() - t0) * 1000.0
        return last_resp, LatencyProfile(
            total_latency_ms=round(elapsed_ms, 2),
            server_inference_ms=None,
            network_overhead_ms=None,
            status_code=last_resp.status_code,
            retries_count=retries_count,
            request_id=req_id,
            latency_source="nvcf_polling_timeout",
        )

    def _simulate_genmol_response(self, smiles: str, num_molecules: int) -> GenMolResponse:
        variants = mutate_parent_scaffold(smiles, seed=42, max_variants=max(num_molecules, 1))
        if not variants:
            variants = [smiles]
        padded = [variants[i % len(variants)] for i in range(num_molecules)]
        mols = [{"smiles": smi, "score": round(max(0.1, 0.88 - idx * 0.03), 3)} for idx, smi in enumerate(padded)]
        return GenMolResponse(
            molecules=mols,
            num_molecules=len(mols),
            latency=LatencyProfile(
                total_latency_ms=28.4,
                server_inference_ms=21.0,
                network_overhead_ms=7.4,
                status_code=200,
                retries_count=0,
                latency_source="mock_simulation",
            ),
            model="nvidia/genmol",
            is_mock=True,
            raw_response={"molecules": mols},
        )

    def generate_genmol(
        self,
        smiles: str,
        num_molecules: int = 10,
        temperature: float = 1.5,
        scoring: str = "QED",
    ) -> GenMolResponse:
        """Calls NVIDIA NIM GenMol endpoint with deterministic bioisostere fallback."""
        if not smiles or len(smiles) > MAX_SMILES_LENGTH or Chem.MolFromSmiles(smiles) is None:
            raise ValueError("Invalid or oversized seed SMILES for GenMol.")
        target_count = max(1, min(int(num_molecules), 50))
        if self.mock:
            return self._simulate_genmol_response(smiles, target_count)

        payload = {
            "smiles": smiles,
            "num_molecules": target_count,
            "temperature": float(temperature),
            "scoring": scoring,
        }
        try:
            resp, latency = self._execute_with_backoff(
                method="POST",
                url=self.genmol_endpoint,
                payload=payload,
            )
            if resp.status_code == 200:
                data = resp.json()
                raw_mols = data.get("molecules", [])
                parsed: list[dict[str, Any]] = []
                if isinstance(raw_mols, list):
                    for entry in raw_mols:
                        if not isinstance(entry, dict):
                            continue
                        smi = str(entry.get("smiles") or entry.get("smi") or "").strip()
                        if smi and len(smi) <= MAX_SMILES_LENGTH and Chem.MolFromSmiles(smi) is not None:
                            parsed.append(
                                {
                                    "smiles": smi,
                                    "score": _safe_finite_float(entry.get("score")),
                                }
                            )
                if parsed:
                    return GenMolResponse(
                        molecules=parsed,
                        num_molecules=len(parsed),
                        latency=latency,
                        model="nvidia/genmol",
                        is_mock=False,
                        raw_response=data,
                    )
            if _is_strict_mode():
                raise RuntimeError(f"GenMol API returned HTTP {resp.status_code}.")
        except Exception as exc:
            scrubbed = SecretScrubber.scrub(str(exc))
            if _is_strict_mode():
                raise RuntimeError(f"GenMol request failed: {scrubbed}") from exc
            logger.warning("[SIMULATION FALLBACK] GenMol request failed: %s", scrubbed)
        return self._simulate_genmol_response(smiles, target_count)

    def _simulate_boltz2_response(self, clean_seq: str) -> Boltz2Response:
        pdb_lines = []
        for idx, aa in enumerate(clean_seq[:40], start=1):
            x = idx * 3.8
            pdb_lines.append(
                f"ATOM  {idx:5d}  CA  {aa} A{idx:4d}    {x:8.3f}{0.0:8.3f}{0.0:8.3f}  1.00 78.00           C"
            )
        pdb_lines.append("END")
        pdb_str = "\n".join(pdb_lines)
        mmcif_str = (
            "data_boltz2_mock\nloop_\n"
            "_atom_site.group_PDB\n_atom_site.id\n_atom_site.label_atom_id\n"
            "ATOM 1 CA\n"
        )
        return Boltz2Response(
            structure_mmcif=mmcif_str,
            structure_pdb=pdb_str,
            confidence_scores=[0.78],
            complex_plddt=0.78,
            ptm=0.74,
            affinity_ic50_um=None,
            latency=LatencyProfile(
                total_latency_ms=42.0,
                server_inference_ms=33.0,
                network_overhead_ms=9.0,
                status_code=200,
                retries_count=0,
                latency_source="mock_simulation",
            ),
            model="mit/boltz2",
            is_mock=True,
            raw_response={"complex_plddt": 0.78, "ptm": 0.74},
        )

    def predict_boltz2_complex(
        self,
        sequence: str,
        ligand_smiles: str,
        sampling_steps: int = 25,
        diffusion_samples: int = 1,
    ) -> Boltz2Response:
        """Calls NVIDIA NIM Boltz-2 endpoint with NVCF 202 polling & deterministic mock."""
        clean_seq = self.validate_protein_sequence(sequence)
        if not ligand_smiles or len(ligand_smiles) > MAX_SMILES_LENGTH or Chem.MolFromSmiles(ligand_smiles) is None:
            raise ValueError("Invalid or oversized ligand SMILES for Boltz-2.")
        if self.mock:
            return self._simulate_boltz2_response(clean_seq)

        payload = {
            "polymers": [{"id": "A", "molecule_type": "protein", "sequence": clean_seq}],
            "ligands": [{"id": "B", "smiles": ligand_smiles}],
            "sampling_steps": max(5, min(int(sampling_steps), 100)),
            "diffusion_samples": max(1, min(int(diffusion_samples), 5)),
        }
        try:
            resp, latency = self._execute_with_backoff(
                method="POST",
                url=self.boltz2_endpoint,
                payload=payload,
            )
            if resp.status_code == 200:
                data = resp.json()
                mmcif_str = ""
                pdb_str = ""
                structures = data.get("structures", [])
                if isinstance(structures, list):
                    for item in structures:
                        if not isinstance(item, dict):
                            continue
                        fmt = str(item.get("format", "")).lower()
                        body = str(item.get("structure", ""))
                        if fmt == "mmcif" and not mmcif_str:
                            mmcif_str = body
                        elif fmt == "pdb" and not pdb_str:
                            pdb_str = body
                raw_confs = data.get("confidence_scores", [])
                conf_scores: list[float] = []
                if isinstance(raw_confs, list):
                    for c in raw_confs:
                        val = _safe_finite_float(c)
                        if val is not None:
                            conf_scores.append(val)
                plddt = _safe_finite_float(data.get("complex_plddt"))
                if plddt is None and conf_scores:
                    plddt = conf_scores[0]
                ptm = _safe_finite_float(data.get("ptm"))
                ic50 = _safe_finite_float(data.get("affinity_ic50_um"))
                return Boltz2Response(
                    structure_mmcif=mmcif_str,
                    structure_pdb=pdb_str,
                    confidence_scores=conf_scores,
                    complex_plddt=plddt,
                    ptm=ptm,
                    affinity_ic50_um=ic50,
                    latency=latency,
                    model="mit/boltz2",
                    is_mock=False,
                    raw_response=data,
                )
            if _is_strict_mode():
                raise RuntimeError(f"Boltz-2 API returned HTTP {resp.status_code}.")
        except Exception as exc:
            scrubbed = SecretScrubber.scrub(str(exc))
            if _is_strict_mode():
                raise RuntimeError(f"Boltz-2 request failed: {scrubbed}") from exc
            logger.warning("[SIMULATION FALLBACK] Boltz-2 request failed: %s", scrubbed)
        return self._simulate_boltz2_response(clean_seq)

    def dock_complex(
        self,
        protein_sequence: str,
        ligand_smiles: str,
        protein_pdb: str | None = None,
        num_poses: int = 2,
    ) -> DiffDockResponse:
        """
        Queries NVIDIA NIM DiffDock endpoint for molecular docking pose generation.
        Live DiffDock reports raw SE(3) confidence logits (predicted_affinity_kcal_mol=None).
        """
        if not ligand_smiles or len(ligand_smiles) > MAX_SMILES_LENGTH:
            raise ValueError("Invalid or oversized ligand SMILES for DiffDock.")

        if self.mock:
            return self._simulate_diffdock_response(ligand_smiles, num_poses)

        pdb_text = (protein_pdb or "").strip()
        if not pdb_text or ("ATOM" not in pdb_text and "HETATM" not in pdb_text):
            raise RuntimeError(
                "Live DiffDock requires a valid 3D receptor PDB (protein_pdb); "
                "refusing silent fallback or synthetic 1D CA backbone fallback."
            )

        payload = {
            "protein": pdb_text,
            "ligand": ligand_smiles,
            "ligand_file_type": "txt",
            "num_poses": max(1, min(int(num_poses), 5)),
            "time_divisions": 20,
            "steps": 18,
        }

        try:
            resp, latency = self._execute_with_backoff(
                method="POST",
                url=self.diffdock_endpoint,
                payload=payload,
            )

            if resp.status_code == 200:
                data = resp.json()
                if data.get("status") == "success" and data.get("position_confidence"):
                    raw_conf = data.get("position_confidence", [])
                    confidences = (
                        raw_conf[0]
                        if raw_conf and isinstance(raw_conf[0], list)
                        else raw_conf
                    )
                    raw_sdf = data.get("ligand_positions", [])
                    sdf_chunks = (
                        raw_sdf[0]
                        if raw_sdf and isinstance(raw_sdf[0], list)
                        else raw_sdf
                    )
                    if not isinstance(confidences, list):
                        confidences = []
                    if not isinstance(sdf_chunks, list):
                        sdf_chunks = []

                    parsed_poses: list[DiffDockPose] = []
                    pose_pairs: list[tuple[float, str]] = []
                    for idx, conf in enumerate(confidences):
                        conf_val = _safe_finite_float(conf)
                        if conf_val is None:
                            continue
                        raw_chunk = sdf_chunks[idx] if idx < len(sdf_chunks) else ""
                        sdf_str = raw_chunk if isinstance(raw_chunk, str) else ""
                        pose_pairs.append((conf_val, sdf_str))
                    pose_pairs.sort(key=lambda item: item[0], reverse=True)
                    for pose_rank, (conf_val, sdf_str) in enumerate(pose_pairs, start=1):
                        parsed_poses.append(
                            DiffDockPose(
                                rank=pose_rank,
                                confidence_score=round(conf_val, 3),
                                predicted_affinity_kcal_mol=None,
                                rmsd=0.0,
                                sdf_data=sdf_str,
                            )
                        )

                    if parsed_poses:
                        logger.info(
                            "Live NVIDIA DiffDock success! Poses: %d, Top Conf: %.3f (affinity not estimated from logit)",
                            len(parsed_poses),
                            parsed_poses[0].confidence_score,
                        )
                        return DiffDockResponse(
                            poses=parsed_poses,
                            num_poses=len(parsed_poses),
                            top_affinity_kcal_mol=None,
                            latency=latency,
                            model="nvidia/mit/diffdock",
                            is_mock=False,
                            raw_response=data,
                        )
                    if _is_strict_mode():
                        raise RuntimeError(
                            "DiffDock returned empty or non-numeric position_confidence."
                        )
                    return self._simulate_diffdock_response(ligand_smiles, num_poses)
                else:
                    logger.warning(
                        "[SIMULATION FALLBACK] DiffDock API returned status '%s'. Results will be SIMULATED.",
                        data.get("status"),
                    )
                    if _is_strict_mode():
                        raise RuntimeError(
                            f"DiffDock returned unexpected status '{data.get('status')}'. "
                            "Refusing to return simulated data in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                        )
                    return self._simulate_diffdock_response(ligand_smiles, num_poses)
            else:
                logger.warning(
                    "[SIMULATION FALLBACK] DiffDock API returned HTTP %d. Results will be SIMULATED.",
                    resp.status_code,
                )
                if _is_strict_mode():
                    raise RuntimeError(
                        f"DiffDock API returned HTTP {resp.status_code}. "
                        "Refusing to return simulated data in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                    )
                return self._simulate_diffdock_response(ligand_smiles, num_poses)

        except Exception as e:
            scrubbed = SecretScrubber.scrub(str(e))
            logger.warning(
                "[SIMULATION FALLBACK] Live DiffDock request failed: %s. Results will be SIMULATED.",
                scrubbed,
            )
            if _is_strict_mode():
                raise RuntimeError(
                    f"DiffDock request failed: {scrubbed}. "
                    "Refusing to return simulated data in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                ) from e
            return self._simulate_diffdock_response(ligand_smiles, num_poses)

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 384,
        response_format: dict[str, Any] | None = None,
    ) -> ChatCompletionResponse:
        """
        Calls the NVIDIA Build / NIM OpenAI-compatible chat-completions endpoint.
        Never fabricates output or request IDs; when mock/offline/failing (non-strict),
        returns provenance='deterministic_fallback' with a scrubbed error reason.
        """
        target_model = (model or self.llm_model or DEFAULT_NIM_LLM_MODEL).strip()
        if not isinstance(messages, list) or not messages:
            raise ValueError("Chat messages must be a non-empty list of role/content dicts.")
        total_chars = 0
        normalized_messages: list[dict[str, str]] = []
        allowed_roles = {"system", "user", "assistant"}
        for msg in messages:
            if not isinstance(msg, dict):
                raise ValueError("Each chat message must be a dict.")
            role = str(msg.get("role", "")).strip()
            content = msg.get("content")
            if role not in allowed_roles or not isinstance(content, str) or not content.strip():
                raise ValueError(
                    "Each chat message requires role in {system,user,assistant} and non-empty string content."
                )
            total_chars += len(content)
            if total_chars > 24000:
                raise ValueError("Total chat prompt exceeds 24,000-character limit.")
            normalized_messages.append({"role": role, "content": content})

        if self.mock:
            if _is_strict_mode():
                raise RuntimeError(
                    "NIM chat completion is running in mock/offline mode. "
                    "Refusing deterministic fallback in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                )
            return ChatCompletionResponse(
                content="",
                model=target_model,
                latency=LatencyProfile(
                    total_latency_ms=0.0,
                    status_code=0,
                    request_id=None,
                    latency_source="deterministic_fallback",
                ),
                is_mock=True,
                provenance="deterministic_fallback",
                error="mock_mode",
            )

        payload: dict[str, Any] = {
            "model": target_model,
            "messages": normalized_messages,
            "temperature": max(0.0, min(float(temperature), 1.5)),
            "max_tokens": max(32, min(int(max_tokens), 2048)),
        }
        if response_format is not None:
            payload["response_format"] = response_format

        try:
            resp, latency = self._execute_with_backoff(
                method="POST",
                url=self.chat_endpoint,
                payload=payload,
            )
            if resp.status_code != 200:
                reason = SecretScrubber.scrub(f"HTTP {resp.status_code} ({resp.reason})")
                logger.warning(
                    "[DETERMINISTIC FALLBACK] NIM chat completion returned %s.",
                    reason,
                )
                if _is_strict_mode():
                    raise RuntimeError(
                        f"NIM chat completion returned {reason}. "
                        "Refusing deterministic fallback in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                    )
                return ChatCompletionResponse(
                    content="",
                    model=target_model,
                    latency=latency,
                    is_mock=True,
                    provenance="deterministic_fallback",
                    error=reason,
                )

            data = resp.json()
            choices = data.get("choices") if isinstance(data, dict) else None
            first_choice = choices[0] if isinstance(choices, list) and choices else None
            message = first_choice.get("message") if isinstance(first_choice, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or not content.strip():
                reason = "Malformed chat completion payload: missing message.content."
                if _is_strict_mode():
                    raise RuntimeError(reason)
                return ChatCompletionResponse(
                    content="",
                    model=target_model,
                    latency=latency,
                    is_mock=True,
                    provenance="deterministic_fallback",
                    error=reason,
                )

            usage_raw = data.get("usage") if isinstance(data, dict) else None
            usage = usage_raw if isinstance(usage_raw, dict) else {}
            model_name = str(data.get("model") or target_model).strip()
            has_req_id = bool(latency.request_id and latency.request_id.strip())
            if not has_req_id and _is_strict_mode():
                raise RuntimeError(
                    "NIM chat completion returned HTTP 200 without a verified upstream request ID. "
                    "Refusing unverified provenance in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                )
            return ChatCompletionResponse(
                content=content.strip(),
                model=model_name,
                latency=latency,
                is_mock=False,
                provenance="LIVE" if has_req_id else "LIVE_UNVERIFIED_ID",
                usage=usage,
                error=None,
                raw_response=data,
            )
        except Exception as exc:
            scrubbed = SecretScrubber.scrub(str(exc))
            logger.warning(
                "[DETERMINISTIC FALLBACK] NIM chat completion failed (%s).",
                scrubbed,
            )
            if _is_strict_mode():
                raise RuntimeError(
                    f"NIM chat completion failed: {scrubbed}. "
                    "Refusing deterministic fallback in STRICT mode (NIM_BENCHMARK_STRICT=1)."
                ) from exc
            return ChatCompletionResponse(
                content="",
                model=target_model,
                latency=LatencyProfile(
                    total_latency_ms=0.0,
                    status_code=0,
                    request_id=None,
                    latency_source="deterministic_fallback",
                ),
                is_mock=True,
                provenance="deterministic_fallback",
                error=scrubbed,
            )
