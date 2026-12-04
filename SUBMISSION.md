Submission Header: Problem 1 – High-Precision Bond Pricing Engine
Candidate Name: Bharathi N
Institution & Roll Identifier: College Of Engineering, Anna University & 2023103589
GitHub Repository Link: https://github.com/Bharathi-Nesan/Yubi-Challenge-Bharathi_N.git
Target Commit Hash: 3a457178d8d7ee02233afb007cd337d1cc144bcf

1. Problem Definition — The engine prices deterministic fixed-rate bullet bonds from validated terms and market data. “Price elasticity of demand” is interpreted as price sensitivity to yield: (dP/P)/(dy/y), not a microeconomic demand-curve estimate.

2. Solution Approach with use case — A user supplies bond CSV, market JSON, and a holiday calendar. The loader validates rows and logs malformed bonds; schedules are generated backward; flat yields use vectorized discounting and curves use interpolated zero rates. Results include prices, accrued interest, risk, and schedules. Decimal is the scalar reference; NumPy float64 serves throughput, with parity bounded to 1e-9. Twelve decimal places are retained for monetary outputs.

3. User Interface Design — `make run` installs pinned dependencies, prices the sample portfolio, runs tests/coverage, runs a 1k benchmark, and prints status. `bondengine price --bonds ... --market ... --out ...` writes `results.csv`, `cash_flows.csv`, `scenarios.csv`, `summary.json`, and `errors.csv`.

4. System Architecture & Technical Approach — Dirty price is Σ CFᵢ/(1+y/f)ⁿⁱ, with f coupon periods per year and nᵢ remaining coupon periods. Clean price = dirty − accrued. ACT/ACT ICMA uses actual days divided by reference-period days and coupon frequency; ISDA splits days by calendar year. Newton updates yₖ₊₁=yₖ−(P(yₖ)−P*)/P′(yₖ), using the analytic derivative; bracketed bisection guarantees convergence or raises `ConvergenceError`. Macaulay duration is Σ(tᵢPVᵢ)/P; modified duration divides by (1+y/f); convexity is Σ[PVᵢ nᵢ(nᵢ+1)]/[P f²(1+y/f)²]. Shock approximation is ΔP/P≈−DmodΔy+½C(Δy)². Dataclasses model terms and flows; convention dispatch is registry-based. Decimal preserves monetary identities while float64 arrays accelerate batch discounting.

5. Invariants, Concurrency & Edge Conditions — Tests cover 1,000 seeded bonds, Hypothesis round trips, clean+accrued=dirty, decreasing prices with increasing yield, positive convexity, par coupon bonds, price/yield recovery, and batch parity. Leap dates, EOM, odd stubs, adjusted dates, zero coupons, negative/near-zero/high yields, long maturities, malformed rows, stale data, and invalid settlements are included. Pricing is deterministic and synchronous; no shared mutable pricing state or random production path exists.

6. Empirical Benchmarks & Performance Metrics — Fixed seed 1729; rates sampled from [-0.5%, 12%]; random tenors 1–10 years; output includes CPU, Python, NumPy, OS, latency percentiles, and Newton iterations. Measured values are written by `make bench` to `output/benchmarks.json` and `output/benchmark_table.md`.

| N | Scalar bonds/s | Batch bonds/s | Speedup | Maximum price difference |
|---:|---:|---:|---:|---:|
| 1,000 | 738.8 | 2,965.1 | 4.01x | 5.46e-12 |
| 10,000 | 756.3 | 3,216.8 | 4.25x | 7.28e-12 |
| 100,000 | 724.3 | 3,511.7 | 4.85x | 7.96e-12 |

Environment: Python 3.12.10, NumPy 1.26.4, Windows 11, Intel64 Family 6 Model 190, 8 logical CPUs. Pricing latency p50/p95/p99 was 0.1660/0.4292/0.6836 ms; yield-solve latency was 0.9222/1.5462/2.3275 ms. Average Newton iterations: 3.00.

7. Trade-Off Analysis & Scalability Limits — Float64 is faster but not the monetary reference; a conservative error budget sends high-notional rows to the Decimal reference when needed to preserve 1e-9 absolute parity. Full schedules are held in memory, and Python date/calendar loops plus padded arrays are the first bottlenecks at 10× scale. Stream input/output in chunks, group batches by cash-flow length, cache immutable schedules, then shard independent bonds across processes. If profiling still identifies discounting as dominant, move the numeric kernel to Numba or Rust/PyO3 while preserving Decimal parity tests.

8. AI Assistance Audit Log (Mandatory)

- - **AI tools actually used:** Claude (claude.ai) for problem selection, requirements analysis, the build prompt, and sample test data; GitHub Copilot (Chat/Agent mode in VS Code) for code generation, tests, and benchmarks.
- **Prompts/tasks delegated:** module scaffolding (day-count registry, schedule, pricer, batch, CLI), the pytest/Hypothesis suite, the benchmark harness, and documentation drafts. I made the problem interpretation and convention choices, and reviewed every module before accepting it.
- **Changes accepted, modified, or rejected:** Accepted the registry-based day-count design and the Newton + bisection yield solver. Modified the batch path to route high-notional rows to the Decimal reference. Rejected a par-price test that used Following adjustment on a Saturday maturity (it wrongly expected exactly 100) and replaced it with an unadjusted reference case plus a separate calendar test.
- **Real bugs found and fixed:**
  1. *ACT/ACT ICMA discount time:* the generated pricer treated every future cash flow as exactly one coupon period apart, ignoring the fractional current period and stub lengths. The coupon = yield par test failed. Fix: discount exponent = fractional current period + cumulative accrual fractions of the remaining periods.
  2. *Decimal precision:* outputs carried 34 significant digits, but addition ran in the default 28-digit context, so clean + accrued ≠ dirty exactly. Fix: quantize all money outputs to 12 dp (ROUND_HALF_EVEN).
  3. *Batch parity:* float64 exceeded the 1e-9 parity target for million-unit face values. Fix: a per-row float64 error budget sends those rows to the Decimal pricer.
  4. *30/360 test expectation:* a wrong hand-computed value for Feb 29 → Mar 31. US Bond Basis gives 30/360 and 30E/360 gives 31/360; the test was corrected.
- **Evidence/tests used:** par-bond and yield→price→yield round-trip invariants, the exact clean + accrued = dirty test, Hypothesis property tests, and the seeded batch-vs-scalar parity test (max diff 7.96e-12).
