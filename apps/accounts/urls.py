from django.urls import path

from apps.accounts import views

app_name = "accounts"

urlpatterns = [
    path("", views.user_list, name="user_list"),
    path(
        "password/change/",
        views.RequiredPasswordChangeView.as_view(),
        name="password_change",
    ),
    path("new/", views.user_create, name="user_create"),
    path("<int:user_id>/edit/", views.user_update, name="user_update"),
]
