from decimal import Decimal

from django.conf import settings
from django.db import models

from poolfolio.decimal_utils import (
    MONEY_DECIMAL_PLACES,
    MONEY_MAX_DIGITS,
    QUANTITY_DECIMAL_PLACES,
    QUANTITY_MAX_DIGITS,
)
from poolfolio.fields import ExactDecimalField
from poolfolio.models import ImmutableModel


class Reconciliation(ImmutableModel):
    timestamp = models.DateTimeField(db_index=True)
    broker_cash = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES
    )
    broker_net_liquidation_value = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES
    )
    app_cash = ExactDecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    app_net_liquidation_value = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES
    )
    tolerance = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        default=Decimal("0.05"),
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reconciliations_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tolerance__gte=0), name="reconciliation_tolerance_nonnegative"
            )
        ]

    @property
    def difference(self):
        return self.broker_net_liquidation_value - self.app_net_liquidation_value

    @property
    def cash_difference(self):
        return self.broker_cash - self.app_cash

    @property
    def is_match(self):
        return abs(self.difference) <= self.tolerance

    def __str__(self) -> str:
        return f"Reconciliation at {self.timestamp}"


class ReconciliationLine(ImmutableModel):
    reconciliation = models.ForeignKey(
        Reconciliation, on_delete=models.CASCADE, related_name="lines"
    )
    security = models.ForeignKey("securities.Security", on_delete=models.PROTECT)
    broker_quantity = ExactDecimalField(
        max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES
    )
    app_quantity = ExactDecimalField(
        max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES
    )
    broker_price = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    app_price = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    broker_market_value = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES
    )
    app_market_value = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES
    )

    class Meta:
        ordering = ["security__ticker"]
        constraints = [
            models.UniqueConstraint(
                fields=["reconciliation", "security"], name="unique_reconciliation_security"
            )
        ]

    @property
    def quantity_difference(self):
        return self.broker_quantity - self.app_quantity

    @property
    def market_value_difference(self):
        return self.broker_market_value - self.app_market_value

    def __str__(self) -> str:
        return f"{self.reconciliation}: {self.security.ticker}"
