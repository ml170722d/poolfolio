import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.funds.models import Fund
from apps.funds.services import get_or_create_active_fund
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import EventType, LedgerEvent
from apps.members.models import Member
from apps.portfolio.engine import replay_ledger, value_fund
from apps.portfolio.projections import rebuild_derived_balances
from apps.securities.models import PriceSource, Security
from apps.securities.services import record_price
from poolfolio.constants import Currency
from poolfolio.decimal_utils import (
    ZERO,
    accounting_context,
    money_value,
    quantity_value,
    settlement_money_value,
    unit_nav_value,
)


@dataclass(frozen=True)
class FundingAllocation:
    member: Member
    amount: Decimal | int | str


@dataclass(frozen=True)
class SubscriptionResult:
    fund: Fund
    unit_nav: Decimal
    total_amount: Decimal
    events: tuple[LedgerEvent, ...]


@dataclass(frozen=True)
class InvestmentPurchaseResult:
    fund: Fund
    subscription: SubscriptionResult
    purchase_event: LedgerEvent


@dataclass(frozen=True)
class CostAllocation:
    amount: Decimal | int | str
    fund: Fund | None = None
    member: Member | None = None


@dataclass(frozen=True)
class SwitchInvestmentResult:
    source_fund: Fund
    destination_fund: Fund
    sale_event: LedgerEvent
    redemption_events: tuple[LedgerEvent, ...]
    subscription_events: tuple[LedgerEvent, ...]
    purchase_event: LedgerEvent


def _effective_timestamp(timestamp: datetime | None) -> datetime:
    value = timestamp or timezone.now()
    if timezone.is_naive(value):
        raise AccountingError("Transaction timestamp must include a timezone")
    return value


def _reference(value: str | None) -> str | None:
    stripped = value.strip() if value else ""
    return stripped or None


def _available_reference(value: str | None) -> str | None:
    normalized = _reference(value)
    if normalized and LedgerEvent.objects.filter(external_reference=normalized).exists():
        raise AccountingError(f"External reference '{normalized}' has already been recorded")
    return normalized


def _validate_member(member: Member) -> None:
    if not member.active:
        raise AccountingError(f"{member.name} is inactive")


def _validate_eur(*, currency: str, security: Security | None = None) -> None:
    if currency != Currency.EUR or (security is not None and security.currency != Currency.EUR):
        raise AccountingError("Version 1 supports EUR only")


def _positive_money(value: Decimal | int | str, *, field_name: str) -> Decimal:
    amount = money_value(value, field_name=field_name)
    if amount <= ZERO:
        raise AccountingError(f"{field_name} must be greater than zero")
    return amount


def _nonnegative_money(value: Decimal | int | str, *, field_name: str) -> Decimal:
    amount = money_value(value, field_name=field_name)
    if amount < ZERO:
        raise AccountingError(f"{field_name} cannot be negative")
    return amount


