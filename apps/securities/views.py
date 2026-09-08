from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.authorization import admin_required
from apps.ledger.exceptions import AccountingError
from apps.securities.forms import PriceForm, SecurityForm, SecurityLookupForm
from apps.securities.models import PriceSnapshot, Security
from apps.securities.services import (
    create_security_from_lookup,
    record_price,
    refresh_latest_price,
)


@login_required
def security_list(request):
    rows = [
        (security, security.prices.order_by("-timestamp").first())
        for security in Security.objects.all()
    ]
    return render(request, "securities/security_list.html", {"rows": rows})


@login_required
@admin_required
def security_create(request):
    form = SecurityLookupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            security, snapshot = create_security_from_lookup(
                created_by=request.user,
                **form.cleaned_data,
            )
        except AccountingError as exc:
            form.add_error(None, exc)
        else:
            messages.success(
                request,
                f"Added {security.ticker} and recorded its current price of "
                f"{snapshot.price} {snapshot.currency}.",
            )
            return redirect("securities:list")
    return render(
        request,
        "securities/security_lookup_form.html",
        {"form": form, "title": "Add security"},
    )


@login_required
@admin_required
def security_update(request, security_id):
    security = get_object_or_404(Security, pk=security_id)
    form = SecurityForm(request.POST or None, instance=security)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"{security.ticker} was updated.")
        return redirect("securities:list")
    return render(
        request,
        "generic_form.html",
        {"form": form, "title": f"Edit {security.ticker}"},
    )


@login_required
def price_list(request):
    prices = PriceSnapshot.objects.select_related("security", "created_by").order_by("-timestamp")
    return render(request, "securities/price_list.html", {"prices": prices[:250]})


@login_required
@admin_required
def price_create(request):
    initial = {"security": request.GET.get("security")}
    form = PriceForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            snapshot = record_price(created_by=request.user, **form.cleaned_data)
        except AccountingError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, f"Price recorded for {snapshot.security.ticker}.")
            return redirect("securities:prices")
    return render(request, "generic_form.html", {"form": form, "title": "Update market price"})


@login_required
@admin_required
@require_POST
def price_refresh(request, security_id):
    security = get_object_or_404(Security, pk=security_id, active=True)
    try:
        snapshot = refresh_latest_price(security=security, created_by=request.user)
    except AccountingError as exc:
        latest = security.prices.order_by("-timestamp").first()
        if latest is None:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=503)
        return JsonResponse(
            {
                "price": str(latest.price),
                "currency": latest.currency,
                "timestamp": latest.timestamp.isoformat(),
                "warning": "; ".join(exc.messages),
                "stale": True,
            }
        )
    return JsonResponse(
        {
            "price": str(snapshot.price),
            "currency": snapshot.currency,
            "timestamp": snapshot.timestamp.isoformat(),
            "stale": False,
        }
    )


@login_required
@admin_required
@require_POST
def price_refresh_all(request):
    updated = 0
    failures = []
    for security in Security.objects.filter(active=True).order_by("ticker"):
        try:
            refresh_latest_price(security=security, created_by=request.user)
        except AccountingError as exc:
            failures.append(f"{security.ticker}: {'; '.join(exc.messages)}")
        else:
            updated += 1
    if updated:
        messages.success(request, f"Refreshed current prices for {updated} securities.")
    if failures:
        messages.warning(request, "Could not refresh " + " | ".join(failures))
    return redirect("securities:prices")
