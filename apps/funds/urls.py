from django.urls import path

from apps.funds import views

app_name = "funds"

urlpatterns = [
    path("", views.fund_list, name="list"),
    path("<int:fund_id>/", views.fund_detail, name="detail"),
    path("<int:fund_id>/close/", views.fund_close, name="close"),
]
