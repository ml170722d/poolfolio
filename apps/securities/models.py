from django.conf import settings
from django.db import models

from poolfolio.constants import Currency
from poolfolio.decimal_utils import MONEY_DECIMAL_PLACES, MONEY_MAX_DIGITS
from poolfolio.fields import ExactDecimalField
from poolfolio.models import ImmutableModel


class SecurityType(models.TextChoices):
    ETF = "ETF", "ETF"
    STOCK = "STOCK", "Stock"
    OTHER = "OTHER", "Other"


class PriceSource(models.TextChoices):
    MANUAL = "MANUAL", "Manual"
    CSV = "CSV", "CSV import"
    API = "API", "Market data API"


class Security(models.Model):
    ticker = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=200)
    isin = models.CharField("ISIN", max_length=12, blank=True)
    exchange = models.CharField(max_length=80, blank=True)
    currency = models.CharField(max_length=3, choices=Currency, default=Currency.EUR)
    security_type = models.CharField(max_length=16, choices=SecurityType)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["ticker"]
        verbose_name_plural = "securities"

    def __str__(self) -> str:
        return f"{self.ticker} - {self.name}"


class PriceSnapshot(ImmutableModel):
    security = models.ForeignKey(Security, on_delete=models.PROTECT, related_name="prices")
    timestamp = models.DateTimeField(db_index=True)
    price = ExactDecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    currency = models.CharField(max_length=3, choices=Currency, default=Currency.EUR)
    source = models.CharField(max_length=16, choices=PriceSource, default=PriceSource.MANUAL)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="price_snapshots_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gt=0), name="price_snapshot_positive"),
            models.UniqueConstraint(
                fields=["security", "timestamp", "source"],
                name="unique_security_price_source_timestamp",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.security.ticker} {self.price} {self.currency} at {self.timestamp}"
