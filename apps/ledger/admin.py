from django.contrib import admin

from apps.ledger.models import CashBalance, LedgerEvent
from poolfolio.admin import ReadOnlyAdminMixin


@admin.register(LedgerEvent)
class LedgerEventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("timestamp", "event_type", "member", "fund", "cash_amount", "created_by")
    list_filter = ("event_type", "currency")
    search_fields = ("member__name", "fund__name", "notes", "external_reference")
    date_hierarchy = "timestamp"


@admin.register(CashBalance)
class CashBalanceAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("member", "amount", "currency")
