# Notes for the live defense

## Decisions

- The scalar pricing and yield-solving path uses `Decimal`; output prices and accrued interest are rounded half-even to 12 decimal places. This makes the clean/dirty/accrued identity exact at the exposed monetary precision. The NumPy batch path uses `float64` and is checked against the scalar path within `1e-9`.
- Cash-flow dates are generated backward from maturity. Accrual dates stay contractual/unadjusted; business-day rules adjust payment dates only. This avoids changing coupon accrual because a payment date falls on a weekend.
- Coupon frequencies are encoded as periods per year: `0` for zero coupon, then `1`, `2`, `4`, or `12`. Zero-coupon bonds still use annual yield compounding for pricing exponents.
- Actual/Actual ICMA needs a coupon reference period and frequency. Schedule generation and pricing supply those references, including for front/back stub periods; a plain date pair without the bond's coupon context is inherently insufficient for ICMA.
- The zero curve is interpreted as nominal annual zero rates compounded at the bond's coupon frequency. Tenor interpolation is linear in zero rates, with flat endpoint extrapolation.
- Market data freshness is judged relative to its stated settlement date, not the wall clock, so historical test inputs remain deterministic. The default accepted age is seven calendar days.
- Flat-yield rows use the NumPy batch path for price output. Analytics use the Decimal scalar path. Curve-only rows use curve pricing and report an equivalent flat yield solved from dirty price.
- Python 3.11 is the declared target. The workspace did not have Python 3.11 installed; local tests ran with Python 3.12.10, and the Docker image is pinned to Python 3.11.9.

## Corrections made from observed tests

- A first par-price test used Following adjustment and a Saturday maturity date. The result was below par because the maturity cash flow moved two days later. The reference invariant now uses Unadjusted dates; the calendar-adjustment case remains tested separately.
- Initial Decimal output had 34 significant digits, while external Decimal addition used the default 28-digit context, so clean plus accrued did not compare exactly to dirty. Quantizing the three money outputs to 12 decimal places fixed the exposed identity.
- The original ICMA discount-time calculation treated each future flow like one coupon interval. A round-trip/par test exposed the error; pricing now counts the fractional current period plus each remaining schedule accrual fraction.
- The US 30/360 end-February expectation was corrected after the hand calculation: Feb 29 to Mar 31 is 30/360 under US Bond Basis and 31/360 under 30E/360.
- The first 1k benchmark exceeded the absolute 1e-9 scalar-parity target for million-unit notionals. The batch path now estimates a conservative float64 error budget and uses the Decimal reference only for rows whose budget would exceed 0.25e-9; ordinary rows remain vectorized.

## Scope and extension points

- Only fixed-rate bullet bonds are implemented. Amortizing products can be added by representing principal amortization in `CashFlow.principal`; floating coupons can implement a coupon-generation strategy; callable bonds need an option/early-exercise model beyond deterministic discounting.
- Ex-coupon handling is intentionally basic: configured days before the adjusted payment date subtract that coupon from accrued interest. Market-specific ex-coupon conventions can replace `_accrued_interest` without changing the pricing interface.
- Batch pricing handles invalid instruments individually and returns structured errors. The CLI writes those errors to `output/errors.csv` and continues valid rows.
- The current engine is synchronous and in-memory. At 10x input size, Python schedule construction and padded cash-flow arrays become the first bottlenecks; see `SUBMISSION.md` for a staged scale-out plan.

## Things to verify during a live defense

- Confirm the target deployment's exact zero-rate compounding convention; some desks prefer continuous or annual compounding independent of bond coupon frequency.
- Confirm whether market staleness should be measured in business days and/or against a trusted valuation date.
- Ask whether a long first stub should be inferred from a supplied first coupon date or represented by an explicit stub-type field.
