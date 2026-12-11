from django.contrib import admin, messages
from django.db import transaction

from orders.models import Order

from .models import Payment, PaymentAttempt



class PaymentAttemptInline(admin.TabularInline):
    model = PaymentAttempt
    extra = 0
    can_delete = False
    fields = (
        "transaction_id",
        "bank_transaction_id",
        "status",
        "validation_id",
        "reviewed_by",
        "reviewed_at",
        "created_at",
    )
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "order_number",
        "customer_email",
        "method",
        "amount_display",
        "status",
        "latest_attempt_status",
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
    inlines = (PaymentAttemptInline,)

    @admin.display(description="Order", ordering="order__order_number")
    def order_number(self, payment):
        return payment.order.order_number

    @admin.display(description="Customer", ordering="order__user__email")
    def customer_email(self, payment):
        return payment.order.user.email

    @admin.display(description="Amount", ordering="amount")
    def amount_display(self, payment):
        return f"{payment.currency} {payment.amount:.2f}"

    @admin.display(description="Latest gateway attempt")
    def latest_attempt_status(self, payment):
        attempt = next(iter(payment.attempts.all()), None)
        return attempt.get_status_display() if attempt else "None"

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

    @admin.action(description="Approve selected reviewed SSLCommerz payments")
    def approve_selected_reviewed_payments(self, request, queryset):
        payment_ids = list(
            queryset.filter(
                method=Payment.Method.SSLCOMMERZ,
                status=Payment.Status.REVIEW,
            )
            .exclude(order__status=Order.Status.CANCELLED)
            .order_by("order_id")
            .values_list("pk", flat=True)
        )
        with transaction.atomic():
            for payment_id in payment_ids:
                attempt = PaymentAttempt.objects.get(
                    payment_id=payment_id,
                    status=PaymentAttempt.Status.REVIEW,
                )
                approve_reviewed_payment(attempt.pk, request.user)
        self.message_user(
            request,
            f"Approved {len(payment_ids)} reviewed online payment(s).",
            messages.SUCCESS,
        )

    actions = (
        "mark_selected_as_collected",
        "approve_selected_reviewed_payments",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("attempts")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
