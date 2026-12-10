from django.contrib import admin

from .models import Category, Product


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "sku",
        "category",
        "price",
        "stock",
        "is_active",
        "updated_at",
    )
    list_filter = ("category", "is_active")
    search_fields = ("name", "sku", "description")
    list_select_related = ("category",)
    readonly_fields = ("created_at", "updated_at")
