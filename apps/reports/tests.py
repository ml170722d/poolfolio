from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import UserProfile, UserRole
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import CashBalance, LedgerEvent
from apps.ledger.services import FundingAllocation, buy_investment, record_external_deposit
from apps.members.models import Member
from apps.portfolio.history import portfolio_timeline
from apps.reports.importers import ManualCSVImporter
from apps.securities.models import Security, SecurityType
from apps.securities.services import record_price

D = Decimal
START = datetime(2025, 1, 1, 10, tzinfo=UTC)


@pytest.fixture
def viewer():
    user = get_user_model().objects.create_user(username="report-viewer", password="test-pass-123")
    UserProfile.objects.create(user=user, role=UserRole.READ_ONLY)
    return user


@pytest.mark.django_db
def test_all_report_pages_render_for_read_only_user(client, viewer):
    client.force_login(viewer)
    for route_name in (
        "reports:index",
        "reports:current_ownership",
        "reports:member_statement",
        "reports:fund_ownership",
        "reports:contributions",
        "reports:ledger",
    ):
        response = client.get(reverse(route_name))
        assert response.status_code == 200, route_name


@pytest.mark.django_db
def test_member_statement_separates_external_flow_from_investment_gain(client, viewer):
    father = Member.objects.create(name="Father")
    security = Security.objects.create(
        ticker="VWRL",
        name="Vanguard FTSE All-World ETF",
        security_type=SecurityType.ETF,
    )
    record_external_deposit(member=father, amount=D("100"), timestamp=START)
    buy_investment(
        security=security,
        share_quantity=D("1"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("100"))],
        timestamp=START,
    )
    record_price(
        security=security,
        price=D("120"),
        timestamp=datetime(2025, 1, 2, 10, tzinfo=UTC),
    )
    client.force_login(viewer)
    response = client.get(
        reverse("reports:member_statement"),
        {"member": father.pk, "start_date": "2025-01-01", "end_date": "2025-01-02"},
    )

    assert response.status_code == 200
    statement = response.context["statement"]
    assert statement["opening_value"] == D("0")
    assert statement["deposits"] == D("100")
    assert statement["withdrawals"] == D("0")
    assert statement["gain_loss"] == D("20")
    assert statement["closing_value"] == D("120")


@pytest.mark.django_db
def test_timeline_reconstructs_each_price_and_ledger_timestamp():
    father = Member.objects.create(name="Father")
    security = Security.objects.create(
        ticker="VWRL",
        name="Vanguard FTSE All-World ETF",
        security_type=SecurityType.ETF,
    )
    record_external_deposit(member=father, amount=D("100"), timestamp=START)
    buy_investment(
        security=security,
        share_quantity=D("1"),
        security_price=D("100"),
        allocations=[FundingAllocation(father, D("100"))],
        timestamp=START,
    )
    later = datetime(2025, 2, 1, 10, tzinfo=UTC)
    record_price(security=security, price=D("130"), timestamp=later)

    timeline = portfolio_timeline(as_of=later)
    assert [point.timestamp for point in timeline] == [START, later]
    assert timeline[0].valuation.members[father.pk].total_value == D("100")
    assert timeline[1].valuation.members[father.pk].total_value == D("130")


@pytest.mark.django_db
def test_transaction_csv_export_preserves_exact_decimal_text(client, viewer):
    father = Member.objects.create(name="Father")
    record_external_deposit(
        member=father,
        amount=D("100.12345678"),
        timestamp=START,
        external_reference="BANK-EXACT-1",
    )
    client.force_login(viewer)
    response = client.get(reverse("reports:transactions_csv"))

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    content = response.content.decode()
    assert "100.12345678" in content
    assert "BANK-EXACT-1" in content


@pytest.mark.django_db
def test_manual_csv_import_posts_through_accounting_services():
    father = Member.objects.create(name="Father")
    text = "\n".join(
        (
            "event_type,timestamp,external_reference,member,amount,notes",
            "EXTERNAL_DEPOSIT,2025-01-01T10:00:00+00:00,BANK-CSV-1,Father,250.25,Imported",
        )
    )
    result = ManualCSVImporter().import_text(text)

    assert result.imported_rows == 1
    assert LedgerEvent.objects.get().external_reference == "BANK-CSV-1"
    assert CashBalance.objects.get(member=father).amount == D("250.25")


@pytest.mark.django_db
def test_duplicate_csv_reference_rolls_back_every_row():
    Member.objects.create(name="Father")
    text = "\n".join(
        (
            "event_type,timestamp,external_reference,member,amount",
            "EXTERNAL_DEPOSIT,2025-01-01T10:00:00+00:00,DUPLICATE-1,Father,100",
            "EXTERNAL_DEPOSIT,2025-01-02T10:00:00+00:00,DUPLICATE-1,Father,50",
        )
    )
    with pytest.raises(AccountingError, match="CSV row 3"):
        ManualCSVImporter().import_text(text)

    assert LedgerEvent.objects.count() == 0
    assert CashBalance.objects.count() == 0
