from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import UserProfile, UserRole
from apps.ledger.forms import BuyInvestmentForm, MemberAmountForm
from apps.ledger.models import CashBalance, EventType, LedgerEvent
from apps.ledger.services import FundingAllocation, buy_investment, record_external_deposit
from apps.members.models import Member
from apps.portfolio.models import Reconciliation
from apps.securities.models import PriceSnapshot, PriceSource, Security, SecurityType

User = get_user_model()


@pytest.fixture
def admin_user():
    user = User.objects.create_user(username="family-admin", password="test-password-123")
    UserProfile.objects.create(user=user, role=UserRole.ADMIN)
    return user


@pytest.fixture
def read_only_user():
    user = User.objects.create_user(username="viewer", password="test-password-123")
    UserProfile.objects.create(user=user, role=UserRole.READ_ONLY)
    return user


@pytest.mark.django_db
def test_financial_pages_require_authentication(client):
    response = client.get(reverse("portfolio:dashboard"))
    assert response.status_code == 302
    assert reverse("login") in response.url


@pytest.mark.django_db
def test_read_only_user_can_view_but_cannot_open_transaction_entry(client, read_only_user):
    client.force_login(read_only_user)
    assert client.get(reverse("portfolio:dashboard")).status_code == 200
    assert client.get(reverse("ledger:list")).status_code == 200
    assert client.get(reverse("ledger:menu")).status_code == 403
    assert client.get(reverse("members:create")).status_code == 403


@pytest.mark.django_db
def test_admin_records_deposit_through_form_and_dashboard_renders_value(client, admin_user):
    father = Member.objects.create(name="Father")
    client.force_login(admin_user)
    response = client.post(
        reverse("ledger:deposit"),
        {
            "member": father.pk,
            "amount": "13700.00",
            "timestamp": datetime(2025, 1, 1, 10, tzinfo=UTC).isoformat(),
            "external_reference": "BANK-001",
            "notes": "Initial family contribution",
        },
    )

    assert response.status_code == 302
    event = LedgerEvent.objects.get(event_type=EventType.EXTERNAL_DEPOSIT)
    assert event.member == father
    assert event.cash_amount == Decimal("13700")
    assert event.created_by == admin_user
    assert CashBalance.objects.get(member=father).amount == Decimal("13700")

    dashboard = client.get(reverse("portfolio:dashboard"))
    assert dashboard.status_code == 200
    assert b"Father" in dashboard.content
    assert b"13,700.00" in dashboard.content


@pytest.mark.django_db
def test_admin_can_render_every_transaction_form(client, admin_user):
    client.force_login(admin_user)
    route_names = (
        "ledger:deposit",
        "ledger:withdrawal",
        "ledger:buy",
        "ledger:sell",
        "ledger:subscribe",
        "ledger:redeem",
        "ledger:dividend",
        "ledger:fee",
        "ledger:tax",
        "ledger:stock_split",
        "ledger:cash_transfer",
        "ledger:switch",
        "securities:price_create",
    )
    for route_name in route_names:
        response = client.get(reverse(route_name))
        assert response.status_code == 200, route_name


@pytest.mark.django_db
def test_transaction_forms_generate_reference_and_use_human_scale_precision():
    deposit_form = MemberAmountForm()
    reference = deposit_form["external_reference"].value()
    assert reference.startswith("PF-")

    buy_form = BuyInvestmentForm()
    assert buy_form.fields["share_quantity"].decimal_places == 6
    assert buy_form.fields["security_price"].decimal_places == 3
    assert buy_form.fields["fee"].decimal_places == 2

    security = Security.objects.create(
        ticker="VWRL.AS",
        name="Vanguard FTSE All-World UCITS ETF",
        security_type=SecurityType.ETF,
    )
    PriceSnapshot.objects.create(
        security=security,
        timestamp=datetime(2026, 9, 8, tzinfo=UTC),
        price=Decimal("162.36000000"),
        source=PriceSource.API,
    )
    buy_form = BuyInvestmentForm()
    assert buy_form["security_price"].value() == "162.360"


@pytest.mark.django_db
def test_reconciliation_matches_without_posting_ledger_adjustment(client, admin_user):
    father = Member.objects.create(name="Father")
    security = Security.objects.create(
        ticker="VWRL",
        name="Vanguard FTSE All-World ETF",
        security_type=SecurityType.ETF,
    )
    timestamp = datetime(2025, 1, 1, 10, tzinfo=UTC)
    record_external_deposit(member=father, amount=Decimal("100"), timestamp=timestamp)
    buy_investment(
        security=security,
        share_quantity=Decimal("1"),
        security_price=Decimal("100"),
        allocations=[FundingAllocation(father, Decimal("100"))],
        timestamp=timestamp,
    )
    ledger_count = LedgerEvent.objects.count()
    client.force_login(admin_user)
    response = client.post(
        reverse("portfolio:reconciliation_create"),
        {
            "timestamp": timestamp.isoformat(),
            "broker_cash": "0",
            "broker_net_liquidation_value": "100",
            "tolerance": "0.05",
            "notes": "Month end check",
            "positions-TOTAL_FORMS": "9",
            "positions-INITIAL_FORMS": "1",
            "positions-MIN_NUM_FORMS": "0",
            "positions-MAX_NUM_FORMS": "100",
            "positions-0-security": str(security.pk),
            "positions-0-broker_quantity": "1",
            "positions-0-broker_price": "100",
            "positions-0-broker_market_value": "100",
        },
    )

    assert response.status_code == 302
    reconciliation = Reconciliation.objects.get()
    assert reconciliation.is_match
    assert reconciliation.difference == Decimal("0")
    assert reconciliation.lines.get().quantity_difference == Decimal("0")
    assert LedgerEvent.objects.count() == ledger_count
