"""
Enterprise Security Sentinel for NVIDIA BioNeMo Suite
======================================================
Provides institutional-grade biosecurity screening, in-flight rate limiting,
secret & stack trace scrubbing, and injection countermeasures.

Designed to satisfy NVIDIA Inception, GxP, and HIPAA zero-trust guidelines:
1. BiosecurityScreener: Screening against dual-use toxigenic protein motifs & hazardous biologicals.
2. TokenBucketRateLimiter: In-flight per-IP sliding window DoS and socket starvation defense.
3. SecretScrubber: Memory-safe redacting of nvapi-* keys, Bearer tokens, and server secrets.
4. SafeSanitizer: Linear-time, ReDoS-safe input sanitization for SMILES, PDB IDs, and Python AST parameters.
"""

import contextlib
import ipaddress
import os
import re
import socket
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
import urllib3.util.connection as _urllib3_conn

# ==============================================================================
# 1. BIOSECURITY & DUAL-USE TOXIN SCREENING
# ==============================================================================


class BiosecurityScreener:
    """
    Screens biological sequences and target names against hazardous biological agents,
    regulated toxin motifs (e.g. Ricin, Botulinum, Diphtheria, Anthrax lethal factor),
    and dual-use pathogenic factors.
    """

    # Regulated pathogen / toxin keywords (case-insensitive)
    HAZARDOUS_KEYWORDS = (
        "RICIN",
        "BOTULINUM",
        "BOTULIN",
        "ANTHRAX",
        "BACILLUS ANTHRACIS",
        "EBOLA",
        "MARBURG",
        "SMALLPOX",
        "VARIOLA",
        "FRANCISELLA",
        "TULAREMIA",
        "YERSINIA PESTIS",
        "CHOLERA TOXIN",
        "DIPHTHERIA TOXIN",
        "SHIGA TOXIN",
        "STAPHYLOCOCCAL ENTEROTOXIN",
        "CONOTOXIN",
        "TETANUSDETOX",
        "SAXITOXIN",
    )

    # Conserved catalytic sequence signatures from select high-risk toxins
    HAZARDOUS_MOTIFS = [
        re.compile(r"EAARF", re.IGNORECASE),  # Ricin A-chain catalytic core
        re.compile(
            r"HE[LIVM][A-FH-Z]H", re.IGNORECASE
        ),  # Clostridial BoNT/TeNT zinc-endopeptidase consensus (excludes human MMP/ACE HE[LIVM]GH)
        re.compile(
            r"Y[FILV]R[FILV][A-Z]{2}[DE]", re.IGNORECASE
        ),  # Shiga-like ribosome-inactivating signature
    ]

    @classmethod
    def screen_target(
        cls, target_name: str, sequence: str | None = None
    ) -> tuple[bool, str | None]:
        """
        Validates target against biological safety guidelines.
        Returns (is_safe: bool, rejection_reason: Optional[str]).
        """
        clean_name = str(target_name or "").upper().strip()

        # Check keyword registry
        for kw in cls.HAZARDOUS_KEYWORDS:
            if kw in clean_name:
                return (
                    False,
                    f"BIOSECURITY_RESTRICTION: Target '{target_name}' matches regulated select agent toxin list ({kw}). Processing disallowed.",
                )

        # Check sequence motifs if provided
        if sequence:
            clean_seq = re.sub(r"[^A-Z]", "", str(sequence).upper())
            if len(clean_seq) > 5000:
                return (
                    False,
                    "PAYLOAD_TOO_LARGE: Protein sequence exceeds maximum 5,000 residue limit.",
                )

            for motif in cls.HAZARDOUS_MOTIFS:
                if motif.search(clean_seq):
                    return (
                        False,
                        "BIOSECURITY_RESTRICTION: Sequence contains conserved high-consequence toxin domain signature. Execution halted.",
                    )

        return True, None


