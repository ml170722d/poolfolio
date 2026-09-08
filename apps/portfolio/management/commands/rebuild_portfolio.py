from django.core.management.base import BaseCommand

from apps.funds.models import FundCashBalance, FundPosition, FundUnitHolding
from apps.ledger.models import CashBalance
from apps.portfolio.invariants import assert_accounting_invariants
from apps.portfolio.projections import rebuild_derived_balances


class Command(BaseCommand):
    help = "Delete and recreate all derived balances from the immutable ledger"

    def handle(self, *args, **options):
        state = rebuild_derived_balances()
        assert_accounting_invariants()
        self.stdout.write(
            self.style.SUCCESS(
                "Rebuilt and verified projections: "
                f"{CashBalance.objects.count()} cash balances, "
                f"{FundCashBalance.objects.count()} Fund cash balances, "
                f"{FundPosition.objects.count()} positions, "
                f"{FundUnitHolding.objects.count()} unit holdings; "
                f"{len(state.member_units)} ledger holdings replayed."
            )
        )
