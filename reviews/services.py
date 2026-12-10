from orders.models import Order, OrderItem


def has_verified_purchase(user, product):
    return OrderItem.objects.filter(
        order__user=user,
        order__status=Order.Status.DELIVERED,
        product=product,
    ).exists()
