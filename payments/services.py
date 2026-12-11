from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from orders.models import Order
from orders.notifications import queue_order_status_update

from .constants import SSLCOMMERZ_MAX_AMOUNT, SSLCOMMERZ_MIN_AMOUNT
from .gateway import (
    SSLCommerzError,
    SSLCommerzResponseError,
    SSLCommerzSessionRejected,
    create_session,
    query_transaction,
    validate_configuration,
    validate_public_site_url,
    validate_transaction,
)
from .models import Payment, PaymentAttempt


@transaction.atomic
def mark_cod_payment_collected(payment_id):
    order_id = Payment.objects.values_list("order_id", flat=True).get(pk=payment_id)
    order = Order.objects.select_for_update().get(pk=order_id)
    payment = Payment.objects.select_for_update().get(
        pk=payment_id,
        order_id=order.pk,
    )

    if payment.method != Payment.Method.CASH_ON_DELIVERY:
        raise ValidationError("Only cash-on-delivery payments can be collected.")
    if payment.status == Payment.Status.PAID:
        return payment
    if payment.status != Payment.Status.PENDING:
        raise ValidationError("Only pending payments can be marked as collected.")
    if order.status == Order.Status.CANCELLED:
        raise ValidationError("A cancelled order cannot have payment collected.")

    payment.status = Payment.Status.PAID
    payment.save(update_fields=("status", "updated_at"))

    if order.status == Order.Status.PENDING:
        previous_status = order.status
        order.status = Order.Status.PAID
        order.save(update_fields=("status", "updated_at"))
        queue_order_status_update(order.pk, previous_status, order.status)

    return payment


def _callback_urls():
    site_url = validate_public_site_url()
    callbacks = {
        "success_url": reverse("payments:success"),
        "fail_url": reverse("payments:failure"),
        "cancel_url": reverse("payments:cancel"),
        "ipn_url": reverse("payments:ipn"),
    }
    urls = {name: f"{site_url}{path}" for name, path in callbacks.items()}
    if any(len(url) > 255 for url in urls.values()):
        raise SSLCommerzError("Payment callback URLs must be 255 characters or less.")
    return urls


def _transaction_parameters(attempt, payment, order, callback_urls):
    if len(order.user.email) > 50:
        raise SSLCommerzError(
            "This email address is too long for the payment provider."
        )
    postal_code = order.postal_code or "0000"
    address_line_2 = order.address_line_2[:50]
    return {
        **callback_urls,
        "total_amount": f"{payment.amount:.2f}",
        "currency": payment.currency,
        "tran_id": attempt.transaction_id,
        "cus_name": order.recipient_name[:50],
        "cus_email": order.user.email,
        "cus_add1": order.address_line_1[:50],
        "cus_add2": address_line_2,
        "cus_city": order.city[:50],
        "cus_state": order.region[:50],
        "cus_postcode": postal_code[:20],
        "cus_country": order.country[:50],
        "cus_phone": order.phone_number[:20],
        "ship_name": order.recipient_name[:50],
        "ship_add1": order.address_line_1[:50],
        "ship_add2": address_line_2,
        "ship_city": order.city[:50],
        "ship_state": order.region[:50],
        "ship_postcode": postal_code[:20],
        "ship_country": order.country[:50],
        "shipping_method": "YES",
        "product_name": "Market Day order",
        "product_category": "E-commerce",
        "product_profile": "physical-goods",
        "num_of_item": str(sum(order.items.values_list("quantity", flat=True))),
    }


