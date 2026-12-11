from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    path("<str:order_number>/start/", views.start_payment, name="start"),
    path("sslcommerz/success/", views.gateway_return, name="success"),
    path("sslcommerz/failure/", views.gateway_return, name="failure"),
    path("sslcommerz/cancel/", views.gateway_return, name="cancel"),
    path("sslcommerz/ipn/", views.gateway_ipn, name="ipn"),
]
