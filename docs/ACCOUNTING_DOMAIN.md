# Accounting domain specification

## Economic model

One real brokerage account is represented by member-owned general cash plus one internal Fund for
each active security series. A Fund owns actual security shares and its own cash. Members own
internal Fund units. Security shares and internal units are separate quantities and must never be
substituted for one another.

For Fund $f$ at time $t$:

$$
\operatorname{NAV}_{f,t} = q_{f,t}p_{f,t} + c_{f,t} + r_{f,t} - l_{f,t}
$$

where $q$ is actual security quantity, $p$ is the latest valid historical security price, $c$ is
Fund cash, $r$ is receivables, and $l$ is liabilities. Version 1 posts settled amounts directly to
Fund cash; the formula reserves explicit receivable and liability balances for future extensions.

For outstanding internal units $U_{f,t} > 0$:

$$
u_{f,t} = \frac{\operatorname{NAV}_{f,t}}{U_{f,t}}
$$

A member owning $U_{m,f,t}$ units has value $U_{m,f,t}u_{f,t}$. A new Fund series starts at exactly
`1.000000000000` per internal unit. A closed series is retained; reopening the same security creates
a new series starting at 1.

## Decimal policy

- Monetary amounts and prices: 28 digits, 8 decimal places in storage.
- Security shares and internal units: 48 digits, 24 decimal places in storage.
- Internal unit NAV: 48 digits, 24 decimal places in storage.
- NAV and ratios: computed under a 50-digit local Decimal context.
- No accounting operation accepts or constructs a Python `float`.
- Calculations are not rounded before persistence unless they exceed the declared database scale.
- Display helpers quantize money to cents and detailed quantities to 12 decimal places.

## Event semantics

Amounts and quantities supplied by services are non-negative. Replay applies the signs in this
table. A reversal applies the exact inverse effect of its referenced event.

| Event | Member cash | Fund cash | Actual shares | Member units | External flow |
| --- | ---: | ---: | ---: | ---: | ---: |
| `EXTERNAL_DEPOSIT` | `+cash` | 0 | 0 | 0 | deposit `+cash` |
| `EXTERNAL_WITHDRAWAL` | `-cash` | 0 | 0 | 0 | withdrawal `+cash` |
| `FUND_SUBSCRIPTION` | `-cash` | `+cash` | 0 | `+units` | 0 |
| `FUND_REDEMPTION` | `+cash` | `-cash` | 0 | `-units` | 0 |
| `SECURITY_BUY` | 0 | `-settled purchase cash` | `+shares` | 0 | 0 |
| `SECURITY_SELL` | 0 | `+settled sale cash` | `-shares` | 0 | 0 |
| `DIVIDEND` | 0 | `+cash` | 0 | 0 | 0 |
| Fund `FEE` / `TAX` | 0 | `-cash` | 0 | 0 | 0 |
| Member `FEE` / `TAX` | `-cash` | 0 | 0 | 0 | 0 |
| Member `TRANSFER` | source `-cash`, target `+cash` | 0 | 0 | 0 | 0 |
| `STOCK_SPLIT` | 0 | 0 | signed quantity delta | 0 | 0 |

`SECURITY_BUY` and `SECURITY_SELL` change a Fund's asset composition, not its beneficial ownership.
Dividends retained in a Fund and Fund-level costs change NAV without changing units.

EUR trade cash settles to cents and is stored explicitly on the event. Share quantity, execution
price, internal units, and NAV retain their higher precision. Historical events without an explicit
settlement amount replay using `shares * price +/- fee` for backward compatibility.

## Subscription rule

All allocations in one operation use one pre-operation unit NAV:

$$
\Delta U_m = \frac{A_m}{u_{f,t^-}}
$$

The service resolves the historical security price first, calculates NAV exactly once, validates
every member allocation, and only then appends subscription rows. Contributor rows are never
processed at successively recalculated NAVs. Consequently, adding capital changes assets and units
proportionally and does not transfer gains between old and new investors.

For a first Fund position, $u_{f,t^-}$ is the Fund's initial unit NAV. For an existing Fund holding
shares, valuation requires a price snapshot at or before the transaction timestamp. An explicitly
entered historical valuation is stored as a `PriceSnapshot` before finalization. Missing valuation
data rejects the operation.

## Ordering and atomicity

A composite purchase is one database transaction:

1. Validate member cash, allocation total, historical valuation, quantities, and currency.
2. Calculate one pre-subscription NAV.
3. Append one subscription event per funding member.
4. Append the security purchase event and fee effect.
5. Rebuild current projections from the complete ledger.

Any failure rolls back every row. Similar atomic groups cover switches, proportional distributions,
and batch reversals.

## Corrections and audit

Finalized events are immutable. An event can be reversed once. The reversal records who created it,
when it took effect, why, and which event it offsets. Composite operations are reversed as complete
groups. Replacement facts are a new group, preserving the complete chain.

## External performance flows

Only external deposits and withdrawals affect net contributions:

$$
\operatorname{NetContributions}_m = D_m - W_m
$$

$$
\operatorname{SimpleProfit}_m = V_m + W_m - D_m
$$

Cash-to-Fund subscriptions, redemptions, switches, trades, and dividend reinvestment are internal
movements and never become external performance flows.

## Required invariants

1. Member values sum to total portfolio NAV.
2. Ownership percentages sum to 100% when total NAV is positive.
3. A subscription at pre-operation NAV does not change existing owners' value.
4. Price changes alter values proportionally without changing units.
5. A correctly priced stock split changes shares but not NAV, units, or member value.
6. Security sales do not change internal units.
7. Internal transfers do not affect external flow totals.
8. Retained dividends raise Fund NAV without issuing units.
9. Fund fees lower NAV without changing units.
10. Replaying immutable events reproduces every current projection.
11. Member cash, Fund cash, shares, and units cannot become negative through normal services.
12. Total represented brokerage cash equals member general cash plus all Fund cash.

When an operation lacks enough information for a deterministic allocation, it is rejected. The
application never guesses an owner or silently books a reconciliation difference.
