from decimal import Decimal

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


class FundStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    CLOSED = "CLOSED", "Closed"


class Fund(models.Model):
    security = models.ForeignKey(
        "securities.Security", on_delete=models.PROTECT, related_name="funds"
    )
    name = models.CharField(max_length=200)
    base_currency = models.CharField(max_length=3, choices=Currency, default=Currency.EUR)
    inception_date = models.DateField()
    initial_unit_nav = ExactDecimalField(
        max_digits=UNIT_NAV_MAX_DIGITS,
        decimal_places=UNIT_NAV_DECIMAL_PLACES,
        default=Decimal("1.000000000000"),
    )
    series_number = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=16, choices=FundStatus, default=FundStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["security__ticker", "series_number"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(initial_unit_nav__gt=0), name="fund_unit_nav_gt_zero"
            ),
            models.UniqueConstraint(
                fields=["security", "series_number"], name="unique_security_fund_series"
            ),
            models.UniqueConstraint(
                fields=["security"],
                condition=models.Q(status=FundStatus.ACTIVE),
                name="one_active_fund_per_security",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} (Series {self.series_number})"


class FundPosition(models.Model):
    fund = models.OneToOneField(Fund, on_delete=models.CASCADE, related_name="position")
    security = models.ForeignKey("securities.Security", on_delete=models.PROTECT)
    quantity = ExactDecimalField(
        max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES,
        default=Decimal("0"),
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gte=0), name="fund_position_nonnegative"
            )
        ]

    def __str__(self) -> str:
        return f"{self.fund}: {self.quantity} {self.security.ticker}"


class FundCashBalance(models.Model):
    fund = models.OneToOneField(Fund, on_delete=models.CASCADE, related_name="cash_balance")
    currency = models.CharField(max_length=3, choices=Currency, default=Currency.EUR)
    amount = ExactDecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        default=Decimal("0"),
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gte=0), name="fund_cash_nonnegative")
        ]

    def __str__(self) -> str:
        return f"{self.fund}: {self.amount} {self.currency} cash"


class FundUnitHolding(models.Model):
    member = models.ForeignKey(
        "members.Member", on_delete=models.CASCADE, related_name="fund_unit_holdings"
    )
    fund = models.ForeignKey(Fund, on_delete=models.CASCADE, related_name="unit_holdings")
    units = ExactDecimalField(
        max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES,
        default=Decimal("0"),
    )

    class Meta:
        ordering = ["fund", "member"]
        constraints = [
            models.UniqueConstraint(fields=["member", "fund"], name="unique_member_fund_holding"),
            models.CheckConstraint(condition=models.Q(units__gte=0), name="fund_units_nonnegative"),
        ]

    def __str__(self) -> str:
        return f"{self.member}: {self.units} units of {self.fund}"
