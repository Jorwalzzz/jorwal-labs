"""
Packaged CLI entrypoints for the JORWAL BioNeMo Benchmark & Cockpit suite.
"""

from __future__ import annotations

from bionemo_benchmark.cli.benchmark import main as benchmark_main
from bionemo_benchmark.cli.serve import main as serve_main

__all__ = [
    "benchmark_main",
    "serve_main",
]