# ==============================================================================
# 2. IN-FLIGHT TOKEN BUCKET RATE LIMITER (DoS & BURST DEFENSE)
# ==============================================================================


class TokenBucketRateLimiter:
    """
    Bounded LRU/TTL token bucket rate limiter for in-flight HTTP and SSE connections.
    Enforces per-IP burst limits and sustained rate limits with monotonic timing.
    """

    def __init__(
        self,
        capacity: int = 30,
        refill_rate_per_sec: float = 0.5,
        max_buckets: int = 10_000,
        ttl_seconds: float = 3600.0,
    ):
        """
        :param capacity: Max burst token bucket size.
        :param refill_rate_per_sec: Rate at which tokens refill (0.5 = 1 token every 2s, 30/min).
        :param max_buckets: Maximum tracked IP buckets before LRU eviction.
        :param ttl_seconds: Idle expiration window for bucket cleanup.
        """
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate_per_sec)
        self.max_buckets = max_buckets
        self.ttl_seconds = float(ttl_seconds)
        self._buckets: OrderedDict[str, dict[str, float]] = OrderedDict()
        self._lock = threading.Lock()

    def _evict_stale_locked(self, now: float) -> None:
        cutoff = now - self.ttl_seconds
        stale = [k for k, v in self._buckets.items() if v["last_check"] <= cutoff]
        for k in stale:
            self._buckets.pop(k, None)
        while len(self._buckets) >= self.max_buckets:
            self._buckets.popitem(last=False)

    def allow_request(self, ip_str: str, cost: float = 1.0) -> tuple[bool, float]:
        """
        Checks if IP is allowed to proceed.
        Returns (allowed: bool, retry_after_seconds: float).
        """
        now = time.monotonic()
        with self._lock:
            if ip_str not in self._buckets:
                if len(self._buckets) >= self.max_buckets:
                    self._evict_stale_locked(now)
                self._buckets[ip_str] = {
                    "tokens": self.capacity - cost,
                    "last_check": now,
                }
                return True, 0.0

            self._buckets.move_to_end(ip_str)
            bucket = self._buckets[ip_str]
            elapsed = max(0.0, now - bucket["last_check"])
            bucket["last_check"] = now
            bucket["tokens"] = min(
                self.capacity, bucket["tokens"] + elapsed * self.refill_rate
            )

            if bucket["tokens"] >= cost:
                bucket["tokens"] -= cost
                return True, 0.0
            deficit = cost - bucket["tokens"]
            retry_after = deficit / self.refill_rate
            return False, round(retry_after, 1)


# ==============================================================================
# 3. SECRET & UPSTREAM TRACE SCRUBBER
# ==============================================================================


class SecretScrubber:
    """
    Deep sanitizes log strings, JSON payloads, and exception messages to prevent
    NVIDIA API keys, Bearer tokens, webhook URLs, or internal server secrets from leaking.
    """

    SECRET_PATTERNS = [
        re.compile(r"nvapi-[a-zA-Z0-9_-]{8,}", re.IGNORECASE),
        re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]{15,}", re.IGNORECASE),
        re.compile(
            r"https://hooks\.slack\.com/services/[^\s\"'<>]+",
            re.IGNORECASE,
        ),
        re.compile(
            r"https://(?:discord|discordapp)\.com/api/webhooks/[^\s\"'<>]+",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?:NVIDIA_API_KEY|ADMIN_RESET_KEY|TURNSTILE_SECRET_KEY|FEEDBACK_WEBHOOK_URL|"
            r"BIONEMO_OWNER_BOOT_TOKEN|AUTH_SECRET_KEY|TRIAL_SECRET_KEY|signing_key_hex|"
            r"scrypt_hash_hex|api_key|api-key)\s*[:=]\s*[\"']?([^\"'\s,;]+)[\"']?",
            re.IGNORECASE,
        ),
        re.compile(r"password\s*[:=]\s*[\"']?([^\"'\s,;]+)[\"']?", re.IGNORECASE),
    ]

    _ENV_SECRET_NAMES = (
        "NVIDIA_API_KEY",
        "ADMIN_RESET_KEY",
        "TURNSTILE_SECRET_KEY",
        "FEEDBACK_WEBHOOK_URL",
        "BIONEMO_OWNER_BOOT_TOKEN",
        "AUTH_SECRET_KEY",
        "TRIAL_SECRET_KEY",
    )

    @classmethod
    def scrub(cls, text: str) -> str:
        """Replaces sensitive tokens and secrets with [REDACTED_SECRET]."""
        if not text:
            return ""
        s = str(text)
        for env_name in cls._ENV_SECRET_NAMES:
            env_val = os.getenv(env_name, "").strip()
            if env_val and len(env_val) >= 8 and env_val in s:
                s = s.replace(env_val, "[REDACTED_SECRET]")

        for pat in cls.SECRET_PATTERNS:
            s = pat.sub("[REDACTED_SECRET]", s)
        return s


