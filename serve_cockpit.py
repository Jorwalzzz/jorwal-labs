"""
BioNeMo Benchmark Interactive Cockpit Server launcher.
Delegates to modular bionemo_benchmark.cli.serve package.
"""

from __future__ import annotations

import os
import sys

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_DIR = os.path.join(_BASE_DIR, "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from bionemo_benchmark.cli.serve import (  # noqa: E402
    app,
    client_ip,
    get_hardware_speedup_benchmark,
    main,
    sanitize_target_query,
)

__all__ = [
    "app",
    "client_ip",
    "get_hardware_speedup_benchmark",
    "main",
    "sanitize_target_query",
]

if __name__ == "__main__":
    main()
