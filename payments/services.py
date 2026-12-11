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
    initiate_refund,
    query_refund,
    query_transaction,
    validate_configuration,
    validate_public_site_url,
    validate_transaction,
)
from .models import Payment, PaymentAttempt, PaymentRefund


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
    bank_transaction_id = validation.get("bank_tran_id") or ""
    if not isinstance(bank_transaction_id, str) or len(bank_transaction_id) > 50:
        raise SSLCommerzResponseError(
            "The payment provider returned an invalid bank transaction ID."
        )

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
            attempt.bank_transaction_id = bank_transaction_id
            attempt.save(
                update_fields=(
                    "status",
                    "validation_id",
                    "bank_transaction_id",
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
        attempt.bank_transaction_id = bank_transaction_id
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
                    "bank_transaction_id",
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
                    "bank_transaction_id",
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


def _refund_error_reason(result, fallback):
    reason = result.get("errorReason", "")
    return reason[:255] if isinstance(reason, str) and reason else fallback


def initiate_full_sslcommerz_refund(payment_id, initiated_by, remarks):
    validate_configuration()
    if not isinstance(remarks, str) or not remarks.strip() or len(remarks) > 255:
        raise ValidationError("Enter a refund reason of 1 to 255 characters.")

    order_id = Payment.objects.values_list("order_id", flat=True).get(pk=payment_id)
    with transaction.atomic():
        Order.objects.select_for_update().get(pk=order_id)
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        if (
            payment.method != Payment.Method.SSLCOMMERZ
            or payment.status != Payment.Status.PAID
        ):
            raise ValidationError(
                "Only paid SSLCommerz payments can be refunded through this workflow."
            )

        payment_attempt = (
            PaymentAttempt.objects.select_for_update()
            .filter(
                payment=payment,
                status=PaymentAttempt.Status.PAID,
            )
            .order_by("-updated_at", "-pk")
            .first()
        )
        if payment_attempt is None or not payment_attempt.bank_transaction_id:
            raise ValidationError(
                "A verified SSLCommerz bank transaction ID is required for refund."
            )

        refund = (
            PaymentRefund.objects.select_for_update().filter(payment=payment).first()
        )
        if refund:
            if refund.status in (
                PaymentRefund.Status.PROCESSING,
                PaymentRefund.Status.REFUNDED,
            ) or (
                refund.status == PaymentRefund.Status.REVIEW
                and refund.refund_reference_id
            ):
                raise ValidationError(
                    "This refund is already in progress or needs a status check."
                )
            refund.payment_attempt = payment_attempt
            refund.amount = payment.amount
            refund.remarks = remarks.strip()
            refund.status = PaymentRefund.Status.INITIATING
            refund.initiated_by = initiated_by
            refund.error_reason = ""
            refund.save(
                update_fields=(
                    "payment_attempt",
                    "amount",
                    "remarks",
                    "status",
                    "initiated_by",
                    "error_reason",
                    "updated_at",
                )
            )
        else:
            refund = PaymentRefund.objects.create(
                payment=payment,
                payment_attempt=payment_attempt,
                refund_transaction_id=uuid4().hex[:30].upper(),
                amount=payment.amount,
                remarks=remarks.strip(),
                initiated_by=initiated_by,
            )

        bank_transaction_id = payment_attempt.bank_transaction_id

    try:
        result = initiate_refund(
            bank_transaction_id,
            refund.refund_transaction_id,
            f"{refund.amount:.2f}",
            refund.remarks,
        )
    except SSLCommerzError as error:
        PaymentRefund.objects.filter(pk=refund.pk).update(
            status=PaymentRefund.Status.REVIEW,
            error_reason=str(error)[:255],
            updated_at=timezone.now(),
        )
        raise

    provider_status = str(result.get("status", "")).lower()
    returned_reference_id = result.get("refund_ref_id", "")
    returned_bank_transaction_id = result.get("bank_tran_id", "")
    returned_refund_transaction_id = result.get("refund_trans_id", "")
    valid_reference_id = (
        isinstance(returned_reference_id, str)
        and bool(returned_reference_id)
        and len(returned_reference_id) <= 50
    )
    identifiers_match = returned_bank_transaction_id == bank_transaction_id and (
        not returned_refund_transaction_id
        or returned_refund_transaction_id == refund.refund_transaction_id
    )

    if provider_status == "failed":
        status = PaymentRefund.Status.FAILED
        error_reason = _refund_error_reason(result, "SSLCommerz declined the refund.")
    elif (
        provider_status in {"success", "processing"}
        and identifiers_match
        and valid_reference_id
    ):
        status = PaymentRefund.Status.PROCESSING
        error_reason = ""
    else:
        status = PaymentRefund.Status.REVIEW
        error_reason = "SSLCommerz returned an unverified refund response."

    with transaction.atomic():
        refund = PaymentRefund.objects.select_for_update().get(pk=refund.pk)
        refund.status = status
        refund.refund_reference_id = (
            returned_reference_id
            if status in (PaymentRefund.Status.PROCESSING, PaymentRefund.Status.REVIEW)
            and valid_reference_id
            else ""
        )
        refund.error_reason = error_reason
        refund.save(
            update_fields=(
                "status",
                "refund_reference_id",
                "error_reason",
                "updated_at",
            )
        )
    return refund


def refresh_sslcommerz_refund(refund_id):
    refund_snapshot = PaymentRefund.objects.select_related(
        "payment",
        "payment_attempt",
    ).get(pk=refund_id)
    if refund_snapshot.status == PaymentRefund.Status.REFUNDED:
        return refund_snapshot
    if (
        refund_snapshot.status
        not in (PaymentRefund.Status.PROCESSING, PaymentRefund.Status.REVIEW)
        or not refund_snapshot.refund_reference_id
    ):
        raise ValidationError(
            "Only refunds with an SSLCommerz reference can be checked."
        )

    result = query_refund(refund_snapshot.refund_reference_id)
    returned_reference_id = result.get("refund_ref_id", "")
    returned_bank_transaction_id = result.get("bank_tran_id", "")
    returned_transaction_id = result.get("tran_id", "")
    identifiers_match = (
        returned_reference_id == refund_snapshot.refund_reference_id
        and returned_bank_transaction_id
        == refund_snapshot.payment_attempt.bank_transaction_id
        and (
            not returned_transaction_id
            or returned_transaction_id == refund_snapshot.payment_attempt.transaction_id
        )
    )
    provider_status = str(result.get("status", "")).lower()

    if not identifiers_match:
        status = PaymentRefund.Status.REVIEW
        error_reason = "SSLCommerz returned mismatched refund details."
    elif provider_status == "refunded":
        status = PaymentRefund.Status.REFUNDED
        error_reason = ""
    elif provider_status == "processing":
        status = PaymentRefund.Status.PROCESSING
        error_reason = ""
    elif provider_status == "failed":
        status = PaymentRefund.Status.FAILED
        error_reason = _refund_error_reason(
            result, "SSLCommerz did not complete the refund."
        )
    else:
        status = PaymentRefund.Status.REVIEW
        error_reason = "SSLCommerz returned an unknown refund status."

    order_id = Payment.objects.values_list(
        "order_id",
        flat=True,
    ).get(pk=refund_snapshot.payment_id)
    with transaction.atomic():
        Order.objects.select_for_update().get(pk=order_id)
        payment = Payment.objects.select_for_update().get(
            pk=refund_snapshot.payment_id,
        )
        refund = PaymentRefund.objects.select_for_update().get(pk=refund_id)
        if refund.status == PaymentRefund.Status.REFUNDED:
            return refund
        if status == PaymentRefund.Status.REFUNDED:
            if payment.status not in (Payment.Status.PAID, Payment.Status.REFUNDED):
                refund.status = PaymentRefund.Status.REVIEW
                refund.error_reason = (
                    "The local payment status changed before refund confirmation."
                )
            else:
                payment.status = Payment.Status.REFUNDED
                payment.save(update_fields=("status", "updated_at"))
                refund.status = PaymentRefund.Status.REFUNDED
                refund.completed_at = timezone.now()
                refund.error_reason = ""
        else:
            refund.status = status
            refund.error_reason = error_reason
        refund.save(
            update_fields=(
                "status",
                "completed_at",
                "error_reason",
                "updated_at",
            )
        )
        return refund
