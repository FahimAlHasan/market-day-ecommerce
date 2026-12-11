from django.db.models import Q

from .models import Product

PRODUCTS_PER_PAGE = 12

SORT_ORDERS = {
    "newest": ("-created_at", "-pk"),
    "price_low": ("price", "name"),
    "price_high": ("-price", "name"),
    "name": ("name",),
}


def get_catalog_products(filters=None):
    products = Product.objects.filter(
        is_active=True,
        category__is_active=True,
    ).select_related("category")

    if filters is None:
        return products.order_by(*SORT_ORDERS["newest"])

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

    return products.order_by(
        *SORT_ORDERS.get(filters.get("sort"), SORT_ORDERS["newest"])
    )
