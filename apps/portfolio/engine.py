from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.utils import timezone

from apps.funds.models import Fund
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import EventType, LedgerEvent
from apps.members.models import Member
from apps.securities.services import historical_price
from poolfolio.decimal_utils import ONE, ZERO, accounting_context


@dataclass
class LedgerState:
    member_cash: defaultdict[int, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    fund_cash: defaultdict[int, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    fund_shares: defaultdict[int, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    member_units: defaultdict[tuple[int, int], Decimal] = field(
        default_factory=lambda: defaultdict(Decimal)
    )
    deposits: defaultdict[int, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    withdrawals: defaultdict[int, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    fund_subscriptions: defaultdict[int, Decimal] = field(
        default_factory=lambda: defaultdict(Decimal)
    )
    fund_redemptions: defaultdict[int, Decimal] = field(
        default_factory=lambda: defaultdict(Decimal)
    )

    def total_units(self, fund_id: int) -> Decimal:
        return sum(
            (
                units
                for (member_id, holding_fund_id), units in self.member_units.items()
                if holding_fund_id == fund_id
            ),
            start=ZERO,
        )

    def validate_nonnegative(self) -> None:
        collections = {
            "member cash": self.member_cash,
            "Fund cash": self.fund_cash,
            "security quantity": self.fund_shares,
            "member Fund units": self.member_units,
        }
        for label, values in collections.items():
            negatives = {key: value for key, value in values.items() if value < ZERO}
            if negatives:
                raise AccountingError(f"Ledger produces negative {label}: {negatives}")


@dataclass(frozen=True)
class FundValuation:
    fund: Fund
    security_quantity: Decimal
    security_price: Decimal | None
    market_value: Decimal
    fund_cash: Decimal
    nav: Decimal
    total_units: Decimal
    unit_nav: Decimal
    member_units: dict[int, Decimal]
    member_values: dict[int, Decimal]
    gain_loss: Decimal


@dataclass(frozen=True)
class MemberValuation:
    member: Member
    cash: Decimal
    investment_value: Decimal
    total_value: Decimal
    deposits: Decimal
    withdrawals: Decimal
    net_contributions: Decimal
    profit_loss: Decimal
    ownership_percentage: Decimal
    fund_values: dict[int, Decimal]


@dataclass(frozen=True)
class PortfolioValuation:
    as_of: datetime
    state: LedgerState
    funds: dict[int, FundValuation]
    members: dict[int, MemberValuation]
    total_member_cash: Decimal
    total_fund_cash: Decimal
    total_invested_assets: Decimal
    total_value: Decimal


def _required(event: LedgerEvent, field_name: str) -> Decimal:
    value = getattr(event, field_name)
    if value is None:
        raise AccountingError(f"{event.event_type} event {event.pk} requires {field_name}")
    return value


def apply_event(state: LedgerState, event: LedgerEvent, multiplier: Decimal = ONE) -> None:
    if event.event_type == EventType.REVERSAL:
        if event.reversal_of is None:
            raise AccountingError(f"Reversal event {event.pk} has no referenced event")
        apply_event(state, event.reversal_of, -multiplier)
        return

    amount = event.cash_amount or ZERO
    fee = event.fee or ZERO
    member_id = event.member_id
    fund_id = event.fund_id

    if event.event_type == EventType.EXTERNAL_DEPOSIT:
        state.member_cash[member_id] += multiplier * _required(event, "cash_amount")
        state.deposits[member_id] += multiplier * amount
    elif event.event_type == EventType.EXTERNAL_WITHDRAWAL:
        state.member_cash[member_id] -= multiplier * _required(event, "cash_amount")
        state.withdrawals[member_id] += multiplier * amount
    elif event.event_type == EventType.FUND_SUBSCRIPTION:
        units = _required(event, "internal_unit_quantity")
        state.member_cash[member_id] -= multiplier * amount
        state.fund_cash[fund_id] += multiplier * amount
        state.member_units[(member_id, fund_id)] += multiplier * units
        state.fund_subscriptions[fund_id] += multiplier * amount
    elif event.event_type == EventType.FUND_REDEMPTION:
        units = _required(event, "internal_unit_quantity")
        state.member_cash[member_id] += multiplier * amount
        state.fund_cash[fund_id] -= multiplier * amount
        state.member_units[(member_id, fund_id)] -= multiplier * units
        state.fund_redemptions[fund_id] += multiplier * amount
    elif event.event_type == EventType.SECURITY_BUY:
        shares = _required(event, "share_quantity")
        price = _required(event, "security_price")
        settled_cost = event.cash_amount
        if settled_cost is None:
            settled_cost = (shares * price) + fee
        state.fund_cash[fund_id] -= multiplier * settled_cost
        state.fund_shares[fund_id] += multiplier * shares
    elif event.event_type == EventType.SECURITY_SELL:
        shares = _required(event, "share_quantity")
        price = _required(event, "security_price")
        settled_proceeds = event.cash_amount
        if settled_proceeds is None:
            settled_proceeds = (shares * price) - fee
        state.fund_cash[fund_id] += multiplier * settled_proceeds
        state.fund_shares[fund_id] -= multiplier * shares
    elif event.event_type == EventType.DIVIDEND:
        state.fund_cash[fund_id] += multiplier * amount
    elif event.event_type in {EventType.FEE, EventType.TAX}:
        if fund_id is not None:
            state.fund_cash[fund_id] -= multiplier * amount
        elif member_id is not None:
            state.member_cash[member_id] -= multiplier * amount
        else:
            raise AccountingError(f"{event.event_type} event {event.pk} has no owner")
    elif event.event_type == EventType.TRANSFER:
        if member_id is None or event.counterparty_member_id is None:
            raise AccountingError(
                f"Transfer event {event.pk} requires source and destination members"
            )
        state.member_cash[member_id] -= multiplier * amount
        state.member_cash[event.counterparty_member_id] += multiplier * amount
    elif event.event_type == EventType.STOCK_SPLIT:
        state.fund_shares[fund_id] += multiplier * _required(event, "share_quantity")
    else:
        raise AccountingError(f"Unsupported ledger event type: {event.event_type}")


def replay_ledger(*, as_of: datetime | None = None, validate: bool = True) -> LedgerState:
    effective_time = as_of or timezone.now()
    events = (
        LedgerEvent.objects.filter(timestamp__lte=effective_time)
        .select_related("reversal_of")
        .order_by("timestamp", "created_at", "sequence", "id")
    )
    state = LedgerState()
    with accounting_context():
        for event in events:
            apply_event(state, event)
    if validate:
        state.validate_nonnegative()
    return state


def value_fund(*, fund: Fund, state: LedgerState, as_of: datetime) -> FundValuation:
    with accounting_context():
        quantity = state.fund_shares[fund.pk]
        if quantity:
            snapshot = historical_price(fund.security, as_of)
            price = snapshot.price
            market_value = quantity * price
        else:
            price = None
            market_value = ZERO

        fund_cash = state.fund_cash[fund.pk]
        nav = market_value + fund_cash
        total_units = state.total_units(fund.pk)
        if total_units:
            unit_nav = nav / total_units
        elif nav == ZERO:
            unit_nav = fund.initial_unit_nav
        else:
            raise AccountingError(f"{fund} has assets but no internal units")

        member_units = {
            member_id: units
            for (member_id, fund_id), units in state.member_units.items()
            if fund_id == fund.pk and units
        }
        member_values = {member_id: units * unit_nav for member_id, units in member_units.items()}
        gain_loss = nav + state.fund_redemptions[fund.pk] - state.fund_subscriptions[fund.pk]

    return FundValuation(
        fund=fund,
        security_quantity=quantity,
        security_price=price,
        market_value=market_value,
        fund_cash=fund_cash,
        nav=nav,
        total_units=total_units,
        unit_nav=unit_nav,
        member_units=member_units,
        member_values=member_values,
        gain_loss=gain_loss,
    )


def value_portfolio(*, as_of: datetime | None = None) -> PortfolioValuation:
    effective_time = as_of or timezone.now()
    state = replay_ledger(as_of=effective_time)
    fund_values = {
        fund.pk: value_fund(fund=fund, state=state, as_of=effective_time)
        for fund in Fund.objects.select_related("security").all()
    }

    total_member_cash = sum(state.member_cash.values(), start=ZERO)
    total_fund_cash = sum(state.fund_cash.values(), start=ZERO)
    total_invested_assets = sum((value.nav for value in fund_values.values()), start=ZERO)
    total_value = total_member_cash + total_invested_assets

    members: dict[int, MemberValuation] = {}
    with accounting_context():
        for member in Member.objects.all():
            member_funds = {
                fund_id: fund_value.member_values.get(member.pk, ZERO)
                for fund_id, fund_value in fund_values.items()
                if fund_value.member_units.get(member.pk, ZERO)
            }
            investment_value = sum(member_funds.values(), start=ZERO)
            cash = state.member_cash[member.pk]
            current_value = cash + investment_value
            deposits = state.deposits[member.pk]
            withdrawals = state.withdrawals[member.pk]
            net_contributions = deposits - withdrawals
            members[member.pk] = MemberValuation(
                member=member,
                cash=cash,
                investment_value=investment_value,
                total_value=current_value,
                deposits=deposits,
                withdrawals=withdrawals,
                net_contributions=net_contributions,
                profit_loss=current_value + withdrawals - deposits,
                ownership_percentage=(current_value / total_value * Decimal("100"))
                if total_value
                else ZERO,
                fund_values=member_funds,
            )

    return PortfolioValuation(
        as_of=effective_time,
        state=state,
        funds=fund_values,
        members=members,
        total_member_cash=total_member_cash,
        total_fund_cash=total_fund_cash,
        total_invested_assets=total_invested_assets,
        total_value=total_value,
    )
