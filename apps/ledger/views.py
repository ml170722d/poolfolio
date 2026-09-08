from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.authorization import admin_required
from apps.funds.models import Fund, FundStatus
from apps.ledger.exceptions import AccountingError
from apps.ledger.forms import (
    BuyInvestmentForm,
    CashTransferForm,
    CostForm,
    DividendForm,
    FundingAllocationFormSet,
    FundRedemptionForm,
    FundSubscriptionForm,
    MemberAmountForm,
    SellInvestmentForm,
    StockSplitForm,
    SwitchInvestmentForm,
)
from apps.ledger.models import EventType, LedgerEvent
from apps.ledger.services import (
    FundingAllocation,
    buy_investment,
    buy_security_from_fund_cash,
    pro_rata_available_cash,
    record_account_wide_cost_pro_rata,
    record_dividend,
    record_external_deposit,
    record_external_withdrawal,
    record_fee,
    record_stock_split,
    record_tax,
    redeem_from_fund,
    reverse_event_group,
    sell_security,
    subscribe_many,
    switch_investment,
    transfer_member_cash,
)
from poolfolio.decimal_utils import settlement_money_value


def _add_service_error(form, exc: AccountingError) -> None:
    form.add_error(None, exc)


@login_required
def transaction_list(request):
    events = LedgerEvent.objects.select_related(
        "member", "counterparty_member", "fund", "security", "created_by", "reversal_of"
    ).order_by("-timestamp", "-created_at", "-sequence")
    return render(request, "ledger/transaction_list.html", {"events": events[:500]})


@login_required
def transaction_detail(request, event_id):
    event = get_object_or_404(LedgerEvent, pk=event_id)
    group = LedgerEvent.objects.filter(group_id=event.group_id).select_related(
        "member", "counterparty_member", "fund", "security", "created_by", "reversal_of"
    )
    return render(request, "ledger/transaction_detail.html", {"event": event, "group": group})


@login_required
@admin_required
def transaction_menu(request):
    return render(request, "ledger/transaction_menu.html")


def _member_amount_operation(request, *, title, service):
    form = MemberAmountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            service(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, f"{title} recorded.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": title})


@login_required
@admin_required
def deposit(request):
    return _member_amount_operation(request, title="Deposit money", service=record_external_deposit)


@login_required
@admin_required
def withdrawal(request):
    return _member_amount_operation(
        request,
        title="Withdraw money",
        service=record_external_withdrawal,
    )


@login_required
@admin_required
def subscribe(request):
    form = FundSubscriptionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data.copy()
        member = cleaned.pop("member")
        amount = cleaned.pop("amount")
        try:
            subscribe_many(
                allocations=[FundingAllocation(member, amount)],
                created_by=request.user,
                **cleaned,
            )
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Cash transferred into the Fund at its pre-transfer NAV.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Transfer cash into Fund"})


@login_required
@admin_required
def redeem(request):
    form = FundRedemptionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            redeem_from_fund(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Fund units redeemed to member cash.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Redeem Fund units"})


@login_required
@admin_required
def buy(request):
    form = BuyInvestmentForm(request.POST or None)
    formset = FundingAllocationFormSet(request.POST or None, prefix="funding")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        cleaned = form.cleaned_data.copy()
        use_fund_cash = cleaned.pop("use_fund_cash")
        allocate_pro_rata = cleaned.pop("allocate_pro_rata")
        valuation_price = cleaned.pop("valuation_price")
        try:
            if use_fund_cash:
                fund = Fund.objects.filter(
                    security=cleaned.pop("security"), status=FundStatus.ACTIVE
                ).first()
                if fund is None:
                    raise AccountingError("No active Fund exists for a Fund-cash purchase")
                buy_security_from_fund_cash(fund=fund, created_by=request.user, **cleaned)
            else:
                if allocate_pro_rata:
                    total_cost = settlement_money_value(
                        cleaned["share_quantity"] * cleaned["security_price"] + cleaned["fee"]
                    )
                    allocations = pro_rata_available_cash(
                        amount=total_cost,
                        timestamp=cleaned["timestamp"],
                    )
                else:
                    allocations = [
                        FundingAllocation(row["member"], row["amount"])
                        for row in (allocation_form.cleaned_data for allocation_form in formset)
                        if row.get("member")
                    ]
                buy_investment(
                    allocations=allocations,
                    valuation_price=valuation_price,
                    created_by=request.user,
                    **cleaned,
                )
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Investment purchase recorded atomically.")
            return redirect("ledger:list")
    return render(
        request,
        "ledger/buy_form.html",
        {"form": form, "formset": formset, "title": "Buy investment"},
    )


@login_required
@admin_required
def sell(request):
    form = SellInvestmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            sell_security(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Investment sale recorded; member units were unchanged.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Sell investment"})


@login_required
@admin_required
def dividend(request):
    form = DividendForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            record_dividend(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Dividend retained inside the Fund.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Record dividend"})


def _cost_operation(request, *, title, service, event_type):
    form = CostForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data.copy()
        target = cleaned.pop("charge_to")
        if target == "PRO_RATA":
            cleaned.pop("fund")
            cleaned.pop("member")
        elif target == "FUND":
            cleaned.pop("member")
        else:
            cleaned.pop("fund")
        try:
            if target == "PRO_RATA":
                record_account_wide_cost_pro_rata(
                    event_type=event_type,
                    created_by=request.user,
                    **cleaned,
                )
            else:
                service(created_by=request.user, **cleaned)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, f"{title} recorded.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": title})


@login_required
@admin_required
def fee(request):
    return _cost_operation(
        request,
        title="Record fee",
        service=record_fee,
        event_type=EventType.FEE,
    )


@login_required
@admin_required
def tax(request):
    return _cost_operation(
        request,
        title="Record tax",
        service=record_tax,
        event_type=EventType.TAX,
    )


@login_required
@admin_required
def stock_split(request):
    form = StockSplitForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            record_stock_split(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Stock split recorded without changing member units.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Record stock split"})


@login_required
@admin_required
def cash_transfer(request):
    form = CashTransferForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            transfer_member_cash(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Beneficial cash transfer recorded.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Transfer member cash"})


@login_required
@admin_required
def switch(request):
    form = SwitchInvestmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            switch_investment(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            _add_service_error(form, exc)
        else:
            messages.success(request, "Investment switched while preserving source ownership.")
            return redirect("ledger:list")
    return render(request, "generic_form.html", {"form": form, "title": "Switch investment"})


@login_required
@admin_required
def reverse(request, event_id):
    event = get_object_or_404(LedgerEvent, pk=event_id)
    if request.method != "POST":
        return redirect("ledger:detail", event_id=event.pk)
    notes = request.POST.get("notes", "").strip()
    if not notes:
        messages.error(request, "A reversal reason is required.")
        return redirect("ledger:detail", event_id=event.pk)
    try:
        reverse_event_group(event=event, notes=notes, created_by=request.user)
    except AccountingError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(request, "The complete transaction group was reversed.")
    return redirect("ledger:list")
