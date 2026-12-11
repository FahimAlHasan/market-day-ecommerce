from django.urls import path

from .api import CategoryListAPIView, ProductListAPIView

app_name = "catalog_api"

urlpatterns = [
    path("products/", ProductListAPIView.as_view(), name="products"),
    path("categories/", CategoryListAPIView.as_view(), name="categories"),
]
