from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.funds.models import Fund, FundStatus, FundUnitHolding
from apps.funds.services import close_fund
from apps.ledger.exceptions import AccountingError, MissingHistoricalPrice
from apps.ledger.models import EventType, LedgerEvent
from apps.ledger.services import (
    FundingAllocation,
    buy_investment,
    buy_security_from_fund_cash,
    record_account_wide_cost_pro_rata,
    record_dividend,
    record_external_deposit,
    record_external_withdrawal,
    record_fee,
    record_stock_split,
    redeem_from_fund,
    reverse_event_group,
    sell_security,
    subscribe_many,
    switch_investment,
    transfer_member_cash,
)
from apps.members.models import Member
from apps.portfolio.engine import value_portfolio
from apps.portfolio.invariants import check_accounting_invariants
from apps.portfolio.projections import rebuild_derived_balances
from apps.securities.models import Security, SecurityType
from apps.securities.services import record_price

D = Decimal
START = datetime(2025, 1, 1, 10, tzinfo=UTC)
DEFAULT_INVESTMENT_AMOUNT = D("10000")
DEFAULT_SECURITY_PRICE = D("100")


@pytest.fixture
def members():
    return {
        name: Member.objects.create(name=name) for name in ("Father", "Mother", "Brother", "Me")
    }


@pytest.fixture
def security():
    return Security.objects.create(
        ticker="VWRL",
        name="Vanguard FTSE All-World ETF",
        security_type=SecurityType.ETF,
    )


def create_invested_fund(
    member,
    security,
    *,
    amount=DEFAULT_INVESTMENT_AMOUNT,
    price=DEFAULT_SECURITY_PRICE,
):
    record_external_deposit(member=member, amount=amount, timestamp=START)
    return buy_investment(
        security=security,
        share_quantity=amount / price,
        security_price=price,
        allocations=[FundingAllocation(member, amount)],
        timestamp=START,
    ).fund


@pytest.mark.django_db
def test_member_values_and_percentages_reconcile_to_portfolio(members, security):
    father = members["Father"]
    mother = members["Mother"]
    fund = create_invested_fund(father, security)
    later = START + timedelta(days=1)
    record_price(security=security, price=D("150"), timestamp=later)
    record_external_deposit(member=mother, amount=D("5000"), timestamp=later)
    subscribe_many(
        fund=fund,
        allocations=[FundingAllocation(mother, D("5000"))],
        timestamp=later,
    )

    valuation = value_portfolio(as_of=later)
    assert sum(member.total_value for member in valuation.members.values()) == pytest.approx(
        valuation.total_value, abs=D("1e-30")
    )
    assert sum(
        member.ownership_percentage for member in valuation.members.values()
    ) == pytest.approx(D("100"), abs=D("1e-30"))
    assert all(result.passed for result in check_accounting_invariants())


@pytest.mark.django_db
def test_price_movement_changes_values_but_never_units(members, security):
    father = members["Father"]
    fund = create_invested_fund(father, security)
    units_before = FundUnitHolding.objects.get(member=father, fund=fund).units
    later = START + timedelta(days=1)
    record_price(security=security, price=D("125"), timestamp=later)

    valuation = value_portfolio(as_of=later)
    assert valuation.members[father.pk].total_value == D("12500")
    assert valuation.funds[fund.pk].member_units[father.pk] == units_before
    assert FundUnitHolding.objects.get(member=father, fund=fund).units == units_before


@pytest.mark.django_db
def test_stock_split_preserves_nav_units_and_member_value(members, security):
    father = members["Father"]
    fund = create_invested_fund(father, security)
    before = value_portfolio(as_of=START)
    split_time = START + timedelta(days=1)
    record_stock_split(fund=fund, ratio=D("2"), post_split_price=D("50"), timestamp=split_time)
    after = value_portfolio(as_of=split_time)

    assert after.funds[fund.pk].security_quantity == D("200")
    assert after.funds[fund.pk].nav == before.funds[fund.pk].nav
    assert after.funds[fund.pk].member_units == before.funds[fund.pk].member_units
    assert after.members[father.pk].total_value == before.members[father.pk].total_value


