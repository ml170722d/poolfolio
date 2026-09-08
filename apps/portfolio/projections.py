from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.funds.models import Fund, FundCashBalance, FundPosition, FundUnitHolding
from apps.ledger.models import CashBalance
from apps.members.models import Member
from apps.portfolio.engine import LedgerState, replay_ledger
from poolfolio.decimal_utils import ZERO


@transaction.atomic
def rebuild_derived_balances(*, as_of: datetime | None = None) -> LedgerState:
    state = replay_ledger(as_of=as_of or timezone.now())

    FundUnitHolding.objects.all().delete()
    FundPosition.objects.all().delete()
    FundCashBalance.objects.all().delete()
    CashBalance.objects.all().delete()

    CashBalance.objects.bulk_create(
        [
            CashBalance(member=member, amount=state.member_cash[member.pk])
            for member in Member.objects.all()
        ]
    )

    funds = list(Fund.objects.select_related("security").all())
    FundCashBalance.objects.bulk_create(
        [FundCashBalance(fund=fund, amount=state.fund_cash[fund.pk]) for fund in funds]
    )
    FundPosition.objects.bulk_create(
        [
            FundPosition(
                fund=fund,
                security=fund.security,
                quantity=state.fund_shares[fund.pk],
            )
            for fund in funds
        ]
    )

    members = Member.objects.in_bulk()
    funds_by_id = {fund.pk: fund for fund in funds}
    FundUnitHolding.objects.bulk_create(
        [
            FundUnitHolding(member=members[member_id], fund=funds_by_id[fund_id], units=units)
            for (member_id, fund_id), units in state.member_units.items()
            if units != ZERO
        ]
    )
    return state
