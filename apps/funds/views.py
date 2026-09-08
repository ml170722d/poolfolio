from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.authorization import admin_required
from apps.funds.models import Fund
from apps.funds.services import close_fund
from apps.ledger.exceptions import AccountingError
from apps.portfolio.engine import value_portfolio
from apps.portfolio.history import portfolio_timeline


@login_required
def fund_list(request):
    portfolio = value_portfolio()
    rows = [portfolio.funds[fund.pk] for fund in Fund.objects.select_related("security").all()]
    return render(request, "funds/fund_list.html", {"funds": rows})


@login_required
def fund_detail(request, fund_id):
    fund = get_object_or_404(Fund.objects.select_related("security"), pk=fund_id)
    portfolio = value_portfolio()
    fund_value = portfolio.funds[fund.pk]
    owners = [
        {
            "member": portfolio.members[member_id].member,
            "units": units,
            "percentage": units / fund_value.total_units * 100,
            "value": fund_value.member_values[member_id],
        }
        for member_id, units in fund_value.member_units.items()
    ]
    transactions = fund.ledger_events.select_related("member", "security", "created_by").order_by(
        "-timestamp", "-created_at"
    )
    timeline = portfolio_timeline()
    fund_timeline = [point for point in timeline if fund.pk in point.valuation.funds]
    return render(
        request,
        "funds/fund_detail.html",
        {
            "fund": fund,
            "fund_value": fund_value,
            "owners": owners,
            "transactions": transactions[:100],
            "history_labels": [point.timestamp.isoformat() for point in fund_timeline],
            "history_nav": [str(point.valuation.funds[fund.pk].nav) for point in fund_timeline],
            "history_unit_nav": [
                str(point.valuation.funds[fund.pk].unit_nav) for point in fund_timeline
            ],
        },
    )


@login_required
@admin_required
def fund_close(request, fund_id):
    fund = get_object_or_404(Fund, pk=fund_id)
    if request.method == "POST":
        try:
            close_fund(fund=fund)
        except AccountingError as exc:
            messages.error(request, "; ".join(exc.messages))
        else:
            messages.success(request, "The empty Fund was closed and its history was preserved.")
    return redirect("funds:detail", fund_id=fund.pk)
