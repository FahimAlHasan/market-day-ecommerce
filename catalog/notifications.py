import logging
from functools import partial

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mass_mail
from django.db import transaction
from django.template.loader import render_to_string

from .models import Product

LOW_STOCK_THRESHOLD = 5

logger = logging.getLogger(__name__)


def queue_low_stock_alert(product_id, previous_stock, new_stock):
    if previous_stock <= LOW_STOCK_THRESHOLD or new_stock > LOW_STOCK_THRESHOLD:
        return

    transaction.on_commit(
        partial(send_low_stock_alert, product_id),
        robust=True,
    )


def send_low_stock_alert(product_id):
    product = Product.objects.select_related("category").get(pk=product_id)
    if (
        not product.is_active
        or not product.category.is_active
        or product.stock > LOW_STOCK_THRESHOLD
    ):
        return

    staff_emails = list(
        get_user_model()
        .objects.filter(is_active=True, is_staff=True)
        .exclude(email="")
        .values_list("email", flat=True)
        .distinct()
    )
    if not staff_emails:
        logger.warning(
            "Low-stock alert for product %s was not sent: no active staff recipients.",
            product.sku,
        )
        return

    message = render_to_string(
        "catalog/emails/low_stock_alert.txt",
        {"product": product, "threshold": LOW_STOCK_THRESHOLD},
    )
    subject = f"Low stock alert: {product.sku}"
    send_mass_mail(
        [
            (subject, message, settings.DEFAULT_FROM_EMAIL, [staff_email])
            for staff_email in staff_emails
        ],
        fail_silently=False,
    )
