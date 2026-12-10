from django.core.exceptions import ValidationError
from django.db import transaction

from orders.models import Order
from orders.notifications import queue_order_status_update

from .models import Payment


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
