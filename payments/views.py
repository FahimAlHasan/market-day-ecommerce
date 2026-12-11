from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from orders.models import Order

from .gateway import SSLCommerzCommunicationError, SSLCommerzError
from .models import Payment, PaymentAttempt
from .services import initiate_sslcommerz_payment, process_sslcommerz_notification


@login_required
@require_POST
def start_payment(request, order_number):
    order = get_object_or_404(
        Order.objects.select_related("payment"),
        order_number=order_number,
        user=request.user,
    )
    payment = getattr(order, "payment", None)
    if payment is None:
        return redirect("orders:detail", order_number=order.order_number)

    try:
        attempt = initiate_sslcommerz_payment(payment.pk)
    except (SSLCommerzError, ValidationError) as error:
        message = (
            error.messages[0] if isinstance(error, ValidationError) else str(error)
        )
        messages.error(request, message)
        return redirect("orders:detail", order_number=order.order_number)

    if attempt.status == Payment.Status.PAID:
        messages.success(request, "Your payment is confirmed.")
    elif attempt.checkout_url:
        return redirect(attempt.checkout_url)
    elif attempt.status == Payment.Status.REVIEW:
        messages.warning(
            request,
            "Your payment is under review. Please wait for an update.",
        )
    else:
        messages.info(
            request,
            "Payment session status is being confirmed. Do not start another payment.",
        )
    return redirect("orders:detail", order_number=order.order_number)


def _process_return(request):
    data = request.POST if request.method == "POST" else request.GET
    transaction_id = data.get("tran_id", "")
    validation_id = data.get("val_id", "")
    try:
        attempt = process_sslcommerz_notification(transaction_id, validation_id)
    except SSLCommerzCommunicationError as error:
        messages.warning(request, str(error))
        return redirect("orders:list")
    except (SSLCommerzError, ValidationError):
        messages.error(
            request,
            "We could not verify this payment. Check your order before retrying.",
        )
        return redirect("orders:list")

    attempt = PaymentAttempt.objects.select_related("payment__order").get(pk=attempt.pk)
    if attempt.status == attempt.Status.PAID:
        messages.success(request, "Your payment is confirmed.")
    elif attempt.status == attempt.Status.REVIEW:
        messages.warning(
            request,
            "Your payment is being reviewed. We will update your order when review is complete.",
        )
    elif attempt.status in (attempt.Status.FAILED, attempt.Status.CANCELLED):
        messages.info(
            request,
            "Payment was not completed. You can try again from your order details.",
        )
    else:
        messages.info(
            request,
            "Payment is still being confirmed. Check your order before retrying.",
        )
    return redirect(
        "orders:detail",
        order_number=attempt.payment.order.order_number,
    )


@csrf_exempt
@require_http_methods(["GET", "POST"])
def gateway_return(request):
    return _process_return(request)


@csrf_exempt
@require_POST
def gateway_ipn(request):
    try:
        process_sslcommerz_notification(
            request.POST.get("tran_id", ""),
            request.POST.get("val_id", ""),
        )
    except SSLCommerzCommunicationError:
        return HttpResponse(status=503)
    except (SSLCommerzError, ValidationError):
        return HttpResponseBadRequest()
    return HttpResponse(status=200)
