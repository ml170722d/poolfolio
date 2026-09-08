from datetime import UTC, datetime
from decimal import Decimal

import pytest

from apps.funds.models import FundUnitHolding
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import CashBalance, EventType, LedgerEvent
from apps.ledger.services import (
    FundingAllocation,
    buy_investment,
    record_external_deposit,
    subscribe_many,
)
from apps.members.models import Member
from apps.portfolio.engine import replay_ledger, value_portfolio
from apps.portfolio.projections import rebuild_derived_balances
from apps.securities.models import Security, SecurityType
from apps.securities.services import record_price

D = Decimal
JANUARY_1 = datetime(2025, 1, 1, 10, tzinfo=UTC)


@pytest.fixture
def family():
    return {
        name: Member.objects.create(name=name) for name in ("Father", "Mother", "Brother", "Me")
    }


@pytest.fixture
def etf():
    return Security.objects.create(
        ticker="VWRL",
        name="Vanguard FTSE All-World ETF",
        security_type=SecurityType.ETF,
    )


@pytest.mark.django_db
def test_critical_later_investor_does_not_receive_earlier_loss(family, etf):
    father = family["Father"]
    me = family["Me"]
    record_external_deposit(member=father, amount=D("13700"), timestamp=JANUARY_1)
    purchase = buy_investment(
        security=etf,
        share_quantity=D("100"),
        security_price=D("137"),
        allocations=[FundingAllocation(father, D("13700"))],
        timestamp=JANUARY_1,
    )

    initial = value_portfolio(as_of=JANUARY_1)
    initial_fund = initial.funds[purchase.fund.pk]
    assert initial_fund.security_quantity == D("100")
    assert initial_fund.total_units == D("13700")
    assert initial_fund.nav == D("13700")
    assert initial_fund.unit_nav == D("1")

    loss_time = datetime(2025, 2, 1, 10, tzinfo=UTC)
    record_price(security=etf, price=D("116.45"), timestamp=loss_time)
    after_loss = value_portfolio(as_of=loss_time)
    assert after_loss.funds[purchase.fund.pk].nav == D("11645")
    assert after_loss.funds[purchase.fund.pk].unit_nav == D("0.85")
    assert after_loss.members[father.pk].total_value == D("11645")

    contribution_time = datetime(2025, 2, 2, 10, tzinfo=UTC)
    record_external_deposit(member=me, amount=D("5000"), timestamp=contribution_time)
    subscription = subscribe_many(
        fund=purchase.fund,
        allocations=[FundingAllocation(me, D("5000"))],
        timestamp=contribution_time,
        valuation_price=D("116.45"),
    )
    my_units = subscription.events[0].internal_unit_quantity
    assert subscription.unit_nav == D("0.85")
    assert my_units == D("5882.352941176470588235294118").quantize(D("0.000000000000000000000001"))

    after_subscription = value_portfolio(as_of=contribution_time)
    fund_value = after_subscription.funds[purchase.fund.pk]
    assert fund_value.member_units[father.pk] == D("13700")
    assert fund_value.nav == D("16645")
    assert abs(fund_value.unit_nav - D("0.85")) < D("1e-20")
    assert abs(fund_value.member_values[father.pk] - D("11645")) < D("1e-18")

    final_time = datetime(2025, 3, 1, 10, tzinfo=UTC)
    record_price(security=etf, price=D("250"), timestamp=final_time)
    final = value_portfolio(as_of=final_time)
    final_fund = final.funds[purchase.fund.pk]
    father_value = final_fund.member_values[father.pk]
    my_value = final_fund.member_values[me.pk]
    assert final_fund.nav == D("30000")
    assert father_value + my_value == pytest.approx(D("30000"), abs=D("1e-40"))
    assert (father_value / final_fund.nav * D("100")).quantize(D("0.01")) == D("69.96")
    assert (my_value / final_fund.nav * D("100")).quantize(D("0.01")) == D("30.04")


