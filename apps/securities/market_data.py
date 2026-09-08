import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from apps.securities.models import SecurityType

YAHOO_SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
OPENFIGI_MAPPING_URL = "https://api.openfigi.com/v3/mapping"
USER_AGENT = "Mozilla/5.0 Poolfolio/1.0"


class MarketDataError(Exception):
    pass


@dataclass(frozen=True)
class SecurityQuote:
    ticker: str
    name: str
    exchange: str
    currency: str
    security_type: str
    price: Decimal
    timestamp: datetime


class YahooFinanceProvider:
    def __init__(self, *, timeout: int = 8):
        self.timeout = timeout

    def _request_json(self, url: str, *, payload=None):
        data = None
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(url, data=data, headers=headers)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"), parse_float=Decimal)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise MarketDataError("Market-data lookup is temporarily unavailable") from exc

    def _search(self, query: str, *, count: int = 20) -> list[dict]:
        url = f"{YAHOO_SEARCH_URL}?{urlencode({'q': query, 'quotesCount': count, 'newsCount': 0})}"
        payload = self._request_json(url)
        return [
            quote
            for quote in payload.get("quotes", [])
            if quote.get("symbol") and quote.get("quoteType") in {"ETF", "EQUITY", "STOCK"}
        ]

    def _isin_tickers(self, isin: str) -> set[str]:
        payload = self._request_json(
            OPENFIGI_MAPPING_URL,
            payload=[{"idType": "ID_ISIN", "idValue": isin}],
        )
        if not payload or not payload[0].get("data"):
            return set()
        return {
            item["ticker"].upper()
            for item in payload[0]["data"]
            if item.get("ticker")
        }

    def _quote(self, symbol: str, *, fallback: dict | None = None) -> SecurityQuote:
        query = urlencode({"range": "1d", "interval": "1d"})
        url = f"{YAHOO_CHART_URL.format(symbol=symbol)}?{query}"
        payload = self._request_json(url)
        chart = payload.get("chart", {})
        results = chart.get("result") or []
        if not results:
            raise MarketDataError(f"No current quote was found for {symbol}")
        meta = results[0].get("meta", {})
        price = meta.get("regularMarketPrice")
        timestamp = meta.get("regularMarketTime")
        if price is None or timestamp is None:
            raise MarketDataError(f"The current quote for {symbol} is incomplete")
        fallback_type = fallback.get("quoteType", "") if fallback else ""
        instrument_type = meta.get("instrumentType") or fallback_type
        security_type = {
            "ETF": SecurityType.ETF,
            "EQUITY": SecurityType.STOCK,
            "STOCK": SecurityType.STOCK,
        }.get(instrument_type, SecurityType.OTHER)
        return SecurityQuote(
            ticker=meta.get("symbol") or symbol,
            name=(
                meta.get("longName")
                or (fallback or {}).get("longname")
                or meta.get("shortName")
                or (fallback or {}).get("shortname")
                or symbol
            ),
            exchange=meta.get("fullExchangeName") or (fallback or {}).get("exchDisp", ""),
            currency=meta.get("currency") or "",
            security_type=security_type,
            price=Decimal(str(price)),
            timestamp=datetime.fromtimestamp(int(timestamp), tz=UTC),
        )

    @staticmethod
    def _base_ticker(symbol: str) -> str:
        return symbol.split(".", maxsplit=1)[0].upper()

    def lookup(self, *, ticker: str = "", isin: str = "") -> SecurityQuote:
        ticker = ticker.strip().upper()
        isin = isin.strip().upper()
        if not ticker and not isin:
            raise MarketDataError("Enter a ticker or ISIN")

        candidates = self._search(ticker or isin)
        allowed_tickers: set[str] = set()
        if isin:
            allowed_tickers = self._isin_tickers(isin)
            seed_name = next(
                (
                    item.get("longname") or item.get("shortname")
                    for item in candidates
                    if item.get("longname") or item.get("shortname")
                ),
                "",
            )
            if seed_name:
                candidates.extend(self._search(seed_name))

        unique_candidates = []
        seen_symbols = set()
        for candidate in candidates:
            symbol = candidate["symbol"].upper()
            if symbol in seen_symbols:
                continue
            if ticker and symbol != ticker and self._base_ticker(symbol) != ticker:
                continue
            if allowed_tickers and self._base_ticker(symbol) not in allowed_tickers:
                continue
            seen_symbols.add(symbol)
            unique_candidates.append(candidate)

        if ticker:
            unique_candidates.sort(key=lambda item: item["symbol"].upper() != ticker)

        non_eur_currencies = set()
        for candidate in unique_candidates[:12]:
            try:
                quote = self._quote(candidate["symbol"], fallback=candidate)
            except MarketDataError:
                continue
            if quote.currency == "EUR":
                return quote
            if quote.currency:
                non_eur_currencies.add(quote.currency)

        if non_eur_currencies:
            currencies = ", ".join(sorted(non_eur_currencies))
            raise MarketDataError(
                "Poolfolio version 1 requires an EUR-listed symbol. "
                f"The lookup found only {currencies} listings; enter the EUR exchange ticker."
            )
        raise MarketDataError("No supported EUR market listing was found for that ticker or ISIN")

    def get_latest_quote(self, ticker: str) -> SecurityQuote:
        normalized_ticker = ticker.strip().upper()
        try:
            return self._quote(normalized_ticker)
        except MarketDataError:
            return self.lookup(ticker=normalized_ticker)
