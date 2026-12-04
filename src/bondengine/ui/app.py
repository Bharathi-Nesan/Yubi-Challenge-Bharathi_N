"""Optional Streamlit UI backed exclusively by the bond engine's public API."""

from __future__ import annotations

import json
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import streamlit as st

from bondengine.analytics import analytics, shock_scenarios
from bondengine.batch import price_batch
from bondengine.calendar import BusinessCalendar
from bondengine.io import load_bonds
from bondengine.models import Bond, TermSheet
from bondengine.pricer import price_bond, yield_from_price
from bondengine.schedule import generate_schedule

_DAY_COUNTS = (
    "30/360",
    "30E/360",
    "ACT/360",
    "ACT/365F",
    "ACT/ACT-ICMA",
    "ACT/ACT-ISDA",
)
_BUSINESS_DAY_RULES = ("Following", "Modified Following", "Preceding", "Unadjusted")
_FREQUENCIES = (0, 1, 2, 4, 12)


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


def _selected_bond() -> tuple[Bond, date, Decimal]:
    today = date.today()
    with st.sidebar:
        st.header("Bond terms")
        identifier = st.text_input("Bond identifier", value="UI-BOND")
        face = st.number_input("Face value", min_value=0.01, value=100.0, step=10.0)
        frequency = st.selectbox("Coupon frequency (per year)", _FREQUENCIES, index=2)
        coupon_rate = st.number_input(
            "Coupon rate (%)",
            min_value=0.0,
            max_value=100.0,
            value=0.0 if frequency == 0 else 5.0,
            step=0.25,
            disabled=frequency == 0,
        )
        issue_date = st.date_input("Issue date", value=today - timedelta(days=365 * 5))
        maturity_date = st.date_input("Maturity date", value=today + timedelta(days=365 * 5))
        settlement_date = st.date_input("Settlement date", value=today)
        day_count = st.selectbox("Day-count convention", _DAY_COUNTS, index=4)
        business_day_rule = st.selectbox(
            "Business-day rule", _BUSINESS_DAY_RULES, index=0
        )
        yield_percent = st.number_input(
            "Yield (%)", min_value=-99.0, max_value=1000.0, value=4.0, step=0.25
        )
    bond = Bond(
        identifier=identifier,
        face=_decimal(face),
        terms=TermSheet(
            issue_date=issue_date,
            maturity_date=maturity_date,
            coupon_rate=Decimal(0) if frequency == 0 else _decimal(coupon_rate) / 100,
            frequency=frequency,
            day_count=day_count,
            business_day_convention=business_day_rule,
        ),
    )
    return bond, settlement_date, _decimal(yield_percent) / 100


def _show_pricing(bond: Bond, settlement: date, yield_rate: Decimal) -> None:
    result = price_bond(bond, yield_rate, settlement)
    risk = analytics(bond, yield_rate, settlement)
    metrics = (
        ("Clean price", result.clean),
        ("Dirty price", result.dirty),
        ("Accrued interest", result.accrued),
        ("Macaulay duration", risk.macaulay_duration),
        ("Modified duration", risk.modified_duration),
        ("Convexity", risk.convexity),
        ("DV01", risk.dv01),
        ("Price elasticity", risk.elasticity),
    )
    columns = st.columns(4)
    for index, (label, value) in enumerate(metrics):
        columns[index % len(columns)].metric(label, f"{value:,.8f}")


def _show_single_bond(bond: Bond, settlement: date, yield_rate: Decimal) -> None:
    st.subheader("Single Bond Pricer")
    try:
        _show_pricing(bond, settlement, yield_rate)
    except (ValueError, ArithmeticError) as exc:
        st.error(f"Cannot price this bond: {exc}")


def _show_yield_solver(bond: Bond, settlement: date) -> None:
    st.subheader("Price → Yield solver")
    with st.form("yield_solver"):
        target_price = st.number_input("Target price", min_value=0.01, value=100.0, step=1.0)
        clean_price = st.checkbox("Target is a clean price")
        submitted = st.form_submit_button("Solve yield")
    if submitted:
        diagnostics: dict[str, int] = {}
        try:
            solved = yield_from_price(
                bond,
                _decimal(target_price),
                settlement,
                clean=clean_price,
                diagnostics=diagnostics,
            )
            st.success(f"Solved yield: {solved * 100:.10f}%")
            newton_iterations = diagnostics.get("newton_iterations", 0)
            bisection_iterations = diagnostics.get("bisection_iterations", 0)
            total_iterations = newton_iterations + bisection_iterations
            st.caption(
                f"Solver iterations: {total_iterations} "
                f"(Newton: {newton_iterations}; bisection: {bisection_iterations})"
            )
        except (ValueError, ArithmeticError) as exc:
            st.error(f"Unable to solve yield: {exc}")


def _show_schedule(bond: Bond) -> None:
    st.subheader("Cash-flow schedule")
    try:
        flows = generate_schedule(bond)
        st.dataframe(
            [
                {
                    "Payment date": flow.payment_date.isoformat(),
                    "Accrual start": flow.accrual_start.isoformat(),
                    "Accrual end": flow.accrual_end.isoformat(),
                    "Accrual fraction": str(flow.accrual_fraction),
                    "Coupon": str(flow.coupon_amount),
                    "Principal": str(flow.principal),
                    "Total": str(flow.amount),
                }
                for flow in flows
            ],
            use_container_width=True,
        )
    except (ValueError, ArithmeticError) as exc:
        st.error(f"Unable to generate schedule: {exc}")