@pytest.mark.django_db
def test_sale_changes_asset_composition_not_member_units(members, security):
    father = members["Father"]
    fund = create_invested_fund(father, security)
    units_before = value_portfolio(as_of=START).funds[fund.pk].member_units.copy()
    sale_time = START + timedelta(days=1)
    sell_security(
        fund=fund,
        share_quantity=D("20"),
        security_price=D("100"),
        fee=D("2"),
        timestamp=sale_time,
    )
    after = value_portfolio(as_of=sale_time)

    assert after.funds[fund.pk].security_quantity == D("80")
    assert after.funds[fund.pk].fund_cash == D("1998")
    assert after.funds[fund.pk].nav == D("9998")
    assert after.funds[fund.pk].member_units == units_before


@pytest.mark.django_db
def test_retained_dividend_and_fund_fee_change_nav_without_units(members, security):
    father = members["Father"]
    fund = create_invested_fund(father, security)
    units_before = value_portfolio(as_of=START).funds[fund.pk].member_units.copy()
    dividend_time = START + timedelta(days=1)
    record_dividend(fund=fund, amount=D("500"), timestamp=dividend_time)
    after_dividend = value_portfolio(as_of=dividend_time)
    assert after_dividend.funds[fund.pk].nav == D("10500")
    assert after_dividend.funds[fund.pk].member_units == units_before

    fee_time = dividend_time + timedelta(days=1)
    record_fee(fund=fund, amount=D("50"), timestamp=fee_time)
    after_fee = value_portfolio(as_of=fee_time)
    assert after_fee.funds[fund.pk].nav == D("10450")
    assert after_fee.funds[fund.pk].member_units == units_before


@pytest.mark.django_db
def test_internal_cash_transfer_does_not_change_external_flows(members):
    father = members["Father"]
    mother = members["Mother"]
    record_external_deposit(member=father, amount=D("100"), timestamp=START)
    record_external_deposit(member=mother, amount=D("20"), timestamp=START)
    transfer_member_cash(
        source=father,
        destination=mother,
        amount=D("30"),
        timestamp=START + timedelta(days=1),
    )
    valuation = value_portfolio(as_of=START + timedelta(days=1))

    assert valuation.members[father.pk].cash == D("70")
    assert valuation.members[mother.pk].cash == D("50")
    assert valuation.members[father.pk].deposits == D("100")
    assert valuation.members[mother.pk].deposits == D("20")
    assert valuation.members[father.pk].withdrawals == ZERO
    assert valuation.members[mother.pk].withdrawals == ZERO


@pytest.mark.django_db
def test_redemption_is_internal_and_requires_fund_cash(members, security):
    father = members["Father"]
    fund = create_invested_fund(father, security)
    redemption_time = START + timedelta(days=1)
    with pytest.raises(AccountingError, match="sell securities"):
        redeem_from_fund(member=father, fund=fund, amount=D("1000"), timestamp=redemption_time)

    sell_security(
        fund=fund,
        share_quantity=D("20"),
        security_price=D("100"),
        timestamp=redemption_time,
    )
    redeem_from_fund(member=father, fund=fund, amount=D("1000"), timestamp=redemption_time)
    valuation = value_portfolio(as_of=redemption_time)
    assert valuation.members[father.pk].cash == D("1000")
    assert valuation.members[father.pk].deposits == D("10000")
    assert valuation.members[father.pk].withdrawals == ZERO
    assert valuation.funds[fund.pk].total_units == D("9000")


