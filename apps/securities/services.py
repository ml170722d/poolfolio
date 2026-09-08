from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from apps.ledger.exceptions import AccountingError, MissingHistoricalPrice
from apps.securities.market_data import MarketDataError, SecurityQuote, YahooFinanceProvider
from apps.securities.models import PriceSnapshot, PriceSource, Security
from poolfolio.constants import Currency
from poolfolio.decimal_utils import money_value


class MarketDataProvider(ABC):
    @abstractmethod
    def get_latest_price(self, security: Security) -> Decimal:
        raise NotImplementedError

    @abstractmethod
    def get_historical_price(self, security: Security, timestamp: datetime) -> Decimal:
        raise NotImplementedError


@transaction.atomic
def create_security_from_lookup(
    *,
    ticker: str = "",
    isin: str = "",
    created_by: AbstractBaseUser | None = None,
    provider: YahooFinanceProvider | None = None,
) -> tuple[Security, PriceSnapshot]:
    normalized_ticker = ticker.strip().upper()
    normalized_isin = isin.strip().upper()
    market_data = provider or YahooFinanceProvider()
    try:
        quote = market_data.lookup(ticker=normalized_ticker, isin=normalized_isin)
    except MarketDataError as exc:
        raise AccountingError(str(exc)) from exc

    if Security.objects.filter(ticker__iexact=quote.ticker).exists():
        raise AccountingError(f"Security {quote.ticker} already exists")
    if normalized_isin and Security.objects.filter(isin__iexact=normalized_isin).exists():
        raise AccountingError(f"Security with ISIN {normalized_isin} already exists")

    security = Security.objects.create(
        ticker=quote.ticker,
        name=quote.name,
        isin=normalized_isin,
        exchange=quote.exchange,
        currency=quote.currency,
        security_type=quote.security_type,
    )
    snapshot = record_price(
        security=security,
        timestamp=quote.timestamp,
        price=quote.price,
        currency=quote.currency,
        source=PriceSource.API,
        created_by=created_by,
    )
    return security, snapshot


@transaction.atomic
def refresh_latest_price(
    *,
    security: Security,
    created_by: AbstractBaseUser | None = None,
    provider: YahooFinanceProvider | None = None,
) -> PriceSnapshot:
    market_data = provider or YahooFinanceProvider()
    try:
        quote: SecurityQuote = market_data.get_latest_quote(security.ticker)
    except MarketDataError as exc:
        raise AccountingError(str(exc)) from exc
    if quote.currency != security.currency:
        raise AccountingError(
            f"Quote currency {quote.currency} does not match "
            f"{security.currency} for {security.ticker}"
        )
    return record_price(
        security=security,
        timestamp=quote.timestamp,
        price=quote.price,
        currency=quote.currency,
        source=PriceSource.API,
        created_by=created_by,
    )


def historical_price(security: Security, timestamp: datetime) -> PriceSnapshot:
    snapshot = (
        PriceSnapshot.objects.filter(security=security, timestamp__lte=timestamp)
        .order_by("-timestamp", "-created_at")
        .first()
    )
    if snapshot is None:
        raise MissingHistoricalPrice(
            f"A price for {security.ticker} at or before {timestamp.isoformat()} is required"
        )
    return snapshot


@transaction.atomic
def record_price(
    *,
    security: Security,
    price: Decimal | int | str,
    timestamp: datetime,
    source: str = PriceSource.MANUAL,
    currency: str = Currency.EUR,
    created_by: AbstractBaseUser | None = None,
) -> PriceSnapshot:
    if currency != Currency.EUR or security.currency != Currency.EUR:
        raise AccountingError("Version 1 supports EUR-denominated securities only")
    normalized_price = money_value(price, field_name="price")
    if normalized_price <= 0:
        raise AccountingError("Price must be greater than zero")

    existing = PriceSnapshot.objects.filter(
        security=security,
        timestamp=timestamp,
        source=source,
    ).first()
    if existing is not None:
        if existing.price != normalized_price or existing.currency != currency:
            raise AccountingError(
                "A different immutable price already exists for this security, time, and source"
            )
        return existing

    return PriceSnapshot.objects.create(
        security=security,
        timestamp=timestamp,
        price=normalized_price,
        currency=currency,
        source=source,
        created_by=created_by,
    )
