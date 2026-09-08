from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from apps.ledger.models import LedgerEvent
from apps.portfolio.engine import PortfolioValuation, value_portfolio
from apps.securities.models import PriceSnapshot


@dataclass(frozen=True)
class HistoricalValuation:
    timestamp: datetime
    valuation: PortfolioValuation


def _sample_timestamps(timestamps: list[datetime], max_points: int) -> list[datetime]:
    if len(timestamps) <= max_points:
        return timestamps
    indexes = {(len(timestamps) - 1) * point // (max_points - 1) for point in range(max_points)}
    return [timestamps[index] for index in sorted(indexes)]


def portfolio_timeline(
    *, as_of: datetime | None = None, max_points: int = 250
) -> tuple[HistoricalValuation, ...]:
    effective_time = as_of or timezone.now()
    event_times = LedgerEvent.objects.filter(timestamp__lte=effective_time).values_list(
        "timestamp", flat=True
    )
    price_times = PriceSnapshot.objects.filter(timestamp__lte=effective_time).values_list(
        "timestamp", flat=True
    )
    timestamps = _sample_timestamps(sorted(set(event_times) | set(price_times)), max_points)
    return tuple(
        HistoricalValuation(timestamp=timestamp, valuation=value_portfolio(as_of=timestamp))
        for timestamp in timestamps
    )
