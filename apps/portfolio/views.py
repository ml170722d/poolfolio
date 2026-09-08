from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.authorization import admin_required
from apps.funds.models import FundStatus
from apps.members.models import Member
from apps.portfolio.engine import value_portfolio
from apps.portfolio.forms import ReconciliationForm, ReconciliationLineFormSet
from apps.portfolio.models import Reconciliation, ReconciliationLine
from apps.securities.models import Security
from poolfolio.decimal_utils import ZERO, money_value, quantity_value


@login_required
def dashboard(request):
    portfolio = value_portfolio()
    member_rows = [portfolio.members[member.pk] for member in Member.objects.all()]
    fund_rows = [
        fund_value
        for fund_value in portfolio.funds.values()
        if fund_value.fund.status == FundStatus.ACTIVE
    ]
    return render(
        request,
        "portfolio/dashboard.html",
        {
            "portfolio": portfolio,
            "member_rows": member_rows,
            "fund_rows": fund_rows,
            "member_count": Member.objects.filter(active=True).count(),
            "active_fund_count": len(fund_rows),
            "total_cash": portfolio.total_member_cash + portfolio.total_fund_cash,
            "total_market_value": sum(
                (fund.market_value for fund in fund_rows),
                start=ZERO,
            ),
            "total_profit_loss": sum(
                (member.profit_loss for member in member_rows),
                start=ZERO,
            ),
            "chart_labels": [member.member.name for member in member_rows],
            "chart_values": [str(member.total_value) for member in member_rows],
        },
    )


@login_required
def reconciliation_list(request):
    reconciliations = Reconciliation.objects.select_related("created_by").all()
    return render(
        request,
        "portfolio/reconciliation_list.html",
        {"reconciliations": reconciliations},
    )


@login_required
def reconciliation_detail(request, reconciliation_id):
    reconciliation = get_object_or_404(
        Reconciliation.objects.select_related("created_by"), pk=reconciliation_id
    )
    lines = reconciliation.lines.select_related("security")
    return render(
        request,
        "portfolio/reconciliation_detail.html",
        {"reconciliation": reconciliation, "lines": lines},
    )


@login_required
@admin_required
@transaction.atomic
def reconciliation_create(request):
    initial_lines = [
        {"security": security.pk}
        for security in Security.objects.filter(funds__status=FundStatus.ACTIVE).distinct()
    ]
    form = ReconciliationForm(request.POST or None)
    formset = ReconciliationLineFormSet(
        request.POST or None,
        initial=initial_lines,
        prefix="positions",
    )
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        timestamp = form.cleaned_data["timestamp"]
        portfolio = value_portfolio(as_of=timestamp)
        reconciliation = Reconciliation.objects.create(
            timestamp=timestamp,
            broker_cash=form.cleaned_data["broker_cash"],
            broker_net_liquidation_value=form.cleaned_data["broker_net_liquidation_value"],
            app_cash=money_value(portfolio.total_member_cash + portfolio.total_fund_cash),
            app_net_liquidation_value=money_value(portfolio.total_value),
            tolerance=form.cleaned_data["tolerance"],
            notes=form.cleaned_data["notes"],
            created_by=request.user,
        )
        for line_form in formset:
            line = line_form.cleaned_data
            security = line.get("security")
            if security is None:
                continue
            matching_funds = [
                fund_value
                for fund_value in portfolio.funds.values()
                if fund_value.fund.security_id == security.pk
            ]
            app_quantity = sum(
                (fund_value.security_quantity for fund_value in matching_funds), start=ZERO
            )
            app_market_value = sum(
                (fund_value.market_value for fund_value in matching_funds), start=ZERO
            )
            app_price = next(
                (
                    fund_value.security_price
                    for fund_value in matching_funds
                    if fund_value.security_price is not None
                ),
                None,
            )
            broker_market_value = line.get("broker_market_value")
            if broker_market_value is None:
                broker_market_value = line["broker_quantity"] * line["broker_price"]
            ReconciliationLine.objects.create(
                reconciliation=reconciliation,
                security=security,
                broker_quantity=quantity_value(line["broker_quantity"]),
                app_quantity=quantity_value(app_quantity),
                broker_price=line.get("broker_price"),
                app_price=app_price,
                broker_market_value=money_value(broker_market_value),
                app_market_value=money_value(app_market_value),
            )
        messages.success(request, "Broker comparison saved without changing ownership.")
        return redirect(
            "portfolio:reconciliation_detail",
            reconciliation_id=reconciliation.pk,
        )
    return render(
        request,
        "portfolio/reconciliation_form.html",
        {"form": form, "formset": formset},
    )