@pytest.mark.django_db
def test_mother_buys_units_at_current_nav_not_initial_nav(family, etf):
    father = family["Father"]
    mother = family["Mother"]
    record_external_deposit(member=father, amount=D("10000"), timestamp=JANUARY_1)
    purchase = buy_investment(
        security=etf,
        share_quantity=D("100"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("10000"))],
        timestamp=JANUARY_1,
    )
    growth_time = datetime(2025, 2, 1, 10, tzinfo=UTC)
    record_price(security=etf, price=D("200"), timestamp=growth_time)
    record_external_deposit(member=mother, amount=D("10000"), timestamp=growth_time)
    result = subscribe_many(
        fund=purchase.fund,
        allocations=[FundingAllocation(mother, D("10000"))],
        timestamp=growth_time,
    )

    valuation = value_portfolio(as_of=growth_time)
    fund = valuation.funds[purchase.fund.pk]
    assert result.unit_nav == D("2")
    assert result.events[0].internal_unit_quantity == D("5000")
    assert fund.member_units[father.pk] == D("10000")
    assert fund.member_units[mother.pk] == D("5000")
    assert fund.member_values[father.pk] / fund.nav == pytest.approx(D("0.6666666666666667"))
    assert fund.member_values[mother.pk] / fund.nav == pytest.approx(D("0.3333333333333333"))


@pytest.mark.django_db
def test_simultaneous_investors_use_one_pre_transaction_nav(family, etf):
    father = family["Father"]
    mother = family["Mother"]
    brother = family["Brother"]
    record_external_deposit(member=father, amount=D("12000"), timestamp=JANUARY_1)
    purchase = buy_investment(
        security=etf,
        share_quantity=D("100"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("10000"))],
        timestamp=JANUARY_1,
    )
    contribution_time = datetime(2025, 2, 1, 10, tzinfo=UTC)
    record_price(security=etf, price=D("200"), timestamp=contribution_time)
    record_external_deposit(member=mother, amount=D("3000"), timestamp=contribution_time)
    record_external_deposit(member=brother, amount=D("5000"), timestamp=contribution_time)
    result = subscribe_many(
        fund=purchase.fund,
        allocations=[
            FundingAllocation(father, D("2000")),
            FundingAllocation(mother, D("3000")),
            FundingAllocation(brother, D("5000")),
        ],
        timestamp=contribution_time,
    )

    issued = {event.member_id: event.internal_unit_quantity for event in result.events}
    assert result.unit_nav == D("2")
    assert {event.internal_unit_nav for event in result.events} == {D("2")}
    assert issued == {
        father.pk: D("1000"),
        mother.pk: D("1500"),
        brother.pk: D("2500"),
    }


@pytest.mark.django_db
def test_ledger_rebuild_reproduces_derived_balances(family, etf):
    father = family["Father"]
    record_external_deposit(member=father, amount=D("13700"), timestamp=JANUARY_1)
    purchase = buy_investment(
        security=etf,
        share_quantity=D("100"),
        security_price=D("137"),
        allocations=[FundingAllocation(father, D("13700"))],
        timestamp=JANUARY_1,
    )
    before = replay_ledger(as_of=datetime(2025, 12, 1, tzinfo=UTC))

    CashBalance.objects.all().delete()
    FundUnitHolding.objects.all().delete()
    rebuild_derived_balances(as_of=datetime(2025, 12, 1, tzinfo=UTC))

    assert CashBalance.objects.get(member=father).amount == before.member_cash[father.pk]
    assert (
        FundUnitHolding.objects.get(member=father, fund=purchase.fund).units
        == before.member_units[(father.pk, purchase.fund.pk)]
    )


@pytest.mark.django_db
def test_rejects_float_and_mismatched_or_unfunded_allocations(family, etf):
    father = family["Father"]
    with pytest.raises(TypeError, match="not float"):
        record_external_deposit(member=father, amount=1.1, timestamp=JANUARY_1)
    assert LedgerEvent.objects.count() == 0

    record_external_deposit(member=father, amount=D("100"), timestamp=JANUARY_1)
    with pytest.raises(AccountingError, match="must equal"):
        buy_investment(
            security=etf,
            share_quantity=D("1"),
            security_price=D("90"),
            allocations=[FundingAllocation(father, D("80"))],
            timestamp=JANUARY_1,
        )
    assert LedgerEvent.objects.filter(event_type=EventType.SECURITY_BUY).count() == 0


@pytest.mark.django_db
def test_purchase_settles_to_cents_without_rounding_drift_error(family, etf):
    father = family["Father"]
    record_external_deposit(member=father, amount=D("1000.00"), timestamp=JANUARY_1)

    purchase = buy_investment(
        security=etf,
        share_quantity=D("9.9999999995"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("1000.00"))],
        timestamp=JANUARY_1,
    )

    assert purchase.purchase_event.cash_amount == D("1000.00")
    state = replay_ledger(as_of=JANUARY_1)
    assert state.member_cash[father.pk] == D("0")
    assert state.fund_cash[purchase.fund.pk] == D("0")
    assert state.fund_shares[purchase.fund.pk] == D("9.9999999995")
