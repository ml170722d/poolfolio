from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.authorization import admin_required
from apps.ledger.models import LedgerEvent
from apps.members.forms import MemberForm
from apps.members.models import Member
from apps.portfolio.engine import value_portfolio
from apps.portfolio.history import portfolio_timeline


@login_required
def member_list(request):
    valuation = value_portfolio()
    rows = [(member, valuation.members[member.pk]) for member in Member.objects.all()]
    return render(request, "members/member_list.html", {"rows": rows})


@login_required
def member_detail(request, member_id):
    member = get_object_or_404(Member, pk=member_id)
    portfolio = value_portfolio()
    member_value = portfolio.members[member.pk]
    holdings = [
        {
            "fund": fund_value.fund,
            "units": fund_value.member_units[member.pk],
            "percentage": fund_value.member_units[member.pk] / fund_value.total_units * 100,
            "value": fund_value.member_values[member.pk],
            "unit_nav": fund_value.unit_nav,
        }
        for fund_value in portfolio.funds.values()
        if member.pk in fund_value.member_units
    ]
    transactions = LedgerEvent.objects.filter(
        Q(member=member) | Q(counterparty_member=member)
    ).select_related("fund", "security", "created_by")
    timeline = portfolio_timeline()
    return render(
        request,
        "members/member_detail.html",
        {
            "member": member,
            "member_value": member_value,
            "holdings": holdings,
            "transactions": transactions[:100],
            "history_labels": [point.timestamp.isoformat() for point in timeline],
            "history_values": [
                str(point.valuation.members[member.pk].total_value) for point in timeline
            ],
            "history_contributions": [
                str(point.valuation.members[member.pk].net_contributions) for point in timeline
            ],
            "history_percentages": [
                str(point.valuation.members[member.pk].ownership_percentage) for point in timeline
            ],
        },
    )


@login_required
@admin_required
def member_create(request):
    form = MemberForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        messages.success(request, f"{member.name} was created.")
        return redirect("members:detail", member_id=member.pk)
    return render(request, "generic_form.html", {"form": form, "title": "Add member"})


@login_required
@admin_required
def member_update(request, member_id):
    member = get_object_or_404(Member, pk=member_id)
    form = MemberForm(request.POST or None, instance=member)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"{member.name} was updated.")
        return redirect("members:detail", member_id=member.pk)
    return render(request, "generic_form.html", {"form": form, "title": f"Edit {member.name}"})