def initiate_sslcommerz_payment(payment_id):
    validate_configuration()
    callback_urls = _callback_urls()
    order_id = Payment.objects.values_list("order_id", flat=True).get(pk=payment_id)

    try:
        with transaction.atomic():
            order = (
                Order.objects.select_for_update()
                .select_related("user")
                .get(pk=order_id)
            )
            payment = Payment.objects.select_for_update().get(pk=payment_id)
            if payment.method != Payment.Method.SSLCOMMERZ:
                raise ValidationError("This order does not use SSLCommerz.")
            if payment.status != Payment.Status.PENDING:
                raise ValidationError("This payment cannot be started.")
            if order.status == Order.Status.CANCELLED:
                raise ValidationError("A cancelled order cannot be paid.")
            if not SSLCOMMERZ_MIN_AMOUNT <= payment.amount <= SSLCOMMERZ_MAX_AMOUNT:
                raise ValidationError(
                    "SSLCommerz payments must be between BDT 10.00 and BDT 500,000.00."
                )

            active_attempt = (
                PaymentAttempt.objects.select_for_update()
                .filter(
                    payment=payment,
                    status__in=(
                        PaymentAttempt.Status.INITIATING,
                        PaymentAttempt.Status.PENDING,
                        PaymentAttempt.Status.REVIEW,
                    ),
                )
                .first()
            )
            if active_attempt:
                if (
                    active_attempt.status == PaymentAttempt.Status.PENDING
                    and active_attempt.checkout_url
                ):
                    return active_attempt
                raise ValidationError(
                    "A payment attempt is already in progress or under review."
                )

            attempt = PaymentAttempt.objects.create(
                payment=payment,
                transaction_id=uuid4().hex[:30].upper(),
            )
            parameters = _transaction_parameters(
                attempt,
                payment,
                order,
                callback_urls,
            )
    except IntegrityError as error:
        raise ValidationError("A payment attempt is already in progress.") from error

    try:
        result = create_session(parameters)
    except SSLCommerzSessionRejected:
        PaymentAttempt.objects.filter(
            pk=attempt.pk,
            status=PaymentAttempt.Status.INITIATING,
        ).update(
            status=PaymentAttempt.Status.FAILED,
            updated_at=timezone.now(),
        )
        raise

    checkout_url = result["GatewayPageURL"]
    session_key = result.get("sessionkey", "")
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        if (
            attempt.status == PaymentAttempt.Status.INITIATING
            and payment.status == Payment.Status.PENDING
            and order.status != Order.Status.CANCELLED
        ):
            attempt.status = PaymentAttempt.Status.PENDING
            attempt.session_key = session_key if isinstance(session_key, str) else ""
            attempt.checkout_url = checkout_url
            attempt.save(
                update_fields=(
                    "status",
                    "session_key",
                    "checkout_url",
                    "updated_at",
                )
            )
    return attempt


def _validated_provider_status(attempt, validation):
    if validation.get("tran_id") != attempt.transaction_id:
        raise SSLCommerzResponseError(
            "The payment provider returned a different transaction."
        )

    status = str(validation.get("status", "")).upper()
    if status in {"VALID", "VALIDATED"}:
        try:
            amount = Decimal(str(validation["amount"]))
        except (KeyError, InvalidOperation, TypeError, ValueError) as error:
            raise SSLCommerzResponseError(
                "The payment provider returned an invalid amount."
            ) from error
        currency = validation.get("currency") or validation.get("currency_type")
        if (
            not amount.is_finite()
            or amount != attempt.payment.amount
            or currency != attempt.payment.currency
        ):
            raise SSLCommerzResponseError(
                "The verified payment amount or currency does not match the order."
            )
    elif status not in {
        "PENDING",
        "FAILED",
        "CANCELLED",
        "EXPIRED",
        "UNATTEMPTED",
    }:
        raise SSLCommerzResponseError(
            "The payment provider returned an unknown transaction status."
        )
    return status


def _cancel_other_active_attempts(payment, attempt):
    PaymentAttempt.objects.filter(
        payment=payment,
        status__in=(
            PaymentAttempt.Status.INITIATING,
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.REVIEW,
        ),
    ).exclude(pk=attempt.pk).update(
        status=PaymentAttempt.Status.CANCELLED,
        updated_at=timezone.now(),
    )