@pytest.mark.django_db
def test_reversal_restores_state_and_financial_events_are_immutable(members, security):
    father = members["Father"]
    record_external_deposit(member=father, amount=D("10000"), timestamp=START)
    purchase = buy_investment(
        security=security,
        share_quantity=D("100"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("10000"))],
        timestamp=START,
    )
    reverse_event_group(
        event=purchase.purchase_event,
        timestamp=START + timedelta(days=1),
        notes="Purchase entered against the wrong security",
    )
    after = value_portfolio(as_of=START + timedelta(days=1))
    assert after.members[father.pk].cash == D("10000")
    assert after.funds[purchase.fund.pk].security_quantity == ZERO
    assert after.funds[purchase.fund.pk].total_units == ZERO

    original = LedgerEvent.objects.get(pk=purchase.purchase_event.pk)
    original.notes = "changed"
    with pytest.raises(ValidationError, match="cannot be updated"):
        original.save()
    with pytest.raises(ValidationError, match="cannot be deleted"):
        original.delete()


@pytest.mark.django_db
def test_historical_subscription_never_falls_back_to_future_price(members, security):
    father = members["Father"]
    mother = members["Mother"]
    fund = Fund.objects.create(
        security=security,
        name="Vanguard Internal Fund",
        inception_date=START.date(),
    )
    record_external_deposit(member=father, amount=D("100"), timestamp=START)
    subscribe_many(
        fund=fund,
        allocations=[FundingAllocation(father, D("100"))],
        timestamp=START,
    )
    LedgerEvent.objects.create(
        timestamp=START + timedelta(days=1),
        event_type=EventType.SECURITY_BUY,
        fund=fund,
        security=security,
        share_quantity=D("1"),
        security_price=D("100"),
    )
    rebuild_derived_balances()
    historical_time = START + timedelta(days=2)
    record_external_deposit(member=mother, amount=D("50"), timestamp=historical_time)
    record_price(security=security, price=D("120"), timestamp=START + timedelta(days=10))

    with pytest.raises(MissingHistoricalPrice, match="at or before"):
        subscribe_many(
            fund=fund,
            allocations=[FundingAllocation(mother, D("50"))],
            timestamp=historical_time,
        )


@pytest.mark.django_db
def test_repeated_fractional_subscriptions_do_not_accumulate_material_drift(members, security):
    father = members["Father"]
    mother = members["Mother"]
    fund = create_invested_fund(father, security, amount=D("850"), price=D("8.50"))
    lower_price_time = START + timedelta(days=1)
    record_price(security=security, price=D("7.225"), timestamp=lower_price_time)
    record_external_deposit(member=mother, amount=D("100"), timestamp=lower_price_time)

    for index in range(20):
        subscribe_many(
            fund=fund,
            allocations=[FundingAllocation(mother, D("5"))],
            timestamp=lower_price_time + timedelta(seconds=index),
        )

    final = value_portfolio(as_of=lower_price_time + timedelta(minutes=1))
    fund_value = final.funds[fund.pk]
    assert abs(fund_value.unit_nav - D("0.85")) < D("1e-20")
    assert sum(fund_value.member_values.values()) == pytest.approx(fund_value.nav, abs=D("1e-30"))
    reloaded_units = FundUnitHolding.objects.get(member=mother, fund=fund).units
    assert reloaded_units == fund_value.member_units[mother.pk]


ZERO = D("0")


