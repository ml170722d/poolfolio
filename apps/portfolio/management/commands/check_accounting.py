from django.core.management.base import BaseCommand, CommandError

from apps.portfolio.invariants import check_accounting_invariants


class Command(BaseCommand):
    help = "Validate portfolio accounting invariants and derived projections"

    def handle(self, *args, **options):
        failures = []
        for result in check_accounting_invariants():
            marker = "PASS" if result.passed else "FAIL"
            style = self.style.SUCCESS if result.passed else self.style.ERROR
            self.stdout.write(style(f"{marker} {result.name}: {result.message}"))
            if not result.passed:
                failures.append(result)
        if failures:
            raise CommandError(f"{len(failures)} accounting invariant(s) failed")
        self.stdout.write(self.style.SUCCESS("All accounting invariants passed."))
