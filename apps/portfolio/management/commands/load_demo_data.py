from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.ledger.models import LedgerEvent
from apps.ledger.services import (
    FundingAllocation,
    buy_investment,
    record_dividend,
    record_external_deposit,
    subscribe_many,
)
from apps.members.models import Member
from apps.securities.models import Security, SecurityType
from apps.securities.services import record_price


class Command(BaseCommand):
    help = "Create a small auditable family portfolio for local evaluation"

    @transaction.atomic
    def handle(self, *args, **options):
        if LedgerEvent.objects.exists():
            raise CommandError("Demo data can only be loaded into a ledger with no events")

        father, _ = Member.objects.get_or_create(name="Father")
        mother, _ = Member.objects.get_or_create(name="Mother")
        Member.objects.get_or_create(name="Brother")
        me, _ = Member.objects.get_or_create(name="Me")
        security, _ = Security.objects.get_or_create(
            ticker="VWRL",
            defaults={
                "name": "Vanguard FTSE All-World ETF",
                "security_type": SecurityType.ETF,
                "exchange": "Euronext Amsterdam",
            },
        )

        first_day = timezone.now() - timedelta(days=365)
        record_external_deposit(member=father, amount=Decimal("13700"), timestamp=first_day)
        purchase = buy_investment(
            security=security,
            share_quantity=Decimal("100"),
            security_price=Decimal("137"),
            allocations=[FundingAllocation(father, Decimal("13700"))],
            timestamp=first_day,
        )

        second_day = first_day + timedelta(days=120)
        record_price(security=security, price=Decimal("116.45"), timestamp=second_day)
        record_external_deposit(member=mother, amount=Decimal("5000"), timestamp=second_day)
        subscribe_many(
            fund=purchase.fund,
            allocations=[FundingAllocation(mother, Decimal("5000"))],
            timestamp=second_day,
        )

        third_day = first_day + timedelta(days=240)
        record_external_deposit(member=me, amount=Decimal("2500"), timestamp=third_day)
        subscribe_many(
            fund=purchase.fund,
            allocations=[FundingAllocation(me, Decimal("2000"))],
            timestamp=third_day,
            valuation_price=Decimal("143.20"),
        )
        record_dividend(
            fund=purchase.fund,
            amount=Decimal("180"),
            withholding_tax=Decimal("27"),
            timestamp=third_day + timedelta(days=30),
        )
        record_price(security=security, price=Decimal("151.75"), timestamp=timezone.now())
        self.stdout.write(
            self.style.SUCCESS("Demo members, VWRL Fund, and ledger history created.")
        )
