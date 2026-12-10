from django.contrib import admin

from .models import Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "user",
        "rating",
        "is_approved",
        "created_at",
    )
    list_filter = ("is_approved", "rating", "created_at")
    list_select_related = ("product", "user")
    search_fields = ("product__name", "user__email", "title", "body")
    list_editable = ("is_approved",)
    readonly_fields = (
        "user",
        "product",
        "rating",
        "title",
        "body",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
