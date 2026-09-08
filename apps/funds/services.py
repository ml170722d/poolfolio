from datetime import datetime

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.funds.models import Fund, FundStatus
from apps.ledger.exceptions import AccountingError
from apps.securities.models import Security


@transaction.atomic
def get_or_create_active_fund(
    *, security: Security, timestamp: datetime, name: str | None = None
) -> tuple[Fund, bool]:
    locked_security = Security.objects.select_for_update().get(pk=security.pk)
    existing = Fund.objects.filter(security=locked_security, status=FundStatus.ACTIVE).first()
    if existing is not None:
        return existing, False

    last_series = (
        Fund.objects.filter(security=locked_security).aggregate(last=Max("series_number"))["last"]
        or 0
    )
    fund = Fund.objects.create(
        security=locked_security,
        name=name or f"{locked_security.name} Internal Fund",
        base_currency=locked_security.currency,
        inception_date=timestamp.date(),
        series_number=last_series + 1,
    )
    return fund, True


@transaction.atomic
def close_fund(*, fund: Fund, timestamp: datetime | None = None) -> Fund:
    from apps.portfolio.engine import replay_ledger

    effective_time = timestamp or timezone.now()
    locked_fund = Fund.objects.select_for_update().get(pk=fund.pk)
    state = replay_ledger(as_of=effective_time)
    if state.fund_cash[fund.pk] or state.fund_shares[fund.pk] or state.total_units(fund.pk):
        raise AccountingError(
            "A Fund can close only when cash, shares, and internal units are zero"
        )
    locked_fund.status = FundStatus.CLOSED
    locked_fund.closed_at = effective_time
    locked_fund.save(update_fields=["status", "closed_at"])
    return locked_fund
