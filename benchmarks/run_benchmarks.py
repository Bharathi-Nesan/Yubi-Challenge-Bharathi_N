"""Reproducible throughput and latency benchmark for scalar and batch pricing."""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np

from benchmarks.generate import random_bonds
from bondengine.batch import price_batch
from bondengine.pricer import price_bond, yield_from_price


def _percentiles(samples: list[float]) -> dict[str, float]:
    values = np.asarray(samples, dtype=np.float64)
    return {
        "p50_ms": float(np.percentile(values, 50)),
        "p95_ms": float(np.percentile(values, 95)),
        "p99_ms": float(np.percentile(values, 99)),
    }


def _latency_metrics(seed: int, samples_count: int) -> dict[str, Any]:
    bond = random_bonds(1, seed)[0]
    settlement = date(2020, 3, 1)
    rate = Decimal("0.045")
    price_samples: list[float] = []
    for _ in range(samples_count):
        started = time.perf_counter()
        price_bond(bond, rate, settlement)
        price_samples.append((time.perf_counter() - started) * 1000)

    target = price_bond(bond, rate, settlement).dirty
    solve_samples: list[float] = []
    newton_counts: list[int] = []
    for _ in range(samples_count):
        diagnostics: dict[str, int] = {}
        started = time.perf_counter()
        yield_from_price(
            bond, target, settlement, initial_guess=Decimal("0.05"), diagnostics=diagnostics
        )
        solve_samples.append((time.perf_counter() - started) * 1000)
        newton_counts.append(diagnostics["newton_iterations"])
    return {
        "single_bond_pricing": _percentiles(price_samples),
        "price_to_yield": _percentiles(solve_samples),
        "average_newton_iterations": statistics.fmean(newton_counts),
        "latency_samples": samples_count,
    }


def _run_size(size: int, seed: int) -> dict[str, Any]:
    bonds = random_bonds(size, seed)
    rng = np.random.default_rng(seed)
    rates_array = rng.uniform(-0.005, 0.12, size)
    rates = {
        bond.identifier: Decimal(str(rate)) for bond, rate in zip(bonds, rates_array, strict=True)
    }
    settlement = date(2020, 3, 1)

    started = time.perf_counter()
    scalar_prices = [price_bond(bond, rates[bond.identifier], settlement).dirty for bond in bonds]
    scalar_seconds = time.perf_counter() - started

    started = time.perf_counter()
    batch_prices, errors = price_batch(bonds, rates, settlement)
    batch_seconds = time.perf_counter() - started
    if errors or len(batch_prices) != size:
        raise RuntimeError(f"batch benchmark failed: {len(errors)} errors for {size} bonds")
    max_difference = max(
        abs(float(scalar) - batch.dirty)
        for scalar, batch in zip(scalar_prices, batch_prices, strict=True)
    )
    if max_difference > 1e-9:
        raise AssertionError(f"batch/scalar parity failed: max difference {max_difference}")
    return {
        "bonds": size,
        "scalar_seconds": scalar_seconds,
        "batch_seconds": batch_seconds,
        "scalar_bonds_per_second": size / scalar_seconds,
        "batch_bonds_per_second": size / batch_seconds,
        "speedup": scalar_seconds / batch_seconds,
        "max_price_difference": max_difference,
        "seed": seed,
    }


def run(quick: bool = False, output_dir: Path = Path("output")) -> dict[str, Any]:
    seed = 1729
    sizes = [1_000] if quick else [1_000, 10_000, 100_000]
    size_results = [_run_size(size, seed) for size in sizes]
    latency = _latency_metrics(seed, 50 if quick else 250)
    report: dict[str, Any] = {
        "environment": {
            "cpu": platform.processor() or platform.machine(),
            "logical_cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "os": platform.platform(),
        },
        "seed": seed,
        "throughput": size_results,
        "latency": latency,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "benchmarks.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    table = [
        "| N bonds | Scalar bonds/s | Batch bonds/s | Speedup | Max |scalar-batch| |",
        "|---:|---:|---:|---:|---:|",
    ]
    for item in size_results:
        table.append(
            f"| {item['bonds']:,} | {item['scalar_bonds_per_second']:.1f} | "
            f"{item['batch_bonds_per_second']:.1f} | {item['speedup']:.2f}x | "
            f"{item['max_price_difference']:.3g} |"
        )
    table.extend(
        [
            "",
            f"Latency p50/p95/p99 (ms): price "
            f"{latency['single_bond_pricing']['p50_ms']:.4f}/"
            f"{latency['single_bond_pricing']['p95_ms']:.4f}/"
            f"{latency['single_bond_pricing']['p99_ms']:.4f}; yield solve "
            f"{latency['price_to_yield']['p50_ms']:.4f}/"
            f"{latency['price_to_yield']['p95_ms']:.4f}/"
            f"{latency['price_to_yield']['p99_ms']:.4f} ms.",
            f"Average Newton iterations: {latency['average_newton_iterations']:.2f}.",
            f"Environment: {report['environment']}.",
        ]
    )
    markdown = "\n".join(table) + "\n"
    (output_dir / "benchmark_table.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="run only the 1k smoke benchmark")
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    args = parser.parse_args()
    run(args.quick, args.output_dir)


if __name__ == "__main__":
    main()
