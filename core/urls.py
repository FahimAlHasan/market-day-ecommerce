from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("healthz/", views.health, name="health"),
    path("contact/", views.contact, name="contact"),
    path("staff/dashboard/", views.staff_dashboard, name="staff_dashboard"),
]
