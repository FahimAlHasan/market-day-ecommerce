from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, render

from .forms import ProductFilterForm
from .models import Product

PRODUCTS_PER_PAGE = 12
SORT_ORDERS = {
    "newest": ("-created_at", "-pk"),
    "price_low": ("price", "name"),
    "price_high": ("-price", "name"),
    "name": ("name",),
}


def product_list(request):
    filter_form = ProductFilterForm(request.GET or None)
    products = Product.objects.filter(
        is_active=True,
        category__is_active=True,
    ).select_related("category")

    if filter_form.is_valid():
        filters = filter_form.cleaned_data
        query = filters.get("query")
        category = filters.get("category")
        availability = filters.get("availability")
        min_price = filters.get("min_price")
        max_price = filters.get("max_price")

        if query:
            products = products.filter(
                Q(name__icontains=query)
                | Q(description__icontains=query)
                | Q(sku__icontains=query)
            )
        if category:
            products = products.filter(category=category)
        if availability == "in_stock":
            products = products.filter(stock__gt=0)
        elif availability == "sold_out":
            products = products.filter(stock=0)
        if min_price is not None:
            products = products.filter(price__gte=min_price)
        if max_price is not None:
            products = products.filter(price__lte=max_price)

        products = products.order_by(
            *SORT_ORDERS.get(filters.get("sort"), SORT_ORDERS["newest"])
        )
    else:
        products = products.order_by(*SORT_ORDERS["newest"])

    page_obj = Paginator(products, PRODUCTS_PER_PAGE).get_page(request.GET.get("page"))
    query_parameters = request.GET.copy()
    query_parameters.pop("page", None)
    previous_page_query = query_parameters.copy()
    next_page_query = query_parameters.copy()
    if page_obj.has_previous():
        previous_page_query["page"] = page_obj.previous_page_number()
    if page_obj.has_next():
        next_page_query["page"] = page_obj.next_page_number()

    return render(
        request,
        "catalog/product_list.html",
        {
            "filter_form": filter_form,
            "page_obj": page_obj,
            "previous_page_query": previous_page_query.urlencode(),
            "next_page_query": next_page_query.urlencode(),
        },
    )


def product_detail(request, slug):
    product = get_object_or_404(
        Product.objects.select_related("category"),
        slug=slug,
        is_active=True,
        category__is_active=True,
    )
    return render(request, "catalog/product_detail.html", {"product": product})
