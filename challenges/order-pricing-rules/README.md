# order-pricing-rules — author notes (not shipped to candidates)

**Domain:** checkout pricing: money arithmetic, coupons, tax, payload validation.

## Seeded defects

| Criterion | Defect in `starter/` | Example |
|-----------|----------------------|---------|
| AC2 | Money computed with `float` and rounded with `f"{x:.2f}"` (binary floats, round-half-even on ties). | 12.50 × 9% = 1.125 → **1.12** instead of 1.13. |
| AC3 | Tax computed on the pre-discount subtotal; total = subtotal + tax − discount. | $100 with a $20 coupon at 10% tax → tax 10.00 instead of 8.00. |
| AC4 | `max_discount` ignored for percent coupons. | "50% up to $30" on $200 gives $100 off. |
| AC6 | `isinstance(q, int) and q <= 999`: accepts 0, negatives and **booleans** (`True` is an `int`). | `quantity: true` reaches the warehouse. |

AC1, AC5 and AC7 pass on the starter: they pin behaviour a candidate must not
break while refactoring (eligibility rules, collecting *all* validation errors
with their paths).

## Notes on expected values

The expected amounts in tests were computed by hand from the written rules,
not by running the reference solution (which would make the tests circular).
Tie cases were chosen by checking where `float` formatting and
`Decimal.quantize(ROUND_HALF_UP)` actually disagree.

During authoring, `taskforge verify` caught a real defect in the first
reference solution (a zero discount returned as `Decimal('0')` rather than
`Decimal('0.00')`), and a test whose failure message didn't explain the
defect. Both were fixed before the challenge verified.
