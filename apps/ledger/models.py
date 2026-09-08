import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models

from poolfolio.constants import Currency
from poolfolio.decimal_utils import (
    MONEY_DECIMAL_PLACES,
    MONEY_MAX_DIGITS,
    QUANTITY_DECIMAL_PLACES,
    QUANTITY_MAX_DIGITS,
    UNIT_NAV_DECIMAL_PLACES,
    UNIT_NAV_MAX_DIGITS,
)
from poolfolio.fields import ExactDecimalField
from poolfolio.models import ImmutableModel


class EventType(models.TextChoices):
    EXTERNAL_DEPOSIT = "EXTERNAL_DEPOSIT", "External deposit"
    EXTERNAL_WITHDRAWAL = "EXTERNAL_WITHDRAWAL", "External withdrawal"
    FUND_SUBSCRIPTION = "FUND_SUBSCRIPTION", "Fund subscription"
    FUND_REDEMPTION = "FUND_REDEMPTION", "Fund redemption"
    SECURITY_BUY = "SECURITY_BUY", "Security purchase"
    SECURITY_SELL = "SECURITY_SELL", "Security sale"
    DIVIDEND = "DIVIDEND", "Dividend"
    FEE = "FEE", "Fee"
    TAX = "TAX", "Tax"
    TRANSFER = "TRANSFER", "Cash transfer"
    STOCK_SPLIT = "STOCK_SPLIT", "Stock split"
    REVERSAL = "REVERSAL", "Reversal"


class LedgerEvent(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group_id = models.UUIDField(default=uuid.uuid4, editable=False, db_index=True)
    sequence = models.PositiveSmallIntegerField(default=1)
    timestamp = models.DateTimeField(db_index=True)
    event_type = models.CharField(max_length=32, choices=EventType, db_index=True)
    member = models.ForeignKey(
        "members.Member",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_events",
    )
    counterparty_member = models.ForeignKey(
        "members.Member",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="counterparty_ledger_events",
    )
    fund = models.ForeignKey(
        "funds.Fund",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_events",
    )
    security = models.ForeignKey(
        "securities.Security",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_events",
    )
    cash_amount = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    share_quantity = ExactDecimalField(
        max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    security_price = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    internal_unit_quantity = ExactDecimalField(
        max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    internal_unit_nav = ExactDecimalField(
        max_digits=UNIT_NAV_MAX_DIGITS,
        decimal_places=UNIT_NAV_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    fee = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        default=Decimal("0"),
    )
    currency = models.CharField(max_length=3, choices=Currency, default=Currency.EUR)
    notes = models.TextField(blank=True)
    external_reference = models.CharField(max_length=255, unique=True, null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_events_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reversal_of = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reversed_by",
    )

    class Meta:
        ordering = ["timestamp", "created_at", "sequence", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cash_amount__isnull=True) | models.Q(cash_amount__gte=0),
                name="ledger_cash_amount_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(security_price__isnull=True) | models.Q(security_price__gt=0),
                name="ledger_security_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(internal_unit_quantity__isnull=True)
                | models.Q(internal_unit_quantity__gte=0),
                name="ledger_unit_quantity_nonnegative",
            ),
            models.CheckConstraint(condition=models.Q(fee__gte=0), name="ledger_fee_nonnegative"),
        ]

    def __str__(self) -> str:
        return f"{self.get_event_type_display()} at {self.timestamp}"


class CashBalance(models.Model):
    member = models.ForeignKey(
        "members.Member", on_delete=models.CASCADE, related_name="cash_balances"
    )
    currency = models.CharField(max_length=3, choices=Currency, default=Currency.EUR)
    amount = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        default=Decimal("0"),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["member", "currency"], name="unique_member_cash_currency"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gte=0), name="member_cash_nonnegative"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.member}: {self.amount} {self.currency}"
