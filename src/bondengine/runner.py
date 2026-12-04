"""One-command orchestration for sample pricing, tests, and smoke benchmarks."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from benchmarks.run_benchmarks import run as run_benchmarks
from bondengine.cli import run_price


def main() -> int:
    if run_price(
        Path("data/sample_bonds.csv"),
        Path("data/sample_market.json"),
        Path("output"),
        Path("data/holidays.csv"),
    ):
        return 1
    test_status = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=bondengine",
            "--cov-report=term-missing",
        ],
        check=False,
    )
    if test_status.returncode != 0:
        return test_status.returncode
    run_benchmarks(quick=True, output_dir=Path("output/quick-benchmark"))
    print("End-to-end run complete: sample pricing, tests, and quick benchmark passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