def _show_yield_curve(bond: Bond, settlement: date, yield_rate: Decimal) -> None:
    st.subheader("Price–yield curve")
    shock_bp = st.slider("Selected yield shock (bp)", -200, 200, 0, step=10)
    try:
        shocks = tuple(
            Decimal(step) / Decimal(10_000)
            for step in range(10, 201, 10)
        )
        scenario_rows: list[dict[str, float]] = []
        selected_scenario: dict[str, Decimal] | None = None
        for scenario in shock_scenarios(bond, yield_rate, settlement, shocks):
            scenario_yield = yield_rate + scenario.shock
            scenario_rows.append(
                {
                    "Yield (%)": float(scenario_yield * 100),
                    "Exact reprice": float(scenario.exact_price),
                    "Duration + convexity": float(scenario.second_order_price),
                }
            )
            if scenario.shock == Decimal(shock_bp) / Decimal(10_000):
                selected_scenario = {
                    "exact": scenario.exact_price,
                    "approximation": scenario.second_order_price,
                }
        base_price = price_bond(bond, yield_rate, settlement).dirty
        scenario_rows.append(
            {
                "Yield (%)": float(yield_rate * 100),
                "Exact reprice": float(base_price),
                "Duration + convexity": float(base_price),
            }
        )
        st.line_chart(
            scenario_rows,
            x="Yield (%)",
            y=["Exact reprice", "Duration + convexity"],
        )
        if shock_bp == 0:
            exact = approximation = base_price
        elif selected_scenario is not None:
            exact = selected_scenario["exact"]
            approximation = selected_scenario["approximation"]
        else:
            st.error(f"Unable to calculate the selected {shock_bp} bp shock.")
            return
        columns = st.columns(2)
        columns[0].metric("Exact price at selected shock", f"{exact:,.8f}")
        columns[1].metric("Duration + convexity estimate", f"{approximation:,.8f}")
    except (ValueError, ArithmeticError) as exc:
        st.error(f"Unable to build the price–yield curve: {exc}")


def _show_batch() -> None:
    st.subheader("Batch pricing")
    uploaded = st.file_uploader("Upload a bond CSV", type=("csv",))
    yield_percent = st.number_input(
        "Flat yield for all uploaded bonds (%)", min_value=-99.0, value=4.0, step=0.25
    )
    settlement = st.date_input("Batch settlement date", value=date.today(), key="batch_settlement")
    if uploaded is None:
        st.info("Upload a bond CSV using the project bond input columns.")
        return
    try:
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_path = Path(temporary_directory) / "uploaded_bonds.csv"
            upload_path.write_bytes(uploaded.getvalue())
            bonds, parse_errors = load_bonds(upload_path)
        rate = _decimal(yield_percent) / 100
        results, pricing_errors = price_batch(
            bonds,
            {bond.identifier: rate for bond in bonds},
            settlement,
            BusinessCalendar(),
        )
        result_rows = [
            {
                "id": item.identifier,
                "clean": item.clean,
                "dirty": item.dirty,
                "accrued": item.accrued,
                "yield": float(rate),
            }
            for item in results
        ]
        st.dataframe(result_rows, use_container_width=True)
        if result_rows:
            st.download_button(
                "Download results CSV",
                data=_csv_bytes(result_rows),
                file_name="bond_batch_results.csv",
                mime="text/csv",
            )
        else:
            st.info("No bonds were successfully priced.")
        errors: list[dict[str, str]] = [
            {"row": row["row"], "id": row["id"], "error": row["error"]}
            for row in parse_errors
        ]
        errors.extend(
            {"row": "", "id": item.identifier, "error": item.error}
            for item in pricing_errors
        )
        if errors:
            st.warning("Some rows could not be priced.")
            st.dataframe(errors, use_container_width=True)
    except (OSError, ValueError, ArithmeticError) as exc:
        st.error(f"Unable to process uploaded CSV: {exc}")


def _csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    import csv
    import io

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _show_benchmarks() -> None:
    st.subheader("Benchmarks")
    benchmark_path = Path("output/benchmarks.json")
    if not benchmark_path.is_file():
        st.info("No benchmark report found. Run `make bench` to generate it.")
        return
    try:
        payload = json.loads(benchmark_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        st.error(f"Unable to read benchmark report: {exc}")
        return
    if isinstance(payload, list):
        st.dataframe(payload, use_container_width=True)
    else:
        st.json(payload)


def main() -> None:
    st.set_page_config(page_title="Bond Pricing Engine", page_icon="📈", layout="wide")
    st.title("Bond Pricing Engine")
    try:
        bond, settlement, yield_rate = _selected_bond()
    except (ValueError, ArithmeticError) as exc:
        st.error(f"Invalid bond input: {exc}")
        return

    tabs = st.tabs(
        (
            "Single Bond Pricer",
            "Price → Yield",
            "Cash-flow Schedule",
            "Price–yield Curve",
            "Batch Mode",
            "Benchmarks",
        )
    )
    with tabs[0]:
        _show_single_bond(bond, settlement, yield_rate)
    with tabs[1]:
        _show_yield_solver(bond, settlement)
    with tabs[2]:
        _show_schedule(bond)
    with tabs[3]:
        _show_yield_curve(bond, settlement, yield_rate)
    with tabs[4]:
        _show_batch()
    with tabs[5]:
        _show_benchmarks()


if __name__ == "__main__":
    main()
