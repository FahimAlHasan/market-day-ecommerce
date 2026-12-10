from decimal import Decimal

from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import (
    Count,
    DecimalField,
    ExpressionWrapper,
    F,
    Q,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce
from django.shortcuts import render
from django.utils import timezone

from catalog.models import Product
from orders.models import Order, OrderItem


def home(request):
    return render(request, "core/home.html")


@staff_member_required(login_url="admin:login")
def staff_dashboard(request):
    if not request.user.has_perms(("orders.view_order", "catalog.view_product")):
        raise PermissionDenied

    money_field = DecimalField(max_digits=12, decimal_places=2)
    line_value = ExpressionWrapper(
        F("unit_price") * F("quantity"),
        output_field=money_field,
    )
    zero_money = Value(Decimal("0.00"), output_field=money_field)
    month_start = timezone.localtime().replace(
        day=1,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )

    order_counts = Order.objects.aggregate(
        pending_orders=Count(
            "pk",
            filter=Q(status=Order.Status.PENDING),
        ),
        orders_this_month=Count(
            "pk",
            filter=Q(created_at__gte=month_start) & ~Q(status=Order.Status.CANCELLED),
        ),
    )
    revenue_statuses = (
        Order.Status.PAID,
        Order.Status.SHIPPED,
        Order.Status.DELIVERED,
    )
    sales = OrderItem.objects.filter(order__status__in=revenue_statuses).aggregate(
        sales_total=Coalesce(
            Sum(line_value),
            zero_money,
            output_field=money_field,
        ),
        sales_this_month=Coalesce(
            Sum(
                line_value,
                filter=Q(order__created_at__gte=month_start),
            ),
            zero_money,
            output_field=money_field,
        ),
    )
    products = Product.objects.filter(is_active=True)
    product_counts = products.aggregate(
        active_products=Count("pk"),
        out_of_stock_products=Count("pk", filter=Q(stock=0)),
    )
    recent_orders = (
        Order.objects.select_related("user")
        .prefetch_related("items")
        .order_by("-created_at", "-pk")[:8]
    )
    out_of_stock_products = (
        products.filter(stock=0).select_related("category").order_by("name")[:5]
    )

    return render(
        request,
        "core/staff_dashboard.html",
        {
            **order_counts,
            **sales,
            **product_counts,
            "active_customers": get_user_model()
            .objects.filter(is_active=True, is_staff=False)
            .count(),
            "recent_orders": recent_orders,
            "out_of_stock_product_list": out_of_stock_products,
        },
    )
