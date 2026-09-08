from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import UserProfile, UserRole
from apps.ledger.exceptions import AccountingError
from apps.securities.forms import PriceForm, SecurityLookupForm
from apps.securities.market_data import SecurityQuote
from apps.securities.models import PriceSnapshot, PriceSource, Security, SecurityType
from apps.securities.services import create_security_from_lookup


class FakeProvider:
	quote = SecurityQuote(
		ticker="VWRL.AS",
		name="Vanguard FTSE All-World UCITS ETF",
		exchange="Amsterdam",
		currency="EUR",
		security_type=SecurityType.ETF,
		price=Decimal("162.36"),
		timestamp=datetime(2026, 9, 8, 15, tzinfo=UTC),
	)

	def lookup(self, *, ticker="", isin=""):
		return self.quote

	def get_latest_quote(self, ticker):
		return self.quote


@pytest.mark.django_db
def test_identifier_lookup_creates_security_and_initial_price_atomically():
	security, snapshot = create_security_from_lookup(
		isin="ie00b3rbwm25",
		provider=FakeProvider(),
	)

	assert security.ticker == "VWRL.AS"
	assert security.isin == "IE00B3RBWM25"
	assert security.name == "Vanguard FTSE All-World UCITS ETF"
	assert security.exchange == "Amsterdam"
	assert security.currency == "EUR"
	assert security.security_type == SecurityType.ETF
	assert snapshot.price == Decimal("162.36")
	assert snapshot.source == PriceSource.API


def test_security_lookup_form_requires_ticker_or_isin():
	form = SecurityLookupForm(data={"ticker": "", "isin": ""})
	assert not form.is_valid()
	assert "Enter a ticker or ISIN" in str(form.non_field_errors())

	form = SecurityLookupForm(data={"ticker": "vwrl.as", "isin": ""})
	assert form.is_valid()
	assert form.cleaned_data["ticker"] == "VWRL.AS"


def test_manual_price_input_uses_three_decimal_places():
	assert PriceForm.base_fields["price"].decimal_places == 3
	assert PriceForm.base_fields["price"].widget.attrs["step"] == "0.001"


@pytest.mark.django_db
def test_price_refresh_returns_stored_price_when_provider_is_unavailable(
	client, monkeypatch
):
	user = get_user_model().objects.create_user(username="admin", password="password")
	UserProfile.objects.create(user=user, role=UserRole.ADMIN)
	security = Security.objects.create(
		ticker="VWRL.AS",
		name="Vanguard FTSE All-World UCITS ETF",
		security_type=SecurityType.ETF,
	)
	PriceSnapshot.objects.create(
		security=security,
		timestamp=datetime(2026, 9, 7, tzinfo=UTC),
		price=Decimal("161.25"),
		source=PriceSource.MANUAL,
	)

	def unavailable(**kwargs):
		raise AccountingError("Provider offline")

	monkeypatch.setattr("apps.securities.views.refresh_latest_price", unavailable)
	client.force_login(user)
	response = client.post(reverse("securities:price_refresh", args=[security.pk]))

	assert response.status_code == 200
	assert response.json()["price"] == "161.25000000"
	assert response.json()["stale"] is True


@pytest.mark.django_db
def test_security_create_view_needs_only_identifier_and_fetches_metadata(
	client, monkeypatch
):
	user = get_user_model().objects.create_user(username="admin", password="password")
	UserProfile.objects.create(user=user, role=UserRole.ADMIN)
	monkeypatch.setattr(
		"apps.securities.services.YahooFinanceProvider",
		lambda: FakeProvider(),
	)
	client.force_login(user)

	response = client.post(
		reverse("securities:create"),
		{"ticker": "", "isin": "IE00B3RBWM25"},
	)

	assert response.status_code == 302
	security = Security.objects.get()
	assert security.ticker == "VWRL.AS"
	assert security.name == "Vanguard FTSE All-World UCITS ETF"
	assert security.prices.get().source == PriceSource.API


@pytest.mark.django_db
def test_price_refresh_tracks_successful_api_quote(client, monkeypatch):
	user = get_user_model().objects.create_user(username="admin", password="password")
	UserProfile.objects.create(user=user, role=UserRole.ADMIN)
	security = Security.objects.create(
		ticker="VWRL.AS",
		name="Vanguard FTSE All-World UCITS ETF",
		security_type=SecurityType.ETF,
	)
	monkeypatch.setattr(
		"apps.securities.services.YahooFinanceProvider",
		lambda: FakeProvider(),
	)
	client.force_login(user)

	response = client.post(reverse("securities:price_refresh", args=[security.pk]))

	assert response.status_code == 200
	assert response.json()["price"] == "162.36000000"
	assert response.json()["stale"] is False
	assert security.prices.get().source == PriceSource.API
