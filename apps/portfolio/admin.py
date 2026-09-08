from django.contrib import admin

from apps.portfolio.models import Reconciliation, ReconciliationLine
from poolfolio.admin import ReadOnlyAdminMixin


class ReconciliationLineInline(admin.TabularInline):
    model = ReconciliationLine
    extra = 0
    can_delete = False
    readonly_fields = (
        "security",
        "broker_quantity",
        "app_quantity",
        "broker_price",
        "app_price",
        "broker_market_value",
        "app_market_value",
    )

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Reconciliation)
class ReconciliationAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "timestamp",
        "app_net_liquidation_value",
        "broker_net_liquidation_value",
        "difference",
        "is_match",
        "created_by",
    )
    inlines = (ReconciliationLineInline,)
