from decimal import Decimal

from django.core.exceptions import ValidationError

from catalog.models import Product

CART_SESSION_KEY = "cart"
CHECKOUT_TOKEN_SESSION_KEY = "checkout_token"
CHECKOUT_CART_SESSION_KEY = "checkout_cart_snapshot"


class Cart:
    def __init__(self, request):
        self.session = request.session
        self._items = self.session.get(CART_SESSION_KEY, {})
        if not isinstance(self._items, dict):
            self._items = {}
            self.session[CART_SESSION_KEY] = self._items

    def _save(self):
        self.session[CART_SESSION_KEY] = self._items
        self.session.pop(CHECKOUT_TOKEN_SESSION_KEY, None)
        self.session.pop(CHECKOUT_CART_SESSION_KEY, None)
        self.session.modified = True

    @staticmethod
    def _validate_product(product, quantity):
        if not product.is_active or not product.category.is_active:
            raise ValidationError("This product is no longer available.")
        if quantity > product.stock:
            raise ValidationError(
                f"Only {product.stock} unit(s) of {product.name} are in stock."
            )

    def add(self, product, quantity=1):
        key = str(product.pk)
        current_quantity = self._items.get(key, 0)
        total_quantity = current_quantity + quantity
        self._validate_product(product, total_quantity)
        self._items[key] = total_quantity
        self._save()

    def update(self, product, quantity):
        self._validate_product(product, quantity)
        self._items[str(product.pk)] = quantity
        self._save()

    def remove(self, product):
        self._items.pop(str(product.pk), None)
        self._save()

    def clear(self):
        self._items = {}
        self.session.pop(CART_SESSION_KEY, None)
        self.session.modified = True

    def contains(self, product_id):
        return str(product_id) in self._items

    def get_items(self):
        product_ids = []
        for product_id in self._items:
            try:
                product_ids.append(int(product_id))
            except (TypeError, ValueError):
                continue

        products = Product.objects.filter(pk__in=product_ids).select_related("category")
        products_by_id = {str(product.pk): product for product in products}
        items = []
        stale_keys = []

        for key, quantity in self._items.items():
            product = products_by_id.get(key)
            if product is None or not isinstance(quantity, int) or quantity < 1:
                stale_keys.append(key)
                continue
            unit_price = product.price
            items.append(
                {
                    "product": product,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "subtotal": unit_price * quantity,
                    "is_available": (
                        product.is_active
                        and product.category.is_active
                        and quantity <= product.stock
                    ),
                }
            )

        if stale_keys:
            for key in stale_keys:
                self._items.pop(key, None)
            self._save()

        return items

    def get_total(self, items=None):
        if items is None:
            items = self.get_items()
        return sum(
            (item["subtotal"] for item in items),
            Decimal("0.00"),
        )

    def __len__(self):
        return sum(
            quantity
            for quantity in self._items.values()
            if isinstance(quantity, int) and quantity > 0
        )
