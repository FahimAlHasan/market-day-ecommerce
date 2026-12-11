from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from catalog.models import Product

from .cart import Cart
from .forms import CartQuantityForm


def detail(request):
    cart = Cart(request)
    items = cart.get_items()
    return render(
        request,
        "cart/detail.html",
        {
            "items": items,
            "total": cart.get_total(items),
            "cart_count": len(cart),
            "unavailable_items": any(not item["is_available"] for item in items),
        },
    )


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def _cart_json(cart, message, product=None, removed_product_id=None):
    items = cart.get_items()
    result = {
        "message": message,
        "total": f"{cart.get_total(items):.2f}",
        "cart_count": len(cart),
        "item_count": len(items),
        "unavailable_items": any(not item["is_available"] for item in items),
    }
    if product is not None:
        item = next(item for item in items if item["product"].pk == product.pk)
        result["item"] = {
            "product_id": product.pk,
            "quantity": item["quantity"],
            "subtotal": f"{item['subtotal']:.2f}",
        }
    if removed_product_id is not None:
        result["removed_product_id"] = removed_product_id
    return result


def _cart_error(
    request,
    message,
    redirect_to="cart:detail",
    redirect_kwargs=None,
    status=400,
):
    if _wants_json(request):
        return JsonResponse({"error": message}, status=status)
    messages.error(request, message)
    return redirect(redirect_to, **(redirect_kwargs or {}))


@require_POST
def add(request, product_id):
    try:
        product = get_object_or_404(
            Product.objects.select_related("category"),
            pk=product_id,
            is_active=True,
            category__is_active=True,
        )
    except Http404:
        if _wants_json(request):
            return _cart_error(
                request,
                "This product is no longer available.",
                status=404,
            )
        raise

    form = CartQuantityForm(request.POST)
    if not form.is_valid():
        return _cart_error(
            request,
            "Enter a valid quantity between 1 and 999.",
            redirect_to="catalog:product_detail",
            redirect_kwargs={"slug": product.slug},
        )

    cart = Cart(request)
    try:
        cart.add(product, form.cleaned_data["quantity"])
    except ValidationError as error:
        return _cart_error(
            request,
            error.messages[0],
            redirect_to="catalog:product_detail",
            redirect_kwargs={"slug": product.slug},
        )

    message = f"{product.name} was added to your cart."
    if _wants_json(request):
        return JsonResponse(_cart_json(cart, message, product=product))
    messages.success(request, message)
    return redirect("cart:detail")


@require_POST
def update(request, product_id):
    cart = Cart(request)
    if not cart.contains(product_id):
        return _cart_error(request, "That product is not in your cart.")

    try:
        product = get_object_or_404(
            Product.objects.select_related("category"),
            pk=product_id,
        )
    except Http404:
        if _wants_json(request):
            return _cart_error(
                request,
                "This product is no longer available.",
                status=404,
            )
        raise

    form = CartQuantityForm(request.POST)
    if not form.is_valid():
        return _cart_error(request, "Enter a valid quantity between 1 and 999.")

    try:
        cart.update(product, form.cleaned_data["quantity"])
    except ValidationError as error:
        return _cart_error(request, error.messages[0])

    message = f"Quantity updated for {product.name}."
    if _wants_json(request):
        return JsonResponse(_cart_json(cart, message, product=product))
    messages.success(request, message)
    return redirect("cart:detail")


@require_POST
def remove(request, product_id):
    cart = Cart(request)
    try:
        product = get_object_or_404(Product, pk=product_id)
    except Http404:
        if _wants_json(request):
            return _cart_error(
                request,
                "This product is no longer available.",
                status=404,
            )
        raise

    cart.remove(product)
    message = f"{product.name} was removed from your cart."
    if _wants_json(request):
        return JsonResponse(_cart_json(cart, message, removed_product_id=product.pk))
    messages.success(request, message)
    return redirect("cart:detail")
