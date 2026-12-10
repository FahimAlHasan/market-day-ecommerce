from django.contrib import admin, messages
from django.db import transaction

from .models import Payment
from .services import mark_cod_payment_collected


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "order_number",
        "customer_email",
        "method",
        "amount_display",
        "status",
        "created_at",
    )
    list_filter = ("method", "status", "created_at")
    search_fields = ("order__order_number", "order__user__email")
    list_select_related = ("order", "order__user")
    readonly_fields = (
        "order",
        "method",
        "amount",
        "currency",
        "status",
        "created_at",
        "updated_at",
    )
    actions = ("mark_selected_as_collected",)

    @admin.display(description="Order", ordering="order__order_number")
    def order_number(self, payment):
        return payment.order.order_number

    @admin.display(description="Customer", ordering="order__user__email")
    def customer_email(self, payment):
        return payment.order.user.email

    @admin.display(description="Amount", ordering="amount")
    def amount_display(self, payment):
        return f"{payment.currency} {payment.amount:.2f}"

    @admin.action(description="Mark selected pending COD payments as collected")
    def mark_selected_as_collected(self, request, queryset):
        payment_ids = list(
            queryset.filter(
                method=Payment.Method.CASH_ON_DELIVERY,
                status=Payment.Status.PENDING,
            )
            .order_by("order_id")
            .values_list("pk", flat=True)
        )
        with transaction.atomic():
            for payment_id in payment_ids:
                mark_cod_payment_collected(payment_id)
        self.message_user(
            request,
            f"Marked {len(payment_ids)} COD payment(s) as collected.",
            messages.SUCCESS,
        )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
