from django.urls import path

from apps.reports import views

app_name = "reports"

urlpatterns = [
    path("", views.report_index, name="index"),
    path("current-ownership/", views.current_ownership, name="current_ownership"),
    path("member-statement/", views.member_statement, name="member_statement"),
    path("fund-ownership/", views.fund_ownership, name="fund_ownership"),
    path("contributions/", views.contribution_report, name="contributions"),
    path("ledger/", views.transaction_ledger, name="ledger"),
    path("import/", views.transaction_import, name="transaction_import"),
    path("export/members.csv", views.members_csv, name="members_csv"),
    path("export/transactions.csv", views.transactions_csv, name="transactions_csv"),
    path("export/fund-ownership.csv", views.fund_ownership_csv, name="fund_ownership_csv"),
    path("export/current-portfolio.csv", views.current_portfolio_csv, name="current_portfolio_csv"),
    path("export/price-history.csv", views.price_history_csv, name="price_history_csv"),
]
