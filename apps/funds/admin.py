from django.contrib import admin

from apps.funds.models import Fund, FundCashBalance, FundPosition, FundUnitHolding
from poolfolio.admin import ReadOnlyAdminMixin


@admin.register(Fund)
class FundAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("name", "security", "series_number", "status", "inception_date")
    list_filter = ("status", "base_currency")
    search_fields = ("name", "security__ticker")


@admin.register(FundCashBalance)
class FundCashBalanceAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("fund", "amount", "currency")


@admin.register(FundPosition)
class FundPositionAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("fund", "security", "quantity")


@admin.register(FundUnitHolding)
class FundUnitHoldingAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("member", "fund", "units")
    search_fields = ("member__name", "fund__name")
