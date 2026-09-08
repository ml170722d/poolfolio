from django.urls import path

from apps.securities import views

app_name = "securities"

urlpatterns = [
    path("", views.security_list, name="list"),
    path("new/", views.security_create, name="create"),
    path("<int:security_id>/edit/", views.security_update, name="update"),
    path("<int:security_id>/refresh-price/", views.price_refresh, name="price_refresh"),
    path("prices/", views.price_list, name="prices"),
    path("prices/refresh/", views.price_refresh_all, name="price_refresh_all"),
    path("prices/new/", views.price_create, name="price_create"),
]
