from uuid import UUID, uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Address
from cart.cart import (
    CHECKOUT_CART_SESSION_KEY,
    CHECKOUT_TOKEN_SESSION_KEY,
    Cart,
)
from payments.models import Payment, PaymentAttempt, PaymentRefund

from .forms import CheckoutForm
from .models import Order
from .services import cancel_order, place_order


def _snapshot_cart(items):
    return sorted(
        [
            [item["product"].pk, item["quantity"], str(item["unit_price"])]
            for item in items
        ]
    )


def _checkout_token(request, snapshot):
    token = request.session.get(CHECKOUT_TOKEN_SESSION_KEY)
    if not token or request.session.get(CHECKOUT_CART_SESSION_KEY) != snapshot:
        token = str(uuid4())
        request.session[CHECKOUT_TOKEN_SESSION_KEY] = token
        request.session[CHECKOUT_CART_SESSION_KEY] = snapshot
    return token


@login_required
def checkout(request):
    token_value = (
        request.POST.get("checkout_token") if request.method == "POST" else None
    )
    try:
        submitted_token = UUID(token_value) if token_value else None
    except (ValueError, TypeError, AttributeError):
        submitted_token = None

    if submitted_token and str(submitted_token) == request.session.get(
        CHECKOUT_TOKEN_SESSION_KEY
    ):
        existing_order = Order.objects.filter(
            user=request.user,
            checkout_token=submitted_token,
        ).first()
        if existing_order:
            return redirect("orders:detail", order_number=existing_order.order_number)

    cart = Cart(request)
    items = cart.get_items()
    if not items:
        messages.info(request, "Add a product to your cart before checkout.")
        return redirect("cart:detail")

    addresses = Address.objects.filter(user=request.user)
    if not addresses.exists():
        messages.info(request, "Add a shipping address before checkout.")
        return redirect("accounts:address_create")

    snapshot = _snapshot_cart(items)
    token = _checkout_token(request, snapshot)
    if request.method == "POST":
        form = CheckoutForm(request.POST, user=request.user)
        if form.is_valid():
            if str(form.cleaned_data["checkout_token"]) != token:
                form.add_error(
                    None,
                    "Your cart or product prices changed. Review checkout and try again.",
                )
                form.data = form.data.copy()
                form.data["checkout_token"] = token
            elif any(not item["is_available"] for item in items):
                form.add_error(
                    None,
                    "Some cart items are unavailable. Update your cart before checkout.",
                )
            else:
                try:
                    order = place_order(
                        request.user,
                        form.cleaned_data["address"].pk,
                        items,
                        form.cleaned_data["checkout_token"],
                        payment_method=form.cleaned_data["payment_method"],
                    )
                except ValidationError as error:
                    form.add_error(None, error.messages[0])
                else:
                    cart.clear()
                    messages.success(request, "Your order has been placed.")
                    return redirect(
                        "orders:detail",
                        order_number=order.order_number,
                    )
    else:
        form = CheckoutForm(
            user=request.user,
            initial={
                "address": addresses.filter(is_default=True).first()
                or addresses.first(),
                "checkout_token": token,
            },
        )

    return render(
        request,
        "orders/checkout.html",
        {
            "form": form,
            "items": items,
            "total": cart.get_total(items),
        },
    )


@login_required
def order_list(request):
    orders = Order.objects.filter(user=request.user).prefetch_related("items")
    return render(request, "orders/list.html", {"orders": orders})


@login_required
def order_detail(request, order_number):
    order = get_object_or_404(
        Order.objects.select_related("payment").prefetch_related(
            "items",
            "payment__attempts",
        ),
        order_number=order_number,
        user=request.user,
    )
    payment = getattr(order, "payment", None)
    refund = PaymentRefund.objects.filter(payment=payment).first() if payment else None
    latest_attempt = None
    if payment and payment.method == Payment.Method.SSLCOMMERZ:
        latest_attempt = next(iter(payment.attempts.all()), None)

    active_attempt_statuses = {
        PaymentAttempt.Status.INITIATING,
        PaymentAttempt.Status.PENDING,
        PaymentAttempt.Status.REVIEW,
    }
    can_start_gateway_payment = bool(
        payment
        and payment.method == Payment.Method.SSLCOMMERZ
        and payment.status == Payment.Status.PENDING
        and (
            latest_attempt is None
            or latest_attempt.status
            in (PaymentAttempt.Status.FAILED, PaymentAttempt.Status.CANCELLED)
            or (
                latest_attempt.status == PaymentAttempt.Status.PENDING
                and latest_attempt.checkout_url
            )
        )
    )
    can_cancel_order = bool(
        order.status == Order.Status.PENDING
        and (
            payment is None
            or (
                payment.status
                not in (
                    Payment.Status.PAID,
                    Payment.Status.REVIEW,
                    Payment.Status.REFUNDED,
                )
                and (
                    payment.method != Payment.Method.SSLCOMMERZ
                    or latest_attempt is None
                    or latest_attempt.status not in active_attempt_statuses
                )
            )
        )
    )
    return render(
        request,
        "orders/detail.html",
        {
            "order": order,
            "gateway_attempt": latest_attempt,
            "payment_refund": refund,
            "can_start_gateway_payment": can_start_gateway_payment,
            "can_cancel_order": can_cancel_order,
        },
    )


@login_required
@require_POST
def order_cancel(request, order_number):
    order = get_object_or_404(
        Order,
        order_number=order_number,
        user=request.user,
    )
    try:
        cancel_order(order.pk, request.user)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, "Your order has been cancelled.")
    return redirect("orders:detail", order_number=order.order_number)
