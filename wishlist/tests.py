from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalog.models import Category, Product

from .models import WishlistItem

User = get_user_model()


class WishlistTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="shopper@example.com",
            username="shopper",
            password="A-strong-password-123!",
        )
        self.other_user = User.objects.create_user(
            email="other@example.com",
            username="other",
            password="A-strong-password-123!",
        )
        category = Category.objects.create(name="Wishlist goods")
        self.product = Product.objects.create(
            category=category,
            name="Linen Napkins",
            sku="NAPKIN-001",
            description="Soft linen napkins.",
            price="15.00",
            stock=4,
        )
        self.client.force_login(self.user)

    def test_wishlist_requires_authentication(self):
        self.client.logout()

        response = self.client.get(reverse("wishlist:list"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('wishlist:list')}",
        )

    def test_customer_can_add_product_to_wishlist(self):
        response = self.client.post(reverse("wishlist:add", args=[self.product.pk]))

        self.assertRedirects(
            response,
            reverse("catalog:product_detail", args=[self.product.slug]),
        )
        self.assertTrue(
            WishlistItem.objects.filter(user=self.user, product=self.product).exists()
        )

    def test_adding_existing_product_does_not_duplicate_entry(self):
        url = reverse("wishlist:add", args=[self.product.pk])

        self.client.post(url)
        response = self.client.post(url, follow=True)

        self.assertContains(response, "is already in your wishlist.")
        self.assertEqual(
            WishlistItem.objects.filter(user=self.user, product=self.product).count(),
            1,
        )

    def test_wishlist_is_private_to_each_customer(self):
        WishlistItem.objects.create(user=self.other_user, product=self.product)

        response = self.client.get(reverse("wishlist:list"))

        self.assertNotContains(response, self.product.name)
        self.assertEqual(len(response.context["items"]), 0)

    def test_customer_cannot_remove_another_users_wishlist_item(self):
        WishlistItem.objects.create(user=self.other_user, product=self.product)

        response = self.client.post(reverse("wishlist:remove", args=[self.product.pk]))

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            WishlistItem.objects.filter(
                user=self.other_user,
                product=self.product,
            ).exists()
        )

    def test_customer_can_remove_their_wishlist_item(self):
        WishlistItem.objects.create(user=self.user, product=self.product)

        response = self.client.post(reverse("wishlist:remove", args=[self.product.pk]))

        self.assertRedirects(response, reverse("wishlist:list"))
        self.assertFalse(
            WishlistItem.objects.filter(user=self.user, product=self.product).exists()
        )

    def test_inactive_product_cannot_be_added(self):
        self.product.is_active = False
        self.product.save(update_fields=("is_active",))

        response = self.client.post(reverse("wishlist:add", args=[self.product.pk]))

        self.assertEqual(response.status_code, 404)
        self.assertFalse(WishlistItem.objects.exists())

    def test_wishlist_mutations_require_post(self):
        response = self.client.get(reverse("wishlist:add", args=[self.product.pk]))

        self.assertEqual(response.status_code, 405)
