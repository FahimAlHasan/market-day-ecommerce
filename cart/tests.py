from decimal import Decimal

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from catalog.models import Category, Product

from .cart import CART_SESSION_KEY


class CartTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Everyday goods")
        self.product = Product.objects.create(
            category=self.category,
            name="Canvas Tote",
            sku="TOTE-001",
            description="A sturdy shopping tote.",
            price=Decimal("12.50"),
            stock=5,
        )

    def add_url(self, product=None):
        return reverse("cart:add", args=[(product or self.product).pk])

    def test_guest_can_add_product_to_session_cart(self):
        response = self.client.post(self.add_url(), {"quantity": "2"})

        self.assertRedirects(response, reverse("cart:detail"))
        self.assertEqual(
            self.client.session[CART_SESSION_KEY], {str(self.product.pk): 2}
        )

    def test_json_add_returns_updated_cart_state(self):
        response = self.client.post(
            self.add_url(),
            {"quantity": "2"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "message": "Canvas Tote was added to your cart.",
                "total": "25.00",
                "cart_count": 2,
                "item_count": 1,
                "unavailable_items": False,
                "item": {
                    "product_id": self.product.pk,
                    "quantity": 2,
                    "subtotal": "25.00",
                },
            },
        )

    def test_invalid_regular_add_redirects_to_product_detail(self):
        response = self.client.post(
            self.add_url(),
            {"quantity": "invalid"},
        )

        self.assertRedirects(
            response,
            reverse("catalog:product_detail", args=[self.product.slug]),
        )

    def test_json_add_rejects_invalid_quantity(self):
        response = self.client.post(
            self.add_url(),
            {"quantity": "invalid"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {"error": "Enter a valid quantity between 1 and 999."},
        )

    def test_cart_is_available_without_authentication(self):
        self.client.post(self.add_url(), {"quantity": "1"})

        response = self.client.get(reverse("cart:detail"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.product.name)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_cart_is_restored_by_the_same_session_cookie(self):
        self.client.post(self.add_url(), {"quantity": "2"})
        session_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        second_client = self.client_class()
        second_client.cookies[settings.SESSION_COOKIE_NAME] = session_cookie.value

        response = second_client.get(reverse("cart:detail"))

        self.assertContains(response, self.product.name)
        self.assertContains(response, 'value="2"')

    def test_adding_same_product_increments_quantity(self):
        self.client.post(self.add_url(), {"quantity": "2"})

        self.client.post(self.add_url(), {"quantity": "1"})

        self.assertEqual(
            self.client.session[CART_SESSION_KEY], {str(self.product.pk): 3}
        )

    def test_adding_more_than_stock_is_rejected(self):
        response = self.client.post(self.add_url(), {"quantity": "6"}, follow=True)

        self.assertContains(response, "Only 5 unit(s) of Canvas Tote are in stock.")
        self.assertEqual(self.client.session.get(CART_SESSION_KEY, {}), {})

    def test_combined_additions_cannot_exceed_stock(self):
        self.client.post(self.add_url(), {"quantity": "4"})

        response = self.client.post(
            self.add_url(),
            {"quantity": "2"},
            follow=True,
        )

        self.assertContains(response, "Only 5 unit(s) of Canvas Tote are in stock.")
        self.assertEqual(
            self.client.session[CART_SESSION_KEY], {str(self.product.pk): 4}
        )

    def test_invalid_add_quantity_is_rejected(self):
        for quantity in ("0", "-1", "abc", "1000"):
            with self.subTest(quantity=quantity):
                response = self.client.post(
                    self.add_url(),
                    {"quantity": quantity},
                    follow=True,
                )
                self.assertContains(
                    response, "Enter a valid quantity between 1 and 999."
                )

        self.assertEqual(self.client.session.get(CART_SESSION_KEY, {}), {})

    def test_unavailable_product_cannot_be_added(self):
        self.product.is_active = False
        self.product.save(update_fields=("is_active",))

        response = self.client.post(self.add_url(), {"quantity": "1"})

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.session.get(CART_SESSION_KEY, {}), {})

    def test_cart_displays_current_database_price_not_session_price(self):
        self.client.post(self.add_url(), {"quantity": "2"})
        self.product.price = Decimal("15.75")
        self.product.save(update_fields=("price",))

        response = self.client.get(reverse("cart:detail"))

        self.assertContains(response, "৳15.75 each")
        self.assertContains(response, "<span data-cart-subtotal>31.50</span>")
        self.assertContains(response, "<span data-cart-total>31.50</span>")
        self.assertNotContains(response, "৳25.00")

    def test_cart_marks_quantity_unavailable_when_stock_falls(self):
        self.client.post(self.add_url(), {"quantity": "4"})
        self.product.stock = 2
        self.product.save(update_fields=("stock",))

        response = self.client.get(reverse("cart:detail"))

        self.assertContains(response, "Only 2 in stock.")
        self.assertContains(response, "Some items are unavailable")

    def test_quantity_can_be_updated_to_available_amount(self):
        self.client.post(self.add_url(), {"quantity": "2"})

        response = self.client.post(
            reverse("cart:update", args=[self.product.pk]),
            {"quantity": "4"},
        )

        self.assertRedirects(response, reverse("cart:detail"))
        self.assertEqual(
            self.client.session[CART_SESSION_KEY], {str(self.product.pk): 4}
        )

    def test_json_update_returns_item_and_cart_totals(self):
        self.client.post(self.add_url(), {"quantity": "2"})

        response = self.client.post(
            reverse("cart:update", args=[self.product.pk]),
            {"quantity": "3"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cart_count"], 3)
        self.assertEqual(response.json()["total"], "37.50")
        self.assertEqual(response.json()["item"]["quantity"], 3)
        self.assertEqual(response.json()["item"]["subtotal"], "37.50")

    def test_quantity_update_above_stock_is_rejected(self):
        self.client.post(self.add_url(), {"quantity": "2"})

        response = self.client.post(
            reverse("cart:update", args=[self.product.pk]),
            {"quantity": "6"},
            follow=True,
        )

        self.assertContains(response, "Only 5 unit(s) of Canvas Tote are in stock.")
        self.assertEqual(
            self.client.session[CART_SESSION_KEY], {str(self.product.pk): 2}
        )

    def test_quantity_update_rejects_product_not_in_cart(self):
        response = self.client.post(
            reverse("cart:update", args=[self.product.pk]),
            {"quantity": "1"},
            follow=True,
        )

        self.assertContains(response, "That product is not in your cart.")
        self.assertEqual(self.client.session.get(CART_SESSION_KEY, {}), {})

    def test_remove_deletes_product_from_cart(self):
        self.client.post(self.add_url(), {"quantity": "2"})

        response = self.client.post(reverse("cart:remove", args=[self.product.pk]))

        self.assertRedirects(response, reverse("cart:detail"))
        self.assertEqual(self.client.session[CART_SESSION_KEY], {})

    def test_json_remove_returns_empty_cart_state(self):
        self.client.post(self.add_url(), {"quantity": "2"})

        response = self.client.post(
            reverse("cart:remove", args=[self.product.pk]),
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cart_count"], 0)
        self.assertEqual(response.json()["item_count"], 0)
        self.assertEqual(response.json()["total"], "0.00")
        self.assertEqual(response.json()["removed_product_id"], self.product.pk)

    def test_cart_mutations_require_post(self):
        response = self.client.get(self.add_url())

        self.assertEqual(response.status_code, 405)

    def test_deleted_products_are_removed_from_stale_session_cart(self):
        self.client.post(self.add_url(), {"quantity": "1"})
        self.product.delete()

        response = self.client.get(reverse("cart:detail"))

        self.assertContains(response, "Your cart is waiting for something lovely")
        self.assertEqual(self.client.session[CART_SESSION_KEY], {})
