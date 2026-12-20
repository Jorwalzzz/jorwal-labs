"""
BioNeMo Benchmark Interactive Cockpit Server CLI entrypoint.
Delegates to bionemo_benchmark.server.app.
"""

from __future__ import annotations

from bionemo_benchmark.server.app import app
from bionemo_benchmark.server.app import main as _app_main
from bionemo_benchmark.server.routes_campaign import get_hardware_speedup_benchmark
from bionemo_benchmark.server.serializers import client_ip, sanitize_target_query

__all__ = [
    "app",
    "client_ip",
    "get_hardware_speedup_benchmark",
    "main",
    "sanitize_target_query",
]


def main(argv: list[str] | None = None) -> None:
    """Entry point for the BioNeMo Cockpit server CLI (`jorwal`, `jorwal-nim`)."""
    _app_main(argv)


if __name__ == "__main__":
    main()