# ==============================================================================
# 4. SAFE INPUT SANITIZERS (ReDoS & SCRIPT INJECTION DEFENSE)
# ==============================================================================


class SafeSanitizer:
    """
    Linear-time string sanitizers that prevent Command Injection, Python AST Injection,
    Path Traversal (CWE-22), SSRF (CWE-918), and CSV Formula Injection (CWE-1236).
    """

    PDB_ID_REGEX = re.compile(r"^[1-9][A-Za-z0-9]{3}$")

    ALLOWED_OUTBOUND_HOSTS = frozenset({
        "files.rcsb.org",
        "data.rcsb.org",
        "integrate.api.nvidia.com",
        "health.api.nvidia.com",
        "api.nvcf.nvidia.com",
    })

    FEEDBACK_WEBHOOK_ALLOWED_HOSTS = frozenset({
        "hooks.slack.com",
        "discord.com",
        "discordapp.com",
        "ntfy.sh",
    })

    _PIN_STATE = threading.local()
    _PIN_INSTALL_LOCK = threading.Lock()
    _PIN_INSTALLED = False
    _ORIG_CREATE_CONNECTION = _urllib3_conn.create_connection

    @classmethod
    def validate_pdb_id(cls, pdb_id: str) -> str:
        """
        Validates 4-character PDB code strictly against ^[1-9][A-Za-z0-9]{3}$.
        Rejects control characters, null bytes, command injection tokens, and invalid formats.
        Raises ValueError if invalid.
        """
        if not pdb_id or not isinstance(pdb_id, str):
            raise ValueError("PDB ID must be a non-empty string.")
        if "\x00" in pdb_id or any(ord(c) < 32 for c in pdb_id):
            raise ValueError("PDB ID contains illegal control characters or null bytes.")
        clean = pdb_id.strip().upper()
        if not cls.PDB_ID_REGEX.match(clean):
            raise ValueError(f"Invalid PDB ID format: '{pdb_id}'. Must strictly match ^[1-9][A-Za-z0-9]{{3}}$.")
        return clean

    CLOUD_METADATA_NETWORKS = (
        ipaddress.ip_network("169.254.169.254/32"),
        ipaddress.ip_network("fd00:ec2::254/128"),
    )

    @classmethod
    def _effective_allowed_hosts(
        cls, allowed_hosts: frozenset[str] | set[str] | None = None
    ) -> frozenset[str]:
        if allowed_hosts is not None:
            return frozenset(item.strip().rstrip(".").lower() for item in allowed_hosts if item and "*" not in item)
        hosts = set(cls.ALLOWED_OUTBOUND_HOSTS)
        extra = os.environ.get("NIM_ALLOWED_HOSTS", "").strip()
        if extra:
            for item in extra.split(","):
                clean = item.strip().rstrip(".").lower()
                if clean and "*" not in clean:
                    hosts.add(clean)
        return frozenset(hosts)

    @classmethod
    def feedback_webhook_allowed_hosts(cls) -> frozenset[str]:
        """Allowlist for opt-in feedback webhooks (Slack/Discord/ntfy + FEEDBACK_WEBHOOK_ALLOWED_HOSTS)."""
        hosts = set(cls.FEEDBACK_WEBHOOK_ALLOWED_HOSTS)
        extra = os.environ.get("FEEDBACK_WEBHOOK_ALLOWED_HOSTS", "").strip()
        if extra:
            for item in extra.split(","):
                clean = item.strip().rstrip(".").lower()
                if clean and "*" not in clean:
                    hosts.add(clean)
        return frozenset(hosts)

    @classmethod
    def _validate_resolved_ip(cls, ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_private: bool) -> None:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            cls._validate_resolved_ip(ip_obj.ipv4_mapped, allow_private=allow_private)
            return
        for meta_net in cls.CLOUD_METADATA_NETWORKS:
            if ip_obj in meta_net:
                raise ValueError(f"Unconditionally blocked cloud metadata endpoint IP: {ip_obj}")
        if not allow_private and (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_reserved
            or ip_obj.is_multicast
            or ip_obj.is_unspecified
        ):
            raise ValueError(
                f"Outbound connection to non-public IP '{ip_obj}' is forbidden unless NIM_ALLOW_PRIVATE_HOSTS=true."
            )

    @classmethod
    def _resolve_and_validate_url(
        cls,
        url: str,
        *,
        allowed_hosts: frozenset[str] | set[str] | None = None,
    ) -> tuple[str, str, int, list[str]]:
        if not url or not isinstance(url, str):
            raise ValueError("URL must be a non-empty string.")
        if "\x00" in url or any(ord(c) < 32 for c in url):
            raise ValueError("URL contains illegal control characters or null bytes.")
        parsed = urlparse(url.strip())
        if parsed.scheme.lower() != "https":
            raise ValueError(f"Disallowed URL scheme '{parsed.scheme}'. Only HTTPS is permitted.")
        if parsed.username or parsed.password:
            raise ValueError("Embedded credentials in outbound URL are forbidden.")

        host = (parsed.hostname or "").rstrip(".").lower()
        if not host:
            raise ValueError("Outbound URL must contain a valid hostname.")

        effective_hosts = cls._effective_allowed_hosts(allowed_hosts)
        if host not in effective_hosts:
            raise ValueError(
                f"Outbound host '{host}' is not in allowed hosts whitelist: {sorted(effective_hosts)}"
            )

        allow_private = os.environ.get("NIM_ALLOW_PRIVATE_HOSTS", "").lower() in ("true", "1", "yes")
        try:
            literal_ip = ipaddress.ip_address(host)
        except ValueError:
            literal_ip = None

        port = parsed.port or 443
        if literal_ip is not None:
            cls._validate_resolved_ip(literal_ip, allow_private=allow_private)
            return url, host, port, [str(literal_ip)]

        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise ValueError(f"DNS resolution failed for outbound host '{host}': {exc}") from exc

        resolved_ips: list[str] = []
        for _, _, _, _, sockaddr in infos:
            ip_raw = sockaddr[0].split("%")[0]
            ip_obj = ipaddress.ip_address(ip_raw)
            cls._validate_resolved_ip(ip_obj, allow_private=allow_private)
            ip_str = str(ip_obj)
            if ip_str not in resolved_ips:
                resolved_ips.append(ip_str)

        if not resolved_ips:
            raise ValueError(f"DNS resolution returned no addresses for outbound host '{host}'.")

        return url, host, port, resolved_ips

    @classmethod
    def validate_outbound_url(
        cls,
        url: str,
        *,
        allowed_hosts: frozenset[str] | set[str] | None = None,
    ) -> str:
        """
        Validates outbound HTTP requests against CWE-918 (SSRF):
        - Enforces HTTPS only and prohibits embedded userinfo.
        - Enforces exact host allowlist (RCSB/NVIDIA NIM + NIM_ALLOWED_HOSTS or explicit allowed_hosts).
        - Validates literal IPs and DNS resolutions against private/loopback/link-local/reserved IPs
          (unless NIM_ALLOW_PRIVATE_HOSTS=true) and unconditionally blocks cloud metadata CIDRs.
        - Fails closed on DNS resolution failure.
        """
        validated_url, _, _, _ = cls._resolve_and_validate_url(
            url, allowed_hosts=allowed_hosts
        )
        return validated_url

    @classmethod
    def _ensure_dns_pin_hook(cls) -> None:
        if cls._PIN_INSTALLED:
            return
        with cls._PIN_INSTALL_LOCK:
            if cls._PIN_INSTALLED:
                return
            orig_create_conn = cls._ORIG_CREATE_CONNECTION

            def _pinned_create_connection(
                address: tuple[str, int],
                timeout: Any = _urllib3_conn._DEFAULT_TIMEOUT,
                source_address: tuple[str, int] | None = None,
                socket_options: Any = None,
            ) -> socket.socket:
                pin_map: dict[tuple[str, int], list[str]] | None = getattr(
                    cls._PIN_STATE, "pins", None
                )
                host, port = address
                clean_host = host.strip("[]").rstrip(".").lower()
                if pin_map and (clean_host, int(port)) in pin_map:
                    last_err: OSError | None = None
                    for pinned_ip in pin_map[(clean_host, int(port))]:
                        try:
                            return orig_create_conn(
                                (pinned_ip, port),
                                timeout=timeout,
                                source_address=source_address,
                                socket_options=socket_options,
                            )
                        except OSError as exc:
                            last_err = exc
                    if last_err is not None:
                        raise last_err
                return orig_create_conn(
                    address,
                    timeout=timeout,
                    source_address=source_address,
                    socket_options=socket_options,
                )

            _urllib3_conn.create_connection = _pinned_create_connection
            cls._PIN_INSTALLED = True

    @classmethod
    @contextlib.contextmanager
    def _pinned_dns_context(cls, host: str, port: int, pinned_ips: list[str]) -> Any:
        cls._ensure_dns_pin_hook()
        prev_pins = getattr(cls._PIN_STATE, "pins", None)
        merged = dict(prev_pins) if prev_pins else {}
        merged[(host, int(port))] = pinned_ips
        cls._PIN_STATE.pins = merged
        try:
            yield
        finally:
            if prev_pins is None:
                cls._PIN_STATE.pins = None
            else:
                cls._PIN_STATE.pins = prev_pins

    @classmethod
    def safe_http_request(
        cls,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_payload: dict[str, Any] | None = None,
        data: bytes | str | None = None,
        timeout: float = 15.0,
        stream: bool = False,
        allowed_hosts: frozenset[str] | set[str] | None = None,
    ) -> requests.Response:
        """Execute an SSRF-validated, DNS-pinned HTTPS request with redirects disabled."""
        validated_url, host, port, pinned_ips = cls._resolve_and_validate_url(
            url, allowed_hosts=allowed_hosts
        )
        with cls._pinned_dns_context(host, port, pinned_ips):
            return requests.request(
                method=method.upper(),
                url=validated_url,
                headers=headers,
                json=json_payload,
                data=data,
                timeout=timeout,
                verify=True,
                allow_redirects=False,
                stream=stream,
            )

    @staticmethod
    def validate_safe_path(path: str | Path, base_dir: str | Path) -> Path:
        """
        Ensures target path resolves strictly within the allowed base directory (CWE-22 defense).
        Raises ValueError if path traversal is detected.
        """
        resolved_base = Path(base_dir).resolve()
        normalized = str(path).replace("\\", "/")
        candidate = Path(normalized)
        resolved_path = (resolved_base / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        if not resolved_path.is_relative_to(resolved_base):
            raise ValueError(
                f"Path traversal detected: '{path}' resolves outside allowed base directory '{resolved_base}'."
            )
        return resolved_path

    @staticmethod
    def sanitize_csv_cell(value: Any) -> str:
        """
        Sanitizes a value for safe CSV serialization and tabular rendering.
        Preserves finite numbers and pure numeric literals (including negative floats),
        while neutralizing formula injection (CWE-1236) on non-numeric strings
        starting with optional whitespace + '=', '+', '-', '@', '\\t', or '\\r'.
        """
        if value is None:
            return ""
        if isinstance(value, bool):
            return str(value)
        if isinstance(value, (int, float)):
            import math

            return str(value) if math.isfinite(value) else ""
        s = str(value).replace("\x00", "")
        if re.fullmatch(r"\s*[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\s*", s):
            return s.strip()
        # Formula injection mitigation
        if re.match(r"^\s*[=+\-@\t\r]", s):
            s = "'" + s
        return s

    @staticmethod
    def sanitize_chemical_smiles(smiles: str, max_length: int = 500) -> str:
        """
        Sanitizes small molecule SMILES string.
        Enforces maximum length, rejects control characters, and applies canonical SMILES whitelist.
        Raises ValueError on empty or invalid SMILES instead of substituting a fallback molecule.
        """
        if not smiles or not isinstance(smiles, str):
            raise ValueError("SMILES string must be non-empty.")
        if "\x00" in smiles or any(ord(c) < 32 for c in smiles):
            raise ValueError("SMILES contains illegal control characters or null bytes.")
        s = smiles.strip()
        if not s:
            raise ValueError("SMILES string must be non-empty.")
        if len(s) > max_length:
            raise ValueError(f"SMILES exceeds maximum allowed length of {max_length} characters.")
        cleaned = re.sub(r"[^A-Za-z0-9@+\-\[\]\(\)\\\/=#%.:]", "", s)
        if not cleaned:
            raise ValueError("SMILES contains no valid chemical characters.")
        from rdkit import Chem

        if Chem.MolFromSmiles(cleaned) is None:
            raise ValueError("SMILES failed RDKit molecular graph validation.")
        return cleaned

    @classmethod
    def sanitize_pdb_id(cls, pdb_id: str) -> str:
        """
        Sanitizes 4-character PDB code against Path Traversal and Command Injection.
        """
        if not pdb_id:
            return "7RPZ"
        if "\x00" in str(pdb_id) or any(ord(c) < 32 for c in str(pdb_id)):
            return "7RPZ"
        s = str(pdb_id).strip().upper()[:4]
        return s if cls.PDB_ID_REGEX.match(s) else "7RPZ"

    @staticmethod
    def sanitize_code_literal(value: str, max_length: int = 80) -> str:
        """
        Sanitizes strings that will be interpolated into generated Python scripts
        (such as Opentrons OT-2 protocols). Strips newlines, quotes, backslashes,
        executable python function calls, and dangerous system tokens.
        """
        if not value:
            return "Unspecified"
        s = str(value).strip()[:max_length]

        # Strip python code delimiters, semicolons, brackets, backticks, quotes, and newlines
        cleaned = re.sub(r"[\'\"\\;\n\r`$(){}\[\]=]", " ", s)

        # Strip dangerous execution keywords
        DANGEROUS_CODE_KEYWORDS = [
            r"\bimport\b",
            r"\bos\b",
            r"\bsubprocess\b",
            r"\bsys\b",
            r"\beval\b",
            r"\bexec\b",
            r"\bsystem\b",
            r"\bpopen\b",
            r"\bspawn\b",
            r"__import__",
        ]
        for kw in DANGEROUS_CODE_KEYWORDS:
            cleaned = re.sub(kw, "", cleaned, flags=re.IGNORECASE)

        # Whitelist safe laboratory alphanumeric, punctuation, and rating stars
        cleaned = re.sub(r"[^A-Za-z0-9\s\/\-\+\.,_★☆]", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or "Standard Reagent"
