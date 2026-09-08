from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.utils import timezone

from apps.funds.models import FundCashBalance, FundPosition, FundUnitHolding
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import CashBalance
from apps.portfolio.engine import replay_ledger, value_portfolio
from poolfolio.decimal_utils import MONEY_STORAGE_QUANTUM, ZERO


@dataclass(frozen=True)
class InvariantResult:
    name: str
    passed: bool
    message: str


def check_accounting_invariants(
    *, as_of: datetime | None = None, tolerance: Decimal = Decimal("0.000000000000000001")
) -> tuple[InvariantResult, ...]:
    effective_time = as_of or timezone.now()
    valuation = value_portfolio(as_of=effective_time)
    state = valuation.state
    results: list[InvariantResult] = []

    member_total = sum((member.total_value for member in valuation.members.values()), start=ZERO)
    member_difference = member_total - valuation.total_value
    results.append(
        InvariantResult(
            name="member_values_equal_portfolio_nav",
            passed=abs(member_difference) <= tolerance,
            message=f"Member value difference: {member_difference}",
        )
    )

    percentage_total = sum(
        (member.ownership_percentage for member in valuation.members.values()), start=ZERO
    )
    expected_percentage = Decimal("100") if valuation.total_value > ZERO else ZERO
    percentage_difference = percentage_total - expected_percentage
    results.append(
        InvariantResult(
            name="ownership_percentages_total_100",
            passed=abs(percentage_difference) <= tolerance,
            message=f"Ownership percentage difference: {percentage_difference}",
        )
    )

    if as_of is None:
        projected_member_cash = {
            balance.member_id: balance.amount for balance in CashBalance.objects.all()
        }
        expected_member_cash = dict(state.member_cash)
        member_cash_matches = all(
            abs(projected_member_cash.get(member_id, ZERO) - amount) <= MONEY_STORAGE_QUANTUM
            for member_id, amount in expected_member_cash.items()
        )
        results.append(
            InvariantResult(
                name="member_cash_projection_matches_ledger",
                passed=member_cash_matches,
                message=(
                    "Member cash projection matches ledger replay"
                    if member_cash_matches
                    else "Member cash projection differs from ledger replay"
                ),
            )
        )

        projected_fund_cash = {
            balance.fund_id: balance.amount for balance in FundCashBalance.objects.all()
        }
        fund_cash_matches = all(
            abs(projected_fund_cash.get(fund_id, ZERO) - amount) <= MONEY_STORAGE_QUANTUM
            for fund_id, amount in state.fund_cash.items()
        )
        results.append(
            InvariantResult(
                name="fund_cash_projection_matches_ledger",
                passed=fund_cash_matches,
                message=(
                    "Fund cash projection matches ledger replay"
                    if fund_cash_matches
                    else "Fund cash projection differs from ledger replay"
                ),
            )
        )

        projected_positions = {
            position.fund_id: position.quantity for position in FundPosition.objects.all()
        }
        positions_match = all(
            projected_positions.get(fund_id, ZERO) == quantity
            for fund_id, quantity in state.fund_shares.items()
        )
        results.append(
            InvariantResult(
                name="security_projection_matches_ledger",
                passed=positions_match,
                message=(
                    "Security position projection matches ledger replay"
                    if positions_match
                    else "Security position projection differs from ledger replay"
                ),
            )
        )

        projected_units = {
            (holding.member_id, holding.fund_id): holding.units
            for holding in FundUnitHolding.objects.all()
        }
        expected_units = {key: units for key, units in state.member_units.items() if units}
        units_match = projected_units == expected_units
        results.append(
            InvariantResult(
                name="unit_projection_matches_ledger",
                passed=units_match,
                message=(
                    "Fund unit projection matches ledger replay"
                    if units_match
                    else "Fund unit projection differs from ledger replay"
                ),
            )
        )

        projected_cash_total = sum(projected_member_cash.values(), start=ZERO) + sum(
            projected_fund_cash.values(), start=ZERO
        )
        represented_cash_total = sum(state.member_cash.values(), start=ZERO) + sum(
            state.fund_cash.values(), start=ZERO
        )
        results.append(
            InvariantResult(
                name="represented_cash_reconciles",
                passed=(
                    abs(projected_cash_total - represented_cash_total)
                    <= MONEY_STORAGE_QUANTUM
                ),
                message=(
                    f"Represented cash difference: {projected_cash_total - represented_cash_total}"
                ),
            )
        )

    replay_ledger(as_of=effective_time, validate=True)
    results.append(
        InvariantResult(
            name="ledger_balances_are_nonnegative",
            passed=True,
            message="All replayed balances are nonnegative",
        )
    )
    return tuple(results)


def assert_accounting_invariants(*, as_of: datetime | None = None) -> None:
    failures = [result for result in check_accounting_invariants(as_of=as_of) if not result.passed]
    if failures:
        detail = "; ".join(f"{failure.name}: {failure.message}" for failure in failures)
        raise AccountingError(f"Accounting invariant failure: {detail}")