@pytest.mark.django_db
def test_switch_investment_carries_source_ownership_to_destination(members, security):
    father = members["Father"]
    mother = members["Mother"]
    source_fund = create_invested_fund(father, security)
    switch_time = START + timedelta(days=1)
    record_price(security=security, price=D("200"), timestamp=switch_time)
    record_external_deposit(member=mother, amount=D("10000"), timestamp=switch_time)
    subscribe_many(
        fund=source_fund,
        allocations=[FundingAllocation(mother, D("10000"))],
        timestamp=switch_time,
    )
    buy_security_from_fund_cash(
        fund=source_fund,
        share_quantity=D("50"),
        security_price=D("200"),
        timestamp=switch_time,
    )
    apple = Security.objects.create(
        ticker="AAPL",
        name="Apple",
        security_type=SecurityType.STOCK,
    )
    result = switch_investment(
        source_fund=source_fund,
        source_share_quantity=D("30"),
        source_security_price=D("200"),
        destination_security=apple,
        destination_share_quantity=D("60"),
        destination_security_price=D("100"),
        timestamp=switch_time + timedelta(days=1),
    )
    valuation = value_portfolio(as_of=switch_time + timedelta(days=1))
    destination = valuation.funds[result.destination_fund.pk]

    assert destination.security_quantity == D("60")
    assert destination.member_units[father.pk] == D("4000")
    assert destination.member_units[mother.pk] == D("2000")
    assert destination.member_values[father.pk] / destination.nav == pytest.approx(D("2") / D("3"))
    assert destination.member_values[mother.pk] / destination.nav == pytest.approx(D("1") / D("3"))
    assert valuation.members[father.pk].total_value == pytest.approx(D("20000"), abs=D("1e-30"))
    assert valuation.members[mother.pk].total_value == pytest.approx(D("10000"), abs=D("1e-30"))


@pytest.mark.django_db
def test_account_wide_fee_can_be_allocated_pro_rata_across_funds(members, security):
    father = members["Father"]
    apple = Security.objects.create(
        ticker="AAPL",
        name="Apple",
        security_type=SecurityType.STOCK,
    )
    record_external_deposit(member=father, amount=D("20000"), timestamp=START)
    first = buy_investment(
        security=security,
        share_quantity=D("100"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("10000"))],
        timestamp=START,
    ).fund
    second = buy_investment(
        security=apple,
        share_quantity=D("50"),
        security_price=D("200"),
        allocations=[FundingAllocation(father, D("10000"))],
        timestamp=START,
    ).fund
    cost_time = START + timedelta(days=1)
    record_dividend(fund=first, amount=D("100"), timestamp=cost_time)
    record_dividend(fund=second, amount=D("100"), timestamp=cost_time)
    events = record_account_wide_cost_pro_rata(
        event_type=EventType.FEE,
        amount=D("20"),
        timestamp=cost_time + timedelta(days=1),
    )
    valuation = value_portfolio(as_of=cost_time + timedelta(days=1))

    assert {event.cash_amount for event in events} == {D("10")}
    assert valuation.funds[first.pk].nav == D("10090")
    assert valuation.funds[second.pk].nav == D("10090")


@pytest.mark.django_db
def test_closed_fund_is_preserved_and_repurchase_opens_new_series(members, security):
    father = members["Father"]
    first = create_invested_fund(father, security)
    close_time = START + timedelta(days=1)
    sell_security(
        fund=first,
        share_quantity=D("100"),
        security_price=D("100"),
        timestamp=close_time,
    )
    redeem_from_fund(member=father, fund=first, amount=D("10000"), timestamp=close_time)
    closed = close_fund(fund=first, timestamp=close_time)
    assert closed.status == FundStatus.CLOSED

    second = buy_investment(
        security=security,
        share_quantity=D("50"),
        security_price=D("200"),
        allocations=[FundingAllocation(father, D("10000"))],
        timestamp=close_time + timedelta(days=1),
    ).fund
    assert second.pk != first.pk
    assert second.series_number == 2
    assert second.initial_unit_nav == D("1")
    assert Fund.objects.filter(security=security).count() == 2


@pytest.mark.django_db
def test_external_withdrawal_reduces_net_contributions_not_profit(members):
    father = members["Father"]
    record_external_deposit(member=father, amount=D("100"), timestamp=START)
    withdrawal_time = START + timedelta(days=1)
    record_external_withdrawal(member=father, amount=D("40"), timestamp=withdrawal_time)
    valuation = value_portfolio(as_of=withdrawal_time).members[father.pk]

    assert valuation.cash == D("60")
    assert valuation.net_contributions == D("60")
    assert valuation.profit_loss == ZERO
    with pytest.raises(AccountingError, match="available cash"):
        record_external_withdrawal(member=father, amount=D("61"), timestamp=withdrawal_time)
