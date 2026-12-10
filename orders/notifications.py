from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string

from .models import Order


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
