from django.contrib import messages
from django.core.exceptions import ValidationError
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
            "unavailable_items": any(not item["is_available"] for item in items),
        },
    )


@require_POST
def add(request, product_id):
    product = get_object_or_404(
        Product.objects.select_related("category"),
        pk=product_id,
        is_active=True,
        category__is_active=True,
    )
    form = CartQuantityForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid quantity between 1 and 999.")
        return redirect("catalog:product_detail", slug=product.slug)

    try:
        Cart(request).add(product, form.cleaned_data["quantity"])
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect("catalog:product_detail", slug=product.slug)

    messages.success(request, f"{product.name} was added to your cart.")
    return redirect("cart:detail")


@require_POST
def update(request, product_id):
    cart = Cart(request)
    if not cart.contains(product_id):
        messages.error(request, "That product is not in your cart.")
        return redirect("cart:detail")

    product = get_object_or_404(
        Product.objects.select_related("category"),
        pk=product_id,
    )
    form = CartQuantityForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid quantity between 1 and 999.")
        return redirect("cart:detail")

    try:
        cart.update(product, form.cleaned_data["quantity"])
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect("cart:detail")

    messages.success(request, f"Quantity updated for {product.name}.")
    return redirect("cart:detail")


@require_POST
def remove(request, product_id):
    cart = Cart(request)
    product = get_object_or_404(Product, pk=product_id)
    cart.remove(product)
    messages.success(request, f"{product.name} was removed from your cart.")
    return redirect("cart:detail")
