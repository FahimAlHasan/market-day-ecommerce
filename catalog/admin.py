from django.contrib import admin

from .models import Category, Product
from .notifications import queue_low_stock_alert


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

    def save_model(self, request, obj, form, change):
        previous_stock = None
        if change:
            previous_stock = Product.objects.values_list("stock", flat=True).get(
                pk=obj.pk
            )

        super().save_model(request, obj, form, change)

        if change:
            queue_low_stock_alert(obj.pk, previous_stock, obj.stock)
