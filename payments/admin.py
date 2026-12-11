from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.core.exceptions import ValidationError
from django.db import transaction
from django.template.response import TemplateResponse

from orders.models import Order

from .gateway import SSLCommerzError
from .models import Payment, PaymentAttempt, PaymentRefund
from .services import (
    approve_reviewed_payment,
    initiate_full_sslcommerz_refund,
    mark_cod_payment_collected,
    refresh_sslcommerz_refund,
)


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


class PaymentRefundInline(admin.StackedInline):
    model = PaymentRefund
    extra = 0
    can_delete = False
    fields = (
        "payment_attempt",
        "refund_transaction_id",
        "refund_reference_id",
        "amount",
        "remarks",
        "status",
        "error_reason",
        "initiated_by",
        "completed_at",
        "created_at",
        "updated_at",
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
        "refund_status",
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
    inlines = (PaymentAttemptInline, PaymentRefundInline)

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

    @admin.display(description="Refund status")
    def refund_status(self, payment):
        try:
            refund = payment.refund
        except PaymentRefund.DoesNotExist:
            return "None"
        return refund.get_status_display()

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

    @admin.action(
        description="Initiate a full SSLCommerz refund (confirmation required)"
    )
    def initiate_selected_full_refund(self, request, queryset):
        payment_ids = list(queryset.order_by("order_id").values_list("pk", flat=True))
        if len(payment_ids) != 1:
            self.message_user(
                request,
                "Select exactly one payment for a full refund.",
                messages.ERROR,
            )
            return None

        payment = Payment.objects.select_related("order").get(pk=payment_ids[0])
        if (
            payment.method != Payment.Method.SSLCOMMERZ
            or payment.status != Payment.Status.PAID
        ):
            self.message_user(
                request,
                "Only paid SSLCommerz payments can be refunded.",
                messages.ERROR,
            )
            return None

        if request.POST.get("confirm_refund") == "yes":
            try:
                refund = initiate_full_sslcommerz_refund(
                    payment.pk,
                    request.user,
                    request.POST.get("refund_remarks", ""),
                )
            except (SSLCommerzError, ValidationError) as error:
                message = (
                    error.messages[0]
                    if isinstance(error, ValidationError)
                    else str(error)
                )
                self.message_user(request, message, messages.ERROR)
            else:
                if refund.status == PaymentRefund.Status.PROCESSING:
                    self.message_user(
                        request,
                        "Refund request submitted. Refresh its status before confirming completion.",
                        messages.SUCCESS,
                    )
                elif refund.status == PaymentRefund.Status.FAILED:
                    self.message_user(
                        request,
                        refund.error_reason or "SSLCommerz rejected the refund.",
                        messages.ERROR,
                    )
                else:
                    self.message_user(
                        request,
                        refund.error_reason
                        or "Refund status needs staff review before retrying.",
                        messages.WARNING,
                    )
            return None

        context = {
            **self.admin_site.each_context(request),
            "title": "Confirm full refund",
            "payment": payment,
            "action_name": "initiate_selected_full_refund",
            "action_checkbox_name": ACTION_CHECKBOX_NAME,
            "index": request.POST.get("index", ""),
        }
        return TemplateResponse(
            request,
            "admin/payments/payment/refund_confirmation.html",
            context,
        )

    actions = (
        "mark_selected_as_collected",
        "approve_selected_reviewed_payments",
        "initiate_selected_full_refund",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("attempts", "refund")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentRefund)
class PaymentRefundAdmin(admin.ModelAdmin):
    list_display = (
        "refund_transaction_id",
        "payment",
        "amount",
        "status",
        "refund_reference_id",
        "initiated_by",
        "created_at",
        "completed_at",
    )
    list_filter = ("status", "created_at")
    search_fields = (
        "refund_transaction_id",
        "refund_reference_id",
        "payment__order__order_number",
    )
    list_select_related = ("payment", "payment__order", "initiated_by")
    readonly_fields = (
        "payment",
        "payment_attempt",
        "refund_transaction_id",
        "refund_reference_id",
        "amount",
        "remarks",
        "error_reason",
        "status",
        "initiated_by",
        "completed_at",
        "created_at",
        "updated_at",
    )
    actions = ("refresh_selected_refunds",)

    @admin.action(description="Refresh selected SSLCommerz refund statuses")
    def refresh_selected_refunds(self, request, queryset):
        refunds = queryset.filter(
            status__in=(PaymentRefund.Status.PROCESSING, PaymentRefund.Status.REVIEW),
        )
        refreshed = 0
        errors = []
        for refund_id in refunds.values_list("pk", flat=True):
            try:
                refresh_sslcommerz_refund(refund_id)
            except (SSLCommerzError, ValidationError) as error:
                message = (
                    error.messages[0]
                    if isinstance(error, ValidationError)
                    else str(error)
                )
                errors.append(message)
            else:
                refreshed += 1

        if refreshed:
            self.message_user(
                request,
                f"Refreshed {refreshed} refund status(es).",
                messages.SUCCESS,
            )
        if errors:
            self.message_user(
                request,
                "; ".join(errors),
                messages.WARNING,
            )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
