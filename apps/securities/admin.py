from django.contrib import admin

from apps.securities.models import PriceSnapshot, Security
from poolfolio.admin import ReadOnlyAdminMixin


@admin.register(Security)
class SecurityAdmin(admin.ModelAdmin):
    list_display = ("ticker", "name", "security_type", "currency", "active")
    list_filter = ("security_type", "active")
    search_fields = ("ticker", "name", "isin")


@admin.register(PriceSnapshot)
class PriceSnapshotAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("security", "timestamp", "price", "currency", "source", "created_by")
    list_filter = ("source", "currency")
    search_fields = ("security__ticker", "security__name")
