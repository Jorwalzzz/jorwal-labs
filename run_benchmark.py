#!/usr/bin/env python3
"""
NVIDIA BioNeMo & NIM Inference Benchmark CLI Runner.
Delegates to modular bionemo_benchmark.cli.benchmark package.
"""

from __future__ import annotations

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(BASE_DIR, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bionemo_benchmark.cli.benchmark import (  # noqa: E402
    _build_ind_dossier_payload,
    _validate_output_dir,
    load_sample_complexes,
    logger,
    main,
    parse_args,
    print_ascii_header,
    print_results_table,
)

__all__ = [
    "BASE_DIR",
    "_build_ind_dossier_payload",
    "_validate_output_dir",
    "load_sample_complexes",
    "logger",
    "main",
    "parse_args",
    "print_ascii_header",
    "print_results_table",
]

if __name__ == "__main__":
    main()
