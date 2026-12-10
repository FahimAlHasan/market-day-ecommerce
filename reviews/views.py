from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from catalog.models import Product

from .forms import ReviewForm
from .models import Review
from .services import has_verified_purchase


@login_required
@require_POST
def submit(request, product_id):
    product = get_object_or_404(
        Product,
        pk=product_id,
        is_active=True,
        category__is_active=True,
    )
    if not has_verified_purchase(request.user, product):
        messages.error(
            request,
            "You can review this product after a delivered order.",
        )
        return redirect("catalog:product_detail", slug=product.slug)

    existing_review = Review.objects.filter(
        user=request.user,
        product=product,
    ).first()
    form = ReviewForm(request.POST, instance=existing_review)
    if not form.is_valid():
        for field_name, errors in form.errors.items():
            label = form[field_name].label if field_name in form.fields else "Review"
            for error in errors:
                messages.error(request, f"{label}: {error}")
        return redirect("catalog:product_detail", slug=product.slug)

    try:
        with transaction.atomic():
            review = form.save(commit=False)
            review.user = request.user
            review.product = product
            review.is_approved = False
            review.save()
    except IntegrityError:
        messages.error(request, "A review for this product already exists.")
        return redirect("catalog:product_detail", slug=product.slug)

    messages.success(
        request,
        "Your review was submitted for approval."
        if existing_review is None
        else "Your review was updated and submitted for approval.",
    )
    return redirect("catalog:product_detail", slug=product.slug)
