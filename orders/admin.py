from django import forms
from django.contrib import admin, messages

from .models import Order, OrderItem
from .notifications import queue_order_status_update
from .services import cancel_order


class OrderAdminForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "status" in self.fields:
            self.fields["status"].choices = [
                choice
                for choice in Order.Status.choices
                if choice[0] != Order.Status.CANCELLED
            ]


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = ("product", "product_name", "sku", "unit_price", "quantity")
    readonly_fields = fields


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm
    list_display = (
        "order_number",
        "user",
        "status",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("order_number", "user__email", "recipient_name")
    list_select_related = ("user",)
    readonly_fields = (
        "order_number",
        "checkout_token",
        "user",
        "shipping_address",
        "recipient_name",
        "phone_number",
        "address_line_1",
        "address_line_2",
        "city",
        "region",
        "postal_code",
        "country",
        "created_at",
        "updated_at",
    )
    inlines = (OrderItemInline,)

    @admin.action(description="Cancel selected pending orders and restore stock")
    def cancel_pending_orders(self, request, queryset):
        cancelled_count = 0
        for order in queryset.filter(status=Order.Status.PENDING):
            cancel_order(order.pk, order.user)
            cancelled_count += 1
        self.message_user(
            request,
            f"Cancelled {cancelled_count} pending order(s).",
            messages.SUCCESS,
        )

    actions = (cancel_pending_orders,)

    def save_model(self, request, obj, form, change):
        previous_status = None
        if change:
            previous_status = Order.objects.only("status").get(pk=obj.pk).status

        super().save_model(request, obj, form, change)

        if change:
            queue_order_status_update(obj.pk, previous_status, obj.status)

    def has_add_permission(self, request):
        return False

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = super().get_readonly_fields(request, obj)
        if obj and obj.status == Order.Status.CANCELLED:
            return (*readonly_fields, "status")
        return readonly_fields
