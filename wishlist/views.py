from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from catalog.models import Product

from .models import WishlistItem


@login_required
def wishlist(request):
    items = WishlistItem.objects.filter(user=request.user).select_related(
        "product",
        "product__category",
    )
    return render(request, "wishlist/list.html", {"items": items})


@login_required
@require_POST
def add(request, product_id):
    product = get_object_or_404(
        Product,
        pk=product_id,
        is_active=True,
        category__is_active=True,
    )
    _, created = WishlistItem.objects.get_or_create(
        user=request.user,
        product=product,
    )
    if created:
        messages.success(request, f"{product.name} was added to your wishlist.")
    else:
        messages.info(request, f"{product.name} is already in your wishlist.")
    return redirect("catalog:product_detail", slug=product.slug)


@login_required
@require_POST
def remove(request, product_id):
    item = get_object_or_404(
        WishlistItem,
        user=request.user,
        product_id=product_id,
    )
    item.delete()
    messages.success(request, "The product was removed from your wishlist.")
    return redirect("wishlist:list")
