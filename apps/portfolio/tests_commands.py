from datetime import UTC, datetime
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command

from apps.ledger.models import CashBalance
from apps.ledger.services import record_external_deposit
from apps.members.models import Member


@pytest.mark.django_db
def test_rebuild_and_check_accounting_commands_recreate_projection():
    father = Member.objects.create(name="Father")
    record_external_deposit(
        member=father,
        amount=Decimal("100"),
        timestamp=datetime(2025, 1, 1, tzinfo=UTC),
    )
    CashBalance.objects.all().delete()
    output = StringIO()

    call_command("rebuild_portfolio", stdout=output)
    call_command("check_accounting", stdout=output)

    assert CashBalance.objects.get(member=father).amount == Decimal("100")
    assert "All accounting invariants passed" in output.getvalue()
