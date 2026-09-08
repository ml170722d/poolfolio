from django.urls import path

from apps.portfolio import views

app_name = "portfolio"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("reconciliation/", views.reconciliation_list, name="reconciliation_list"),
    path("reconciliation/new/", views.reconciliation_create, name="reconciliation_create"),
    path(
        "reconciliation/<int:reconciliation_id>/",
        views.reconciliation_detail,
        name="reconciliation_detail",
    ),
]
