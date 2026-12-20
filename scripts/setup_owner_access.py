#!/usr/bin/env python3
"""
Agentic BioNeMo - Workstation Owner Access Provisioning Utility

Provisions a machine-bound Owner Access credential record stored strictly outside
the repository directory (%LOCALAPPDATA%\\bionemo-nim\\owner_auth.json).

Security Invariants:
- Zero secrets printed to console or written to repository files.
- Bound to the current machine's Windows MachineGuid SHA-256 fingerprint.
- Protected by user-only ACLs (icacls on Windows / chmod 0600 on POSIX).
- Cryptography: hashlib.scrypt (16-byte random salt) + secrets.token_hex(32) signing key.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

# Add project root to sys.path so standalone invocation resolves src package
ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_owner_security():
    src_path = str(ROOT_DIR / "src")
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    from bionemo_benchmark.infra.owner_security import (
        apply_strict_file_acls,
        get_machine_guid_fingerprint,
        get_owner_auth_path,
        hash_password,
    )

    return (
        apply_strict_file_acls,
        get_machine_guid_fingerprint,
        get_owner_auth_path,
        hash_password,
    )


def provision_owner_credentials(
    owner_id: str | None = None,
    password: str | None = None,
    target_path: Path | None = None,
) -> int:
    """Provisions owner credentials, writes file, and sets strict ACLs."""
    (
        apply_strict_file_acls,
        get_machine_guid_fingerprint,
        get_owner_auth_path,
        hash_password,
    ) = _load_owner_security()
    print("=" * 72)
    print(" BioNeMo Cockpit - Machine-Bound Localhost Owner Provisioning")
    print("=" * 72)

    # 1. Hardware Fingerprint Validation
    guid_fingerprint = get_machine_guid_fingerprint()
    if not guid_fingerprint:
        print("\n[ERROR] Unable to retrieve hardware MachineGuid fingerprint on this system.")
        print("Owner Access Mode requires a stable Windows MachineGuid or valid machine identifier.")
        return 1

    print(f"\n[HARDWARE LOCK] MachineGuid SHA-256: {guid_fingerprint[:16]}...{guid_fingerprint[-8:]}")

    # 2. Interactive Credential Gathering (if not passed programmatically)
    if not owner_id:
        try:
            owner_id = input("\nEnter Owner Identifier (e.g. jorwal): ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nAborted.")
            return 1

    if not owner_id or len(owner_id) > 100:
        print("[ERROR] Owner Identifier must be 1-100 characters.")
        return 1

    if not password:
        try:
            p1 = getpass.getpass("Enter Owner Password: ")
            if len(p1) < 8:
                print("[ERROR] Password must be at least 8 characters long.")
                return 1
            p2 = getpass.getpass("Confirm Owner Password: ")
            if p1 != p2:
                print("[ERROR] Passwords do not match.")
                return 1
            password = p1
        except (KeyboardInterrupt, EOFError):
            print("\nAborted.")
            return 1

    if len(password) < 8:
        print("[ERROR] Password must be at least 8 characters long.")
        return 1

    # 3. Cryptographic derivation (stdlib scrypt + random signing key)
    print("\n[COMPUTING] Deriving scrypt hash (N=16384, r=8, p=1, dklen=64)...")
    salt_hex, hash_hex = hash_password(password)
    signing_key_hex = secrets.token_hex(32)

    # 4. Resolve Target Storage Destination
    out_path = target_path or get_owner_auth_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    record = {
        "owner_id": owner_id,
        "machine_guid_hash": guid_fingerprint,
        "salt_hex": salt_hex,
        "scrypt_hash_hex": hash_hex,
        "signing_key_hex": signing_key_hex,
        "created_at": int(os.environ.get("SOURCE_DATE_EPOCH", "0")) or None,
    }

    # 5. Atomic write (0o600 via mkstemp) and ACL application without pre-unlink race
    fd, tmp_name = tempfile.mkstemp(prefix=".owner_auth_", dir=str(out_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2)
        os.replace(tmp_path, out_path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise

    apply_strict_file_acls(out_path)

    print("\n[SUCCESS] Owner Access Mode configured successfully!")
    print(f"  - Storage Path: {out_path}")
    print(f"  - Owner ID:     {owner_id}")
    print(f"  - Hardware Bind: {guid_fingerprint[:16]}...")
    print("  - Permissions:  Restricted to current user only")
    print("  - Repo Secrets: ZERO (stored entirely outside repository)")
    print("=" * 72)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision machine-bound Owner Access Mode credentials.")
    parser.add_argument("--owner-id", help="Owner Identifier (non-interactive)")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read Owner Password securely from standard input (recommended for automation)",
    )
    parser.add_argument(
        "--password",
        help="Deprecated: Owner Password via CLI argument (exposes secret in process list; prefer --password-stdin)",
    )
    parser.add_argument("--path", help="Override output path (for testing)")
    args = parser.parse_args()

    password = args.password
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    elif args.password is not None:
        print(
            "[WARNING] --password exposes secrets in process listings; prefer --password-stdin or interactive prompt.",
            file=sys.stderr,
        )

    custom_path = Path(args.path).resolve() if args.path else None
    return provision_owner_credentials(
        owner_id=args.owner_id,
        password=password,
        target_path=custom_path,
    )


if __name__ == "__main__":
    sys.exit(main())
