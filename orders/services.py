from decimal import Decimal
from functools import partial

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F

from accounts.models import Address
from catalog.models import Product
from catalog.notifications import queue_low_stock_alert
from payments.constants import (
    SSLCOMMERZ_MAX_AMOUNT,
    SSLCOMMERZ_MIN_AMOUNT,
)
from payments.models import Payment, PaymentAttempt

from .models import Order, OrderItem
from .notifications import queue_order_status_update, send_order_confirmation


def _create_order(user, address_id, cart_items, checkout_token, payment_method):
    with transaction.atomic():
        existing_order = Order.objects.filter(
            user=user,
            checkout_token=checkout_token,
        ).first()
        if existing_order:
            return existing_order

        address = Address.objects.select_for_update().get(
            pk=address_id,
            user=user,
        )
        quantities = {}
        for item in cart_items:
            product_id = item["product"].pk
            quantity = item["quantity"]
            if not isinstance(quantity, int) or quantity < 1:
                raise ValidationError("Cart contains an invalid quantity.")
            quantities[product_id] = quantities.get(product_id, 0) + quantity

        products = list(
            Product.objects.select_for_update()
            .filter(
                pk__in=quantities,
                is_active=True,
                category__is_active=True,
            )
            .select_related("category")
            .order_by("pk")
        )
        if len(products) != len(quantities):
            raise ValidationError(
                "A product in your cart is no longer available. Review your cart."
            )

        for product in products:
            quantity = quantities[product.pk]
            if product.stock < quantity:
                raise ValidationError(
                    f"Only {product.stock} unit(s) of {product.name} are in stock."
                )

        if payment_method not in Payment.Method.values:
            raise ValidationError("Select a supported payment method.")
        order_total = sum(
            (product.price * quantities[product.pk] for product in products),
            Decimal("0.00"),
        )
        if payment_method == Payment.Method.SSLCOMMERZ and not (
            SSLCOMMERZ_MIN_AMOUNT <= order_total <= SSLCOMMERZ_MAX_AMOUNT
        ):
            raise ValidationError(
                "SSLCommerz payments must be between BDT 10.00 and BDT 500,000.00."
            )

        order = Order.objects.create(
            checkout_token=checkout_token,
            user=user,
            shipping_address=address,
            recipient_name=address.recipient_name,
            phone_number=address.phone_number,
            address_line_1=address.address_line_1,
            address_line_2=address.address_line_2,
            city=address.city,
            region=address.region,
            postal_code=address.postal_code,
            country=address.country,
        )
        OrderItem.objects.bulk_create(
            [
                OrderItem(
                    order=order,
                    product=product,
                    product_name=product.name,
                    sku=product.sku,
                    unit_price=product.price,
                    quantity=quantities[product.pk],
                )
                for product in products
            ]
        )
        Payment.objects.create(
            order=order,
            method=payment_method,
            amount=order_total,
        )
        for product in products:
            previous_stock = product.stock
            product.stock -= quantities[product.pk]
            product.save(update_fields=("stock", "updated_at"))
            queue_low_stock_alert(product.pk, previous_stock, product.stock)
        transaction.on_commit(
            partial(send_order_confirmation, order.pk),
            robust=True,
        )
        return order


def place_order(
    user,
    address_id,
    cart_items,
    checkout_token,
    payment_method=Payment.Method.CASH_ON_DELIVERY,
):
    try:
        return _create_order(
            user,
            address_id,
            cart_items,
            checkout_token,
            payment_method,
        )
    except Address.DoesNotExist as error:
        raise ValidationError(
            "The selected shipping address is no longer available."
        ) from error
    except (IntegrityError, ValidationError):
        existing_order = Order.objects.filter(
            user=user,
            checkout_token=checkout_token,
        ).first()
        if existing_order:
            return existing_order
        raise


def cancel_order(order_id, user):
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id, user=user).first()
        if order is None:
            raise Order.DoesNotExist
        if order.status != Order.Status.PENDING:
            raise ValidationError("Only pending orders can be cancelled.")

        payment = Payment.objects.select_for_update().filter(order=order).first()
        if payment and payment.status in {
            Payment.Status.PAID,
            Payment.Status.REVIEW,
            Payment.Status.REFUNDED,
        }:
            raise ValidationError("Paid or reviewed payments cannot be cancelled.")
        if (
            payment
            and payment.method == Payment.Method.SSLCOMMERZ
            and payment.attempts.filter(
                status__in=(
                    PaymentAttempt.Status.INITIATING,
                    PaymentAttempt.Status.PENDING,
                    PaymentAttempt.Status.REVIEW,
                )
            ).exists()
        ):
            raise ValidationError(
                "An online payment is still in progress or under review."
            )

        items = list(order.items.select_related("product").order_by("product_id"))
        products = list(
            Product.objects.select_for_update()
            .filter(pk__in=[item.product_id for item in items])
            .order_by("pk")
        )
        products_by_id = {product.pk: product for product in products}
        for item in items:
            product = products_by_id.get(item.product_id)
            if product is None:
                raise ValidationError(
                    "An ordered product is missing; contact support to cancel."
                )
            Product.objects.filter(pk=product.pk).update(
                stock=F("stock") + item.quantity
            )

        previous_status = order.status
        order.status = Order.Status.CANCELLED
        order.save(update_fields=("status", "updated_at"))
        if payment and payment.status == Payment.Status.PENDING:
            payment.status = Payment.Status.CANCELLED
            payment.save(update_fields=("status", "updated_at"))
        queue_order_status_update(order.pk, previous_status, order.status)
        return order
