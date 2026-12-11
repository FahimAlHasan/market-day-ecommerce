from django.conf import settings
from django.db import models
from django.db.models import Q


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH_ON_DELIVERY = "cod", "Cash on Delivery"
        SSLCOMMERZ = "sslcommerz", "Online payment (SSLCommerz)"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"
        REVIEW = "review", "Under review"

    order = models.OneToOneField(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="payment",
    )
    method = models.CharField(max_length=20, choices=Method.choices)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="BDT", editable=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = (
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="payments_amount_positive",
            ),
        )

    def __str__(self):
        return f"{self.get_method_display()} payment for {self.order.order_number}"


class PaymentAttempt(models.Model):
    class Status(models.TextChoices):
        INITIATING = "initiating", "Initiating"
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        REVIEW = "review", "Under review"

    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="attempts",
    )
    transaction_id = models.CharField(max_length=30, unique=True)
    session_key = models.CharField(max_length=50, blank=True)
    checkout_url = models.URLField(max_length=512, blank=True)
    validation_id = models.CharField(max_length=50, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INITIATING,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_payment_attempts",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = (
            models.UniqueConstraint(
                fields=("payment",),
                condition=Q(status__in=("initiating", "pending", "review")),
                name="payments_one_active_attempt",
            ),
        )

    def __str__(self):
        return f"{self.transaction_id} ({self.get_status_display()})"
