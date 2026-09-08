from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.accounts.authorization import admin_required
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import LedgerEvent
from apps.members.models import Member
from apps.portfolio.engine import value_portfolio
from apps.reports.exports import (
    export_current_portfolio,
    export_fund_ownership,
    export_members,
    export_price_history,
    export_transactions,
)
from apps.reports.forms import MemberStatementForm, TransactionImportForm
from apps.reports.importers import ManualCSVImporter
from poolfolio.decimal_utils import ZERO


def _aware(day, boundary):
    return timezone.make_aware(datetime.combine(day, boundary))


@login_required
def report_index(request):
    return render(request, "reports/report_index.html")


@login_required
def current_ownership(request):
    portfolio = value_portfolio()
    return render(
        request,
        "reports/current_ownership.html",
        {"portfolio": portfolio, "members": portfolio.members.values()},
    )


@login_required
def fund_ownership(request):
    portfolio = value_portfolio()
    funds = [
        {
            "value": fund_value,
            "owners": [
                {
                    "member": portfolio.members[member_id].member,
                    "units": units,
                    "percentage": units / fund_value.total_units * 100,
                    "current_value": fund_value.member_values[member_id],
                }
                for member_id, units in fund_value.member_units.items()
            ],
        }
        for fund_value in portfolio.funds.values()
    ]
    return render(
        request,
        "reports/fund_ownership.html",
        {"portfolio": portfolio, "funds": funds},
    )


@login_required
def contribution_report(request):
    portfolio = value_portfolio()
    return render(
        request,
        "reports/contributions.html",
        {"members": portfolio.members.values()},
    )


@login_required
def transaction_ledger(request):
    events = LedgerEvent.objects.select_related(
        "member", "counterparty_member", "fund", "security", "created_by"
    ).order_by("timestamp", "created_at", "sequence")
    return render(request, "reports/transaction_ledger.html", {"events": events})


@login_required
def member_statement(request):
    first_event = LedgerEvent.objects.order_by("timestamp").first()
    default_start = first_event.timestamp.date() if first_event else timezone.localdate()
    initial = {
        "member": request.GET.get("member") or Member.objects.values_list("pk", flat=True).first(),
        "start_date": request.GET.get("start_date") or default_start,
        "end_date": request.GET.get("end_date") or timezone.localdate(),
    }
    form = MemberStatementForm(request.GET or None, initial=initial)
    statement = None
    if form.is_valid():
        member = form.cleaned_data["member"]
        period_start = _aware(form.cleaned_data["start_date"], time.min)
        period_end = _aware(form.cleaned_data["end_date"], time.max)
        opening_time = period_start - timedelta(microseconds=1)
        opening = value_portfolio(as_of=opening_time)
        closing = value_portfolio(as_of=period_end)
        opening_member = opening.members[member.pk]
        closing_member = closing.members[member.pk]
        deposits = closing_member.deposits - opening_member.deposits
        withdrawals = closing_member.withdrawals - opening_member.withdrawals
        gain_loss = closing_member.total_value - opening_member.total_value - deposits + withdrawals
        holdings = [
            {
                "fund": fund_value.fund,
                "units": fund_value.member_units[member.pk],
                "unit_nav": fund_value.unit_nav,
                "value": fund_value.member_values[member.pk],
            }
            for fund_value in closing.funds.values()
            if member.pk in fund_value.member_units
        ]
        statement = {
            "member": member,
            "start": form.cleaned_data["start_date"],
            "end": form.cleaned_data["end_date"],
            "opening_value": opening_member.total_value,
            "deposits": deposits,
            "withdrawals": withdrawals,
            "gain_loss": gain_loss,
            "closing_value": closing_member.total_value,
            "percentage": closing_member.ownership_percentage,
            "holdings": holdings,
        }
    elif not Member.objects.exists():
        statement = {
            "member": None,
            "opening_value": ZERO,
            "deposits": ZERO,
            "withdrawals": ZERO,
            "gain_loss": ZERO,
            "closing_value": ZERO,
            "percentage": ZERO,
            "holdings": [],
        }
    return render(
        request,
        "reports/member_statement.html",
        {"form": form, "statement": statement},
    )


@login_required
def members_csv(request):
    return export_members()


@login_required
def transactions_csv(request):
    return export_transactions()


@login_required
def fund_ownership_csv(request):
    return export_fund_ownership()


@login_required
def current_portfolio_csv(request):
    return export_current_portfolio()


@login_required
def price_history_csv(request):
    return export_price_history()


@login_required
@admin_required
def transaction_import(request):
    form = TransactionImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            text = form.cleaned_data["csv_file"].read().decode("utf-8-sig")
            result = ManualCSVImporter().import_text(text, created_by=request.user)
        except (UnicodeDecodeError, AccountingError) as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, f"Imported {result.imported_rows} CSV rows atomically.")
            return redirect("ledger:list")
    return render(
        request,
        "reports/transaction_import.html",
        {"form": form},
    )
