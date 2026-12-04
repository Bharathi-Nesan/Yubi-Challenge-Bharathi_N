import json
import subprocess
from pathlib import Path

import pytest

from bondengine.cli import main, run_price
from bondengine.runner import main as run_all


def _write_inputs(tmp_path: Path, market: dict[str, object]) -> tuple[Path, Path]:
    bonds_path = tmp_path / "bonds.csv"
    bonds_path.write_text(
        "id,issue_date,maturity_date,coupon_rate,frequency,day_count,business_day_convention\n"
        "B1,2024-01-01,2026-01-01,0.04,2,30/360,Unadjusted\n",
        encoding="utf-8",
    )
    market_path = tmp_path / "market.json"
    market_path.write_text(json.dumps(market), encoding="utf-8")
    return bonds_path, market_path


def test_curve_only_cli_path_and_missing_yield_errors(tmp_path) -> None:
    bonds_path, market_path = _write_inputs(
        tmp_path,
        {
            "as_of": "2024-01-01",
            "settlement_date": "2024-01-02",
            "curve": {"tenors": ["1", "3"], "zero_rates": ["0.03", "0.04"]},
        },
    )
    output = tmp_path / "curve_out"
    assert run_price(bonds_path, market_path, output) == 0
    assert (output / "results.csv").read_text(encoding="utf-8").count("B1") == 1

    bonds_path, market_path = _write_inputs(
        tmp_path,
        {"as_of": "2024-01-01", "settlement_date": "2024-01-02"},
    )
    assert run_price(bonds_path, market_path, tmp_path / "missing_yield") == 1


def test_cli_main_reports_file_errors(tmp_path, capsys) -> None:
    code = main(
        [
            "price",
            "--bonds",
            str(tmp_path / "missing.csv"),
            "--market",
            str(tmp_path / "missing.json"),
            "--out",
            str(tmp_path / "out"),
        ]
    )
    assert code == 2
    assert "bondengine:" in capsys.readouterr().err


def test_runner_orders_phases_and_propagates_failures(monkeypatch) -> None:
    import bondengine.runner as runner

    calls: list[str] = []
    monkeypatch.setattr(runner, "run_price", lambda *args: calls.append("price") or 0)
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda args, check: calls.append("tests") or subprocess.CompletedProcess(args, 0),
    )
    monkeypatch.setattr(runner, "run_benchmarks", lambda **kwargs: calls.append("benchmark"))
    assert run_all() == 0
    assert calls == ["price", "tests", "benchmark"]

    monkeypatch.setattr(runner, "run_price", lambda *args: 1)
    assert run_all() == 1

    monkeypatch.setattr(runner, "run_price", lambda *args: 0)
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda args, check: subprocess.CompletedProcess(args, int(pytest.ExitCode.TESTS_FAILED)),
    )
    assert run_all() == int(pytest.ExitCode.TESTS_FAILED)