@transaction.atomic
def record_external_deposit(
    *,
    member: Member,
    amount: Decimal | int | str,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    _validate_member(member)
    _validate_eur(currency=currency)
    normalized_amount = _positive_money(amount, field_name="Deposit amount")
    event = LedgerEvent.objects.create(
        timestamp=_effective_timestamp(timestamp),
        event_type=EventType.EXTERNAL_DEPOSIT,
        member=member,
        cash_amount=normalized_amount,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


@transaction.atomic
def record_external_withdrawal(
    *,
    member: Member,
    amount: Decimal | int | str,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    _validate_member(member)
    _validate_eur(currency=currency)
    effective_time = _effective_timestamp(timestamp)
    normalized_amount = _positive_money(amount, field_name="Withdrawal amount")
    Member.objects.select_for_update().get(pk=member.pk)
    state = replay_ledger(as_of=effective_time)
    if state.member_cash[member.pk] < normalized_amount:
        raise AccountingError("Withdrawal exceeds the member's available cash")
    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=EventType.EXTERNAL_WITHDRAWAL,
        member=member,
        cash_amount=normalized_amount,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


def _prepare_allocations(
    *,
    fund: Fund,
    allocations: Iterable[FundingAllocation],
    timestamp: datetime,
) -> tuple[Decimal, Decimal, list[tuple[Member, Decimal, Decimal]]]:
    allocation_list = list(allocations)
    if not allocation_list:
        raise AccountingError("At least one funding allocation is required")

    Fund.objects.select_for_update().get(pk=fund.pk)
    Member.objects.select_for_update().filter(
        pk__in=[allocation.member.pk for allocation in allocation_list]
    ).count()
    state = replay_ledger(as_of=timestamp)
    pre_valuation = value_fund(fund=fund, state=state, as_of=timestamp)
    if pre_valuation.unit_nav <= ZERO:
        raise AccountingError("Cannot subscribe to a Fund with a non-positive unit NAV")

    seen_members: set[int] = set()
    prepared: list[tuple[Member, Decimal, Decimal]] = []
    total_amount = ZERO
    with accounting_context():
        for allocation in allocation_list:
            member = allocation.member
            _validate_member(member)
            if member.pk in seen_members:
                raise AccountingError(f"Duplicate funding allocation for {member.name}")
            seen_members.add(member.pk)
            amount = _positive_money(allocation.amount, field_name=f"Allocation for {member.name}")
            if state.member_cash[member.pk] < amount:
                raise AccountingError(f"{member.name} does not have enough available cash")
            units = quantity_value(amount / pre_valuation.unit_nav, field_name="internal units")
            if units <= ZERO:
                raise AccountingError(f"Allocation for {member.name} is too small to issue units")
            prepared.append((member, amount, units))
            total_amount += amount
    return pre_valuation.unit_nav, total_amount, prepared


def _append_subscriptions(
    *,
    fund: Fund,
    timestamp: datetime,
    unit_nav: Decimal,
    prepared: list[tuple[Member, Decimal, Decimal]],
    group_id: uuid.UUID,
    starting_sequence: int,
    currency: str,
    notes: str,
    external_reference: str | None,
    created_by: AbstractBaseUser | None,
) -> tuple[LedgerEvent, ...]:
    events = []
    stored_nav = unit_nav_value(unit_nav)
    for offset, (member, amount, units) in enumerate(prepared):
        events.append(
            LedgerEvent.objects.create(
                group_id=group_id,
                sequence=starting_sequence + offset,
                timestamp=timestamp,
                event_type=EventType.FUND_SUBSCRIPTION,
                member=member,
                fund=fund,
                security=fund.security,
                cash_amount=amount,
                internal_unit_quantity=units,
                internal_unit_nav=stored_nav,
                currency=currency,
                notes=notes,
                external_reference=external_reference if offset == 0 else None,
                created_by=created_by,
            )
        )
    return tuple(events)


@transaction.atomic
def subscribe_many(
    *,
    fund: Fund,
    allocations: Iterable[FundingAllocation],
    timestamp: datetime | None = None,
    valuation_price: Decimal | int | str | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> SubscriptionResult:
    _validate_eur(currency=currency, security=fund.security)
    effective_time = _effective_timestamp(timestamp)
    if valuation_price is not None:
        record_price(
            security=fund.security,
            price=valuation_price,
            timestamp=effective_time,
            source=PriceSource.MANUAL,
            created_by=created_by,
        )
    unit_nav, total_amount, prepared = _prepare_allocations(
        fund=fund, allocations=allocations, timestamp=effective_time
    )
    events = _append_subscriptions(
        fund=fund,
        timestamp=effective_time,
        unit_nav=unit_nav,
        prepared=prepared,
        group_id=uuid.uuid4(),
        starting_sequence=1,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return SubscriptionResult(
        fund=fund,
        unit_nav=unit_nav,
        total_amount=total_amount,
        events=events,
    )


@transaction.atomic
def buy_investment(
    *,
    security: Security,
    share_quantity: Decimal | int | str,
    security_price: Decimal | int | str,
    allocations: Iterable[FundingAllocation],
    fee: Decimal | int | str = ZERO,
    fund: Fund | None = None,
    timestamp: datetime | None = None,
    valuation_price: Decimal | int | str | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> InvestmentPurchaseResult:
    _validate_eur(currency=currency, security=security)
    if not security.active:
        raise AccountingError(f"{security.ticker} is inactive")
    effective_time = _effective_timestamp(timestamp)
    shares = quantity_value(share_quantity, field_name="Share quantity")
    if shares <= ZERO:
        raise AccountingError("Share quantity must be greater than zero")
    price = _positive_money(security_price, field_name="Security price")
    normalized_fee = _nonnegative_money(fee, field_name="Fee")

    active_fund, _ = get_or_create_active_fund(security=security, timestamp=effective_time)
    if fund is not None and fund.pk != active_fund.pk:
        raise AccountingError("The selected Fund is not the active Fund for this security")
    fund = active_fund

    record_price(
        security=security,
        price=valuation_price if valuation_price is not None else price,
        timestamp=effective_time,
        source=PriceSource.MANUAL,
        created_by=created_by,
    )
    unit_nav, total_allocated, prepared = _prepare_allocations(
        fund=fund, allocations=allocations, timestamp=effective_time
    )
    with accounting_context():
        total_cost = settlement_money_value(
            (shares * price) + normalized_fee,
            field_name="Purchase cost",
        )
    if total_allocated != total_cost:
        raise AccountingError(
            f"Funding allocations must equal the purchase cost of {total_cost} {currency}"
        )

    group_id = uuid.uuid4()
    subscription_events = _append_subscriptions(
        fund=fund,
        timestamp=effective_time,
        unit_nav=unit_nav,
        prepared=prepared,
        group_id=group_id,
        starting_sequence=1,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    purchase_event = LedgerEvent.objects.create(
        group_id=group_id,
        sequence=len(subscription_events) + 1,
        timestamp=effective_time,
        event_type=EventType.SECURITY_BUY,
        fund=fund,
        security=security,
        cash_amount=total_cost,
        share_quantity=shares,
        security_price=price,
        fee=normalized_fee,
        currency=currency,
        notes=notes,
        created_by=created_by,
    )
    rebuild_derived_balances()
    subscription = SubscriptionResult(
        fund=fund,
        unit_nav=unit_nav,
        total_amount=total_allocated,
        events=subscription_events,
    )
    return InvestmentPurchaseResult(
        fund=fund,
        subscription=subscription,
        purchase_event=purchase_event,
    )


def pro_rata_available_cash(
    *,
    amount: Decimal | int | str,
    timestamp: datetime | None = None,
    members: Iterable[Member] | None = None,
) -> tuple[FundingAllocation, ...]:
    effective_time = _effective_timestamp(timestamp)
    required = _positive_money(amount, field_name="Required funding")
    state = replay_ledger(as_of=effective_time)
    candidates = list(members if members is not None else Member.objects.filter(active=True))
    available = [(member, state.member_cash[member.pk]) for member in candidates]
    total_available = sum((cash for _, cash in available), start=ZERO)
    if total_available < required:
        raise AccountingError("Available member cash is less than the required funding")

    positive = [(member, cash) for member, cash in available if cash > ZERO]
    allocations: list[FundingAllocation] = []
    allocated = ZERO
    with accounting_context():
        for index, (member, cash) in enumerate(positive):
            member_amount = (
                required - allocated
                if index == len(positive) - 1
                else money_value(required * cash / total_available)
            )
            allocated += member_amount
            if member_amount:
                allocations.append(FundingAllocation(member, member_amount))
    return tuple(allocations)


@transaction.atomic
def buy_security_from_fund_cash(
    *,
    fund: Fund,
    share_quantity: Decimal | int | str,
    security_price: Decimal | int | str,
    fee: Decimal | int | str = ZERO,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    _validate_eur(currency=currency, security=fund.security)
    effective_time = _effective_timestamp(timestamp)
    shares = quantity_value(share_quantity, field_name="Share quantity")
    if shares <= ZERO:
        raise AccountingError("Share quantity must be greater than zero")
    price = _positive_money(security_price, field_name="Security price")
    normalized_fee = _nonnegative_money(fee, field_name="Fee")
    total_cost = settlement_money_value(
        (shares * price) + normalized_fee,
        field_name="Purchase cost",
    )

    Fund.objects.select_for_update().get(pk=fund.pk)
    state = replay_ledger(as_of=effective_time)
    if state.fund_cash[fund.pk] < total_cost:
        raise AccountingError("Fund cash is insufficient for this security purchase")
    record_price(
        security=fund.security,
        price=price,
        timestamp=effective_time,
        created_by=created_by,
    )
    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=EventType.SECURITY_BUY,
        fund=fund,
        security=fund.security,
        cash_amount=total_cost,
        share_quantity=shares,
        security_price=price,
        fee=normalized_fee,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


@transaction.atomic
def sell_security(
    *,
    fund: Fund,
    share_quantity: Decimal | int | str,
    security_price: Decimal | int | str,
    fee: Decimal | int | str = ZERO,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    _validate_eur(currency=currency, security=fund.security)
    effective_time = _effective_timestamp(timestamp)
    shares = quantity_value(share_quantity, field_name="Share quantity")
    if shares <= ZERO:
        raise AccountingError("Share quantity must be greater than zero")
    price = _positive_money(security_price, field_name="Security price")
    normalized_fee = _nonnegative_money(fee, field_name="Fee")
    gross_proceeds = settlement_money_value(shares * price, field_name="Sale proceeds")
    if normalized_fee > gross_proceeds:
        raise AccountingError("Sale fee cannot exceed gross proceeds")
    net_proceeds = settlement_money_value(
        gross_proceeds - normalized_fee,
        field_name="Net sale proceeds",
    )

    Fund.objects.select_for_update().get(pk=fund.pk)
    state = replay_ledger(as_of=effective_time)
    if state.fund_shares[fund.pk] < shares:
        raise AccountingError("Sale quantity exceeds the Fund's security position")
    record_price(
        security=fund.security,
        price=price,
        timestamp=effective_time,
        created_by=created_by,
    )
    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=EventType.SECURITY_SELL,
        fund=fund,
        security=fund.security,
        cash_amount=net_proceeds,
        share_quantity=shares,
        security_price=price,
        fee=normalized_fee,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


@transaction.atomic
def redeem_from_fund(
    *,
    member: Member,
    fund: Fund,
    amount: Decimal | int | str,
    timestamp: datetime | None = None,
    valuation_price: Decimal | int | str | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    _validate_member(member)
    _validate_eur(currency=currency, security=fund.security)
    effective_time = _effective_timestamp(timestamp)
    normalized_amount = _positive_money(amount, field_name="Redemption amount")
    Member.objects.select_for_update().get(pk=member.pk)
    Fund.objects.select_for_update().get(pk=fund.pk)
    if valuation_price is not None:
        record_price(
            security=fund.security,
            price=valuation_price,
            timestamp=effective_time,
            created_by=created_by,
        )
    state = replay_ledger(as_of=effective_time)
    valuation = value_fund(fund=fund, state=state, as_of=effective_time)
    if valuation.unit_nav <= ZERO:
        raise AccountingError("Cannot redeem from a Fund with a non-positive unit NAV")
    if state.fund_cash[fund.pk] < normalized_amount:
        raise AccountingError("Fund cash is insufficient; sell securities before redeeming")
    with accounting_context():
        units = quantity_value(normalized_amount / valuation.unit_nav, field_name="redeemed units")
    if state.member_units[(member.pk, fund.pk)] < units:
        raise AccountingError("Redemption exceeds the member's Fund units")

    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=EventType.FUND_REDEMPTION,
        member=member,
        fund=fund,
        security=fund.security,
        cash_amount=normalized_amount,
        internal_unit_quantity=units,
        internal_unit_nav=unit_nav_value(valuation.unit_nav),
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


@transaction.atomic
def record_dividend(
    *,
    fund: Fund,
    amount: Decimal | int | str,
    withholding_tax: Decimal | int | str = ZERO,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> tuple[LedgerEvent, ...]:
    _validate_eur(currency=currency, security=fund.security)
    effective_time = _effective_timestamp(timestamp)
    gross = _positive_money(amount, field_name="Dividend amount")
    tax = _nonnegative_money(withholding_tax, field_name="Withholding tax")
    if tax > gross:
        raise AccountingError("Withholding tax cannot exceed the gross dividend")
    Fund.objects.select_for_update().get(pk=fund.pk)
    group_id = uuid.uuid4()
    dividend = LedgerEvent.objects.create(
        group_id=group_id,
        sequence=1,
        timestamp=effective_time,
        event_type=EventType.DIVIDEND,
        fund=fund,
        security=fund.security,
        cash_amount=gross,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    events = [dividend]
    if tax:
        events.append(
            LedgerEvent.objects.create(
                group_id=group_id,
                sequence=2,
                timestamp=effective_time,
                event_type=EventType.TAX,
                fund=fund,
                security=fund.security,
                cash_amount=tax,
                currency=currency,
                notes=f"Withholding tax: {notes}".strip(),
                created_by=created_by,
            )
        )
    rebuild_derived_balances()
    return tuple(events)


@transaction.atomic
def _record_cost(
    *,
    event_type: str,
    amount: Decimal | int | str,
    fund: Fund | None,
    member: Member | None,
    timestamp: datetime | None,
    currency: str,
    notes: str,
    external_reference: str | None,
    created_by: AbstractBaseUser | None,
) -> LedgerEvent:
    if (fund is None) == (member is None):
        raise AccountingError("A cost must be assigned to exactly one Fund or member")
    effective_time = _effective_timestamp(timestamp)
    normalized_amount = _positive_money(amount, field_name=event_type.title())
    _validate_eur(currency=currency, security=fund.security if fund else None)
    if member:
        _validate_member(member)
        Member.objects.select_for_update().get(pk=member.pk)
    if fund:
        Fund.objects.select_for_update().get(pk=fund.pk)
    state = replay_ledger(as_of=effective_time)
    available = state.fund_cash[fund.pk] if fund else state.member_cash[member.pk]
    if available < normalized_amount:
        raise AccountingError(f"Available cash is insufficient to record this {event_type.lower()}")
    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=event_type,
        member=member,
        fund=fund,
        security=fund.security if fund else None,
        cash_amount=normalized_amount,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


def record_fee(
    *,
    amount: Decimal | int | str,
    fund: Fund | None = None,
    member: Member | None = None,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    return _record_cost(
        event_type=EventType.FEE,
        amount=amount,
        fund=fund,
        member=member,
        timestamp=timestamp,
        currency=currency,
        notes=notes,
        external_reference=external_reference,
        created_by=created_by,
    )


def record_tax(
    *,
    amount: Decimal | int | str,
    fund: Fund | None = None,
    member: Member | None = None,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    return _record_cost(
        event_type=EventType.TAX,
        amount=amount,
        fund=fund,
        member=member,
        timestamp=timestamp,
        currency=currency,
        notes=notes,
        external_reference=external_reference,
        created_by=created_by,
    )


@transaction.atomic
def transfer_member_cash(
    *,
    source: Member,
    destination: Member,
    amount: Decimal | int | str,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    if source.pk == destination.pk:
        raise AccountingError("Cash transfer source and destination must be different")
    _validate_member(source)
    _validate_member(destination)
    _validate_eur(currency=currency)
    effective_time = _effective_timestamp(timestamp)
    normalized_amount = _positive_money(amount, field_name="Transfer amount")
    Member.objects.select_for_update().filter(pk__in=[source.pk, destination.pk]).count()
    state = replay_ledger(as_of=effective_time)
    if state.member_cash[source.pk] < normalized_amount:
        raise AccountingError("Source member has insufficient cash")
    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=EventType.TRANSFER,
        member=source,
        counterparty_member=destination,
        cash_amount=normalized_amount,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


@transaction.atomic
def record_stock_split(
    *,
    fund: Fund,
    ratio: Decimal | int | str,
    post_split_price: Decimal | int | str | None = None,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> LedgerEvent:
    from apps.securities.models import PriceSnapshot
    from poolfolio.decimal_utils import decimal_value

    _validate_eur(currency=currency, security=fund.security)
    effective_time = _effective_timestamp(timestamp)
    normalized_ratio = decimal_value(ratio, field_name="Split ratio")
    if normalized_ratio <= ZERO or normalized_ratio == Decimal("1"):
        raise AccountingError("Split ratio must be positive and different from one")
    Fund.objects.select_for_update().get(pk=fund.pk)
    state = replay_ledger(as_of=effective_time)
    old_quantity = state.fund_shares[fund.pk]
    if old_quantity <= ZERO:
        raise AccountingError("Cannot split a Fund with no security position")
    prior_snapshot = (
        PriceSnapshot.objects.filter(security=fund.security, timestamp__lt=effective_time)
        .order_by("-timestamp", "-created_at")
        .first()
    )
    if prior_snapshot is None:
        raise AccountingError("A pre-split historical price is required")
    new_quantity = quantity_value(old_quantity * normalized_ratio)
    quantity_delta = new_quantity - old_quantity
    adjusted_price = money_value(
        post_split_price
        if post_split_price is not None
        else prior_snapshot.price / normalized_ratio,
        field_name="Post-split price",
    )
    record_price(
        security=fund.security,
        price=adjusted_price,
        timestamp=effective_time,
        created_by=created_by,
    )
    event = LedgerEvent.objects.create(
        timestamp=effective_time,
        event_type=EventType.STOCK_SPLIT,
        fund=fund,
        security=fund.security,
        share_quantity=quantity_delta,
        security_price=adjusted_price,
        currency=currency,
        notes=notes,
        external_reference=_available_reference(external_reference),
        metadata={
            "ratio": str(normalized_ratio),
            "pre_split_price": str(prior_snapshot.price),
            "post_split_price": str(adjusted_price),
        },
        created_by=created_by,
    )
    rebuild_derived_balances()
    return event


@transaction.atomic
def reverse_event_group(
    *,
    event: LedgerEvent,
    timestamp: datetime | None = None,
    notes: str,
    created_by: AbstractBaseUser | None = None,
) -> tuple[LedgerEvent, ...]:
    if event.event_type == EventType.REVERSAL:
        raise AccountingError("A reversal event cannot itself be reversed")
    effective_time = _effective_timestamp(timestamp)
    originals = list(
        LedgerEvent.objects.select_for_update()
        .filter(group_id=event.group_id)
        .exclude(event_type=EventType.REVERSAL)
        .order_by("-sequence", "-created_at")
    )
    if not originals:
        raise AccountingError("No events were found in the selected transaction group")
    if any(original.timestamp > effective_time for original in originals):
        raise AccountingError("A reversal cannot predate the original transaction")
    if LedgerEvent.objects.filter(
        reversal_of_id__in=[original.pk for original in originals]
    ).exists():
        raise AccountingError("This transaction group has already been reversed")

    reversal_group = uuid.uuid4()
    reversals = tuple(
        LedgerEvent.objects.create(
            group_id=reversal_group,
            sequence=sequence,
            timestamp=effective_time,
            event_type=EventType.REVERSAL,
            member=original.member,
            counterparty_member=original.counterparty_member,
            fund=original.fund,
            security=original.security,
            currency=original.currency,
            notes=notes,
            created_by=created_by,
            reversal_of=original,
        )
        for sequence, original in enumerate(originals, start=1)
    )
    rebuild_derived_balances()
    return reversals


@transaction.atomic
def record_allocated_cost(
    *,
    event_type: str,
    total_amount: Decimal | int | str,
    allocations: Iterable[CostAllocation],
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> tuple[LedgerEvent, ...]:
    if event_type not in {EventType.FEE, EventType.TAX}:
        raise AccountingError("Allocated costs must be fees or taxes")
    _validate_eur(currency=currency)
    effective_time = _effective_timestamp(timestamp)
    expected_total = _positive_money(total_amount, field_name="Total cost")
    normalized: list[tuple[Fund | None, Member | None, Decimal]] = []
    seen_targets: set[tuple[str, int]] = set()
    for allocation in allocations:
        if (allocation.fund is None) == (allocation.member is None):
            raise AccountingError("Each cost allocation needs exactly one Fund or member")
        target = (
            ("fund", allocation.fund.pk)
            if allocation.fund is not None
            else ("member", allocation.member.pk)
        )
        if target in seen_targets:
            raise AccountingError("Duplicate target in cost allocations")
        seen_targets.add(target)
        normalized.append(
            (
                allocation.fund,
                allocation.member,
                _positive_money(allocation.amount, field_name="Cost allocation"),
            )
        )
    if sum((amount for _, _, amount in normalized), start=ZERO) != expected_total:
        raise AccountingError("Cost allocations must equal the total cost")

    fund_ids = [fund.pk for fund, _, _ in normalized if fund is not None]
    member_ids = [member.pk for _, member, _ in normalized if member is not None]
    Fund.objects.select_for_update().filter(pk__in=fund_ids).count()
    Member.objects.select_for_update().filter(pk__in=member_ids).count()
    state = replay_ledger(as_of=effective_time)
    for fund, member, amount in normalized:
        available = state.fund_cash[fund.pk] if fund else state.member_cash[member.pk]
        if available < amount:
            owner = str(fund or member)
            raise AccountingError(f"{owner} has insufficient cash for its cost allocation")

    group_id = uuid.uuid4()
    reference = _available_reference(external_reference)
    events = tuple(
        LedgerEvent.objects.create(
            group_id=group_id,
            sequence=sequence,
            timestamp=effective_time,
            event_type=event_type,
            member=member,
            fund=fund,
            security=fund.security if fund else None,
            cash_amount=amount,
            currency=currency,
            notes=notes,
            external_reference=reference if sequence == 1 else None,
            created_by=created_by,
        )
        for sequence, (fund, member, amount) in enumerate(normalized, start=1)
    )
    rebuild_derived_balances()
    return events


def record_account_wide_cost_pro_rata(
    *,
    event_type: str,
    amount: Decimal | int | str,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> tuple[LedgerEvent, ...]:
    from apps.portfolio.engine import value_portfolio

    effective_time = _effective_timestamp(timestamp)
    total_cost = _positive_money(amount, field_name="Account-wide cost")
    valuation = value_portfolio(as_of=effective_time)
    fund_values = [fund for fund in valuation.funds.values() if fund.nav > ZERO]
    total_nav = sum((fund.nav for fund in fund_values), start=ZERO)
    if total_nav <= ZERO:
        raise AccountingError("There are no positive Fund NAVs for pro-rata allocation")

    allocated = ZERO
    allocations: list[CostAllocation] = []
    with accounting_context():
        for index, fund_value in enumerate(fund_values):
            fund_amount = (
                total_cost - allocated
                if index == len(fund_values) - 1
                else money_value(total_cost * fund_value.nav / total_nav)
            )
            allocated += fund_amount
            if fund_amount:
                allocations.append(CostAllocation(fund=fund_value.fund, amount=fund_amount))
    return record_allocated_cost(
        event_type=event_type,
        total_amount=total_cost,
        allocations=allocations,
        timestamp=effective_time,
        currency=currency,
        notes=notes,
        external_reference=external_reference,
        created_by=created_by,
    )


@transaction.atomic
def switch_investment(
    *,
    source_fund: Fund,
    source_share_quantity: Decimal | int | str,
    source_security_price: Decimal | int | str,
    destination_security: Security,
    destination_share_quantity: Decimal | int | str,
    destination_security_price: Decimal | int | str,
    source_fee: Decimal | int | str = ZERO,
    destination_fee: Decimal | int | str = ZERO,
    timestamp: datetime | None = None,
    currency: str = Currency.EUR,
    notes: str = "",
    external_reference: str | None = None,
    created_by: AbstractBaseUser | None = None,
) -> SwitchInvestmentResult:
    if source_fund.security_id == destination_security.pk:
        raise AccountingError("Source and destination investments must be different")
    _validate_eur(currency=currency, security=source_fund.security)
    _validate_eur(currency=currency, security=destination_security)
    effective_time = _effective_timestamp(timestamp)
    source_shares = quantity_value(source_share_quantity, field_name="Source share quantity")
    destination_shares = quantity_value(
        destination_share_quantity, field_name="Destination share quantity"
    )
    if source_shares <= ZERO or destination_shares <= ZERO:
        raise AccountingError("Source and destination share quantities must be positive")
    source_price = _positive_money(source_security_price, field_name="Source security price")
    destination_price = _positive_money(
        destination_security_price, field_name="Destination security price"
    )
    normalized_source_fee = _nonnegative_money(source_fee, field_name="Source sale fee")
    normalized_destination_fee = _nonnegative_money(
        destination_fee, field_name="Destination purchase fee"
    )
    destination_cost = settlement_money_value(
        destination_shares * destination_price + normalized_destination_fee,
        field_name="Destination purchase cost",
    )

    destination_fund, _ = get_or_create_active_fund(
        security=destination_security, timestamp=effective_time
    )
    Fund.objects.select_for_update().filter(pk__in=[source_fund.pk, destination_fund.pk]).count()
    state_before = replay_ledger(as_of=effective_time)
    if state_before.fund_shares[source_fund.pk] < source_shares:
        raise AccountingError("Source sale quantity exceeds the Fund position")
    source_proceeds = settlement_money_value(
        source_shares * source_price - normalized_source_fee,
        field_name="Source sale proceeds",
    )
    if source_proceeds < ZERO:
        raise AccountingError("Source sale fee exceeds gross proceeds")

    record_price(
        security=source_fund.security,
        price=source_price,
        timestamp=effective_time,
        created_by=created_by,
    )
    record_price(
        security=destination_security,
        price=destination_price,
        timestamp=effective_time,
        created_by=created_by,
    )
    group_id = uuid.uuid4()
    reference = _available_reference(external_reference)
    sale_event = LedgerEvent.objects.create(
        group_id=group_id,
        sequence=1,
        timestamp=effective_time,
        event_type=EventType.SECURITY_SELL,
        fund=source_fund,
        security=source_fund.security,
        cash_amount=source_proceeds,
        share_quantity=source_shares,
        security_price=source_price,
        fee=normalized_source_fee,
        currency=currency,
        notes=notes,
        external_reference=reference,
        created_by=created_by,
    )

    state_after_sale = replay_ledger(as_of=effective_time)
    if state_after_sale.fund_cash[source_fund.pk] < destination_cost:
        raise AccountingError(
            "Source Fund sale proceeds are insufficient for the destination purchase"
        )
    source_valuation = value_fund(fund=source_fund, state=state_after_sale, as_of=effective_time)
    owners = sorted(source_valuation.member_units.items())
    if not owners or source_valuation.total_units <= ZERO:
        raise AccountingError("Source Fund has no internal unit owners")

    redemption_rows: list[tuple[Member, Decimal, Decimal]] = []
    allocated = ZERO
    members_by_id = Member.objects.in_bulk([member_id for member_id, _ in owners])
    with accounting_context():
        for index, (member_id, member_units) in enumerate(owners):
            member_amount = (
                destination_cost - allocated
                if index == len(owners) - 1
                else money_value(destination_cost * member_units / source_valuation.total_units)
            )
            allocated += member_amount
            units = quantity_value(member_amount / source_valuation.unit_nav)
            if units > member_units:
                raise AccountingError("Switch would redeem more units than a source owner holds")
            redemption_rows.append((members_by_id[member_id], member_amount, units))

    redemption_events = tuple(
        LedgerEvent.objects.create(
            group_id=group_id,
            sequence=sequence,
            timestamp=effective_time,
            event_type=EventType.FUND_REDEMPTION,
            member=member,
            fund=source_fund,
            security=source_fund.security,
            cash_amount=amount,
            internal_unit_quantity=units,
            internal_unit_nav=unit_nav_value(source_valuation.unit_nav),
            currency=currency,
            notes=notes,
            created_by=created_by,
        )
        for sequence, (member, amount, units) in enumerate(redemption_rows, start=2)
    )

    destination_unit_nav, total_allocated, prepared = _prepare_allocations(
        fund=destination_fund,
        allocations=[FundingAllocation(member, amount) for member, amount, _ in redemption_rows],
        timestamp=effective_time,
    )
    if total_allocated != destination_cost:
        raise AccountingError("Switch allocations do not equal the destination purchase cost")
    subscription_start = len(redemption_events) + 2
    subscription_events = _append_subscriptions(
        fund=destination_fund,
        timestamp=effective_time,
        unit_nav=destination_unit_nav,
        prepared=prepared,
        group_id=group_id,
        starting_sequence=subscription_start,
        currency=currency,
        notes=notes,
        external_reference=None,
        created_by=created_by,
    )
    purchase_event = LedgerEvent.objects.create(
        group_id=group_id,
        sequence=subscription_start + len(subscription_events),
        timestamp=effective_time,
        event_type=EventType.SECURITY_BUY,
        fund=destination_fund,
        security=destination_security,
        cash_amount=destination_cost,
        share_quantity=destination_shares,
        security_price=destination_price,
        fee=normalized_destination_fee,
        currency=currency,
        notes=notes,
        created_by=created_by,
    )
    rebuild_derived_balances()
    return SwitchInvestmentResult(
        source_fund=source_fund,
        destination_fund=destination_fund,
        sale_event=sale_event,
        redemption_events=redemption_events,
        subscription_events=subscription_events,
        purchase_event=purchase_event,
    )
