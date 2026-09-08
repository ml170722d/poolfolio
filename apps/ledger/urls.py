from django.urls import path

from apps.ledger import views

app_name = "ledger"

urlpatterns = [
    path("", views.transaction_list, name="list"),
    path("new/", views.transaction_menu, name="menu"),
    path("new/deposit/", views.deposit, name="deposit"),
    path("new/withdrawal/", views.withdrawal, name="withdrawal"),
    path("new/buy/", views.buy, name="buy"),
    path("new/sell/", views.sell, name="sell"),
    path("new/subscribe/", views.subscribe, name="subscribe"),
    path("new/redeem/", views.redeem, name="redeem"),
    path("new/dividend/", views.dividend, name="dividend"),
    path("new/fee/", views.fee, name="fee"),
    path("new/tax/", views.tax, name="tax"),
    path("new/stock-split/", views.stock_split, name="stock_split"),
    path("new/cash-transfer/", views.cash_transfer, name="cash_transfer"),
    path("new/switch/", views.switch, name="switch"),
    path("<uuid:event_id>/", views.transaction_detail, name="detail"),
    path("<uuid:event_id>/reverse/", views.reverse, name="reverse"),
]
