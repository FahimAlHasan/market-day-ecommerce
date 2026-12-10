from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("staff/dashboard/", views.staff_dashboard, name="staff_dashboard"),
]
