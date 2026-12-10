from functools import partial

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string

from .models import Order


def queue_order_status_update(order_id, previous_status, new_status):
    if previous_status == new_status:
        return

    transaction.on_commit(
        partial(
            send_order_status_update,
            order_id,
            previous_status,
            new_status,
        ),
        robust=True,
    )


def send_order_confirmation(order_id):
    order = (
        Order.objects.select_related("user").prefetch_related("items").get(pk=order_id)
    )
    message = render_to_string(
        "orders/emails/order_confirmation.txt",
        {"order": order, "items": order.items.all()},
    )
    send_mail(
        subject=f"Your Market Day order confirmation: {order.order_number}",
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[order.user.email],
        fail_silently=False,
    )


def send_order_status_update(order_id, previous_status, new_status):
    order = Order.objects.select_related("user").get(pk=order_id)
    status_labels = dict(Order.Status.choices)
    message = render_to_string(
        "orders/emails/order_status_update.txt",
        {
            "order": order,
            "previous_status": status_labels[previous_status],
            "new_status": status_labels[new_status],
        },
    )
    send_mail(
        subject=f"Order update: {order.order_number} is now {status_labels[new_status]}",
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[order.user.email],
        fail_silently=False,
    )