def process_sslcommerz_notification(transaction_id, validation_id=""):
    if (
        not isinstance(transaction_id, str)
        or not transaction_id
        or len(transaction_id) > 30
        or not isinstance(validation_id, str)
        or len(validation_id) > 50
    ):
        raise ValidationError("The payment notification is invalid.")

    attempt = (
        PaymentAttempt.objects.select_related("payment", "payment__order")
        .filter(transaction_id=transaction_id)
        .first()
    )
    if attempt is None:
        raise ValidationError("The payment transaction was not found.")
    if attempt.status == PaymentAttempt.Status.PAID:
        return attempt

    validation = (
        validate_transaction(validation_id)
        if validation_id
        else query_transaction(transaction_id)
    )
    provider_status = _validated_provider_status(attempt, validation)
    returned_validation_id = validation.get("val_id") or validation_id
    risk_level = str(validation.get("risk_level", ""))

    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=attempt.payment.order_id)
        payment = Payment.objects.select_for_update().get(pk=attempt.payment_id)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)

        if attempt.status == PaymentAttempt.Status.PAID:
            return attempt
        if provider_status in {"FAILED", "CANCELLED", "EXPIRED", "UNATTEMPTED"}:
            attempt.status = (
                PaymentAttempt.Status.CANCELLED
                if provider_status in {"CANCELLED", "EXPIRED", "UNATTEMPTED"}
                else PaymentAttempt.Status.FAILED
            )
            attempt.validation_id = returned_validation_id or ""
            attempt.save(
                update_fields=(
                    "status",
                    "validation_id",
                    "updated_at",
                )
            )
            if (
                payment.status == Payment.Status.REVIEW
                and order.status != Order.Status.CANCELLED
            ):
                payment.status = Payment.Status.PENDING
                payment.save(update_fields=("status", "updated_at"))
            return attempt
        if provider_status == "PENDING":
            return attempt

        attempt.validation_id = returned_validation_id or ""
        if risk_level != "0":
            _cancel_other_active_attempts(payment, attempt)
            attempt.status = PaymentAttempt.Status.REVIEW
            if payment.status != Payment.Status.PAID:
                payment.status = Payment.Status.REVIEW
                payment.save(update_fields=("status", "updated_at"))
            attempt.save(
                update_fields=(
                    "status",
                    "validation_id",
                    "updated_at",
                )
            )
            return attempt

        if (
            payment.status == Payment.Status.PAID
            or order.status == Order.Status.CANCELLED
            or payment.status == Payment.Status.CANCELLED
        ):
            _cancel_other_active_attempts(payment, attempt)
            attempt.status = PaymentAttempt.Status.REVIEW
            if payment.status != Payment.Status.PAID:
                payment.status = Payment.Status.REVIEW
                payment.save(update_fields=("status", "updated_at"))
            attempt.save(
                update_fields=(
                    "status",
                    "validation_id",
                    "updated_at",
                )
            )
            return attempt

        _cancel_other_active_attempts(payment, attempt)
        attempt.status = PaymentAttempt.Status.PAID
        payment.status = Payment.Status.PAID
        attempt.save(
            update_fields=(
                "status",
                "validation_id",
                "bank_transaction_id",
                "updated_at",
            )
        )
        payment.save(update_fields=("status", "updated_at"))
        if order.status == Order.Status.PENDING:
            previous_status = order.status
            order.status = Order.Status.PAID
            order.save(update_fields=("status", "updated_at"))
            queue_order_status_update(order.pk, previous_status, order.status)
        return attempt


@transaction.atomic
def approve_reviewed_payment(attempt_id, reviewer):
    order_id = PaymentAttempt.objects.values_list(
        "payment__order_id",
        flat=True,
    ).get(pk=attempt_id)
    order = Order.objects.select_for_update().get(pk=order_id)
    attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt_id)
    payment = Payment.objects.select_for_update().get(pk=attempt.payment_id)

    if (
        attempt.status != PaymentAttempt.Status.REVIEW
        or payment.status != Payment.Status.REVIEW
    ):
        raise ValidationError("Only reviewed SSLCommerz payments can be approved.")
    if order.status == Order.Status.CANCELLED:
        raise ValidationError("A cancelled order cannot be approved as paid.")

    previous_status = order.status
    attempt.status = PaymentAttempt.Status.PAID
    attempt.reviewed_by = reviewer
    attempt.reviewed_at = timezone.now()
    attempt.save(
        update_fields=(
            "status",
            "reviewed_by",
            "reviewed_at",
            "updated_at",
        )
    )
    payment.status = Payment.Status.PAID
    payment.save(update_fields=("status", "updated_at"))
    if order.status == Order.Status.PENDING:
        order.status = Order.Status.PAID
        order.save(update_fields=("status", "updated_at"))
        queue_order_status_update(order.pk, previous_status, order.status)
    return payment
