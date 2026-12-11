from decimal import Decimal
from io import BytesIO

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms import modelform_factory
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .admin import ProductAdmin
from .models import (
    PRODUCT_IMAGE_MAX_BYTES,
    Category,
    Product,
    validate_product_image_size,
)
from .notifications import LOW_STOCK_THRESHOLD


class CatalogTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Home goods")
        self.product = self.create_product(
            name="Maple Bowl",
            sku="MAPLE-BOWL",
            description="A hand-finished wooden bowl.",
            price=Decimal("18.50"),
            stock=4,
        )
        self.list_url = reverse("catalog:product_list")

    def create_product(self, category=None, **fields):
        defaults = {
            "category": category or self.category,
            "name": "Sample product",
            "sku": "SAMPLE-001",
            "description": "A useful everyday product.",
            "price": Decimal("12.00"),
            "stock": 5,
        }
        defaults.update(fields)
        return Product.objects.create(**defaults)

    def product_form(self, upload):
        form_class = modelform_factory(
            Product,
            fields=(
                "category",
                "name",
                "sku",
                "description",
                "price",
                "stock",
                "image",
                "is_active",
            ),
        )
        return form_class(
            data={
                "category": self.category.pk,
                "name": "Uploaded product",
                "sku": "UPLOAD-001",
                "description": "A test product.",
                "price": "12.00",
                "stock": "1",
                "is_active": "on",
            },
            files={"image": upload},
        )

    def test_list_shows_active_products_only(self):
        inactive_product = self.create_product(
            name="Hidden product",
            sku="HIDDEN-001",
            is_active=False,
        )
        inactive_category = Category.objects.create(
            name="Archived",
            is_active=False,
        )
        inactive_category_product = self.create_product(
            category=inactive_category,
            name="Archived product",
            sku="ARCHIVED-001",
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.product.name)
        self.assertNotContains(response, inactive_product.name)
        self.assertNotContains(response, inactive_category_product.name)

    def test_search_filters_by_product_text(self):
        response = self.client.get(self.list_url, {"query": "maple"})

        self.assertContains(response, "Maple Bowl")
        self.assertNotContains(response, "Sample product")

    def test_category_stock_and_price_filters_combine(self):
        other_category = Category.objects.create(name="Accessories")
        self.create_product(
            name="Inexpensive bowl",
            sku="BOWL-CHEAP",
            price=Decimal("5.00"),
            stock=2,
        )
        self.create_product(
            name="Sold out bowl",
            sku="BOWL-SOLD",
            price=Decimal("19.00"),
            stock=0,
        )
        self.create_product(
            category=other_category,
            name="Maple accessory",
            sku="MAPLE-ACCESSORY",
            price=Decimal("19.00"),
            stock=2,
        )

        response = self.client.get(
            self.list_url,
            {
                "category": self.category.pk,
                "availability": "in_stock",
                "min_price": "10",
                "max_price": "20",
            },
        )

        self.assertContains(response, "Maple Bowl")
        self.assertNotContains(response, "Inexpensive bowl")
        self.assertNotContains(response, "Sold out bowl")
        self.assertNotContains(response, "Maple accessory")

    def test_sold_out_filter_returns_only_zero_stock_products(self):
        self.create_product(
            name="Sold out bowl",
            sku="BOWL-SOLD",
            stock=0,
        )

        response = self.client.get(self.list_url, {"availability": "sold_out"})

        self.assertContains(response, "Sold out bowl")
        self.assertNotContains(response, "Maple Bowl")

    def test_invalid_price_range_is_shown_to_the_customer(self):
        response = self.client.get(
            self.list_url,
            {"min_price": "20", "max_price": "10"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Maximum price must be at least the minimum.")
        self.assertContains(response, self.product.name)

    def test_price_sorting_and_pagination_preserve_filters(self):
        Product.objects.all().delete()
        for price in range(1, 14):
            self.create_product(
                name=f"Product {price:02}",
                sku=f"SKU-{price:03}",
                price=Decimal(price),
            )

        response = self.client.get(self.list_url, {"sort": "price_low"})
        page_obj = response.context["page_obj"]

        self.assertEqual(page_obj.paginator.count, 13)
        self.assertEqual(page_obj.number, 1)
        self.assertEqual(page_obj.object_list[0].price, Decimal("1.00"))
        self.assertIn("sort=price_low", response.context["next_page_query"])
        self.assertIn("page=2", response.context["next_page_query"])

        next_response = self.client.get(
            self.list_url,
            {"sort": "price_low", "page": "2"},
        )
        self.assertEqual(
            next_response.context["page_obj"].object_list[0].price, Decimal("13.00")
        )

    def test_detail_displays_product_and_category(self):
        response = self.client.get(
            reverse("catalog:product_detail", args=[self.product.slug])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.product.name)
        self.assertContains(response, self.category.name)
        self.assertContains(response, "A hand-finished wooden bowl.")

    def test_inactive_product_detail_returns_not_found(self):
        hidden_product = self.create_product(
            name="Hidden product",
            sku="HIDDEN-002",
            is_active=False,
        )

        response = self.client.get(
            reverse("catalog:product_detail", args=[hidden_product.slug])
        )

        self.assertEqual(response.status_code, 404)

    def test_duplicate_product_names_get_unique_slugs(self):
        another_product = self.create_product(
            name=self.product.name,
            sku="MAPLE-BOWL-2",
        )

        self.assertNotEqual(another_product.slug, self.product.slug)
        self.assertEqual(another_product.slug, "maple-bowl-2")

    def test_image_field_rejects_non_image_content(self):
        upload = SimpleUploadedFile(
            "not-an-image.jpg",
            b"not an image",
            content_type="image/jpeg",
        )
        form = self.product_form(upload)

        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)

    def test_image_field_rejects_disallowed_extensions(self):
        image_bytes = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_bytes, format="PNG")
        upload = SimpleUploadedFile(
            "product.gif",
            image_bytes.getvalue(),
            content_type="image/png",
        )
        form = self.product_form(upload)

        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)

    def test_oversized_product_image_is_rejected(self):
        upload = SimpleUploadedFile(
            "large.png",
            b"x" * (PRODUCT_IMAGE_MAX_BYTES + 1),
            content_type="image/png",
        )

        with self.assertRaises(ValidationError):
            validate_product_image_size(upload)


class CatalogAPITests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="API home goods")
        self.product = Product.objects.create(
            category=self.category,
            name="API Maple Bowl",
            sku="API-MAPLE-BOWL",
            description="A hand-finished wooden bowl.",
            price=Decimal("18.50"),
            stock=4,
        )
        self.products_url = reverse("catalog_api:products")

    def create_product(self, category=None, **fields):
        defaults = {
            "category": category or self.category,
            "name": "API Sample product",
            "sku": "API-SAMPLE-001",
            "description": "A useful everyday product.",
            "price": Decimal("12.00"),
            "stock": 5,
        }
        defaults.update(fields)
        return Product.objects.create(**defaults)

    def test_anonymous_product_list_returns_only_public_catalog_fields(self):
        response = self.client.get(self.products_url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        product = response.json()["results"][0]
        self.assertEqual(
            set(product),
            {
                "id",
                "name",
                "slug",
                "category",
                "price",
                "is_in_stock",
                "image",
                "detail_url",
                "add_to_cart_url",
            },
        )
        self.assertEqual(product["name"], self.product.name)
        self.assertEqual(product["price"], "18.50")
        self.assertTrue(product["is_in_stock"])
        self.assertEqual(
            product["detail_url"],
            reverse("catalog:product_detail", args=[self.product.slug]),
        )
        self.assertEqual(
            product["add_to_cart_url"],
            reverse("cart:add", args=[self.product.pk]),
        )

    def test_product_filters_match_the_server_rendered_catalog(self):
        self.create_product(
            name="API Sold out bowl",
            sku="API-SOLD-OUT",
            price=Decimal("15.00"),
            stock=0,
        )
        other_category = Category.objects.create(name="API accessories")
        self.create_product(
            category=other_category,
            name="API Maple accessory",
            sku="API-MAPLE-ACCESSORY",
            price=Decimal("19.00"),
        )

        response = self.client.get(
            self.products_url,
            {
                "category": self.category.pk,
                "availability": "in_stock",
                "min_price": "10",
                "max_price": "20",
                "sort": "price_high",
            },
        )

        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual([item["name"] for item in results], [self.product.name])

    def test_inactive_products_and_categories_are_not_exposed(self):
        inactive_product = self.create_product(
            name="API Hidden product",
            sku="API-HIDDEN",
            is_active=False,
        )
        inactive_category = Category.objects.create(
            name="API inactive",
            is_active=False,
        )
        self.create_product(
            category=inactive_category,
            name="API Archived product",
            sku="API-ARCHIVED",
        )

        products_response = self.client.get(self.products_url)
        category_response = self.client.get(reverse("catalog_api:categories"))

        product_names = [item["name"] for item in products_response.json()["results"]]
        category_names = [item["name"] for item in category_response.json()]
        self.assertIn(self.category.name, category_names)
        self.assertNotIn(inactive_product.name, product_names)
        self.assertNotIn("API Archived product", product_names)
        self.assertNotIn(inactive_category.name, category_names)

    def test_product_list_is_paginated(self):
        for number in range(12):
            self.create_product(
                name=f"API Product {number:02}",
                sku=f"API-PAGE-{number:02}",
            )

        first_page = self.client.get(self.products_url).json()
        second_page = self.client.get(first_page["next"]).json()

        self.assertEqual(first_page["count"], 13)
        self.assertEqual(len(first_page["results"]), 12)
        self.assertIsNone(second_page["next"])
        self.assertEqual(
            [item["name"] for item in second_page["results"]],
            [self.product.name],
        )

    def test_invalid_price_range_returns_json_validation_errors(self):
        response = self.client.get(
            self.products_url,
            {"min_price": "20", "max_price": "10"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["errors"]["max_price"][0]["message"],
            "Maximum price must be at least the minimum.",
        )


class CatalogAdminTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Admin goods")
        self.admin_user = get_user_model().objects.create_superuser(
            email="admin@example.com",
            username="catalog-admin",
            password="A-strong-password-123!",
        )
        self.client.force_login(self.admin_user)
        self.add_url = reverse("admin:catalog_product_add")

    def test_staff_can_create_products_through_django_admin(self):
        response = self.client.post(
            self.add_url,
            {
                "category": self.category.pk,
                "name": "Admin created product",
                "slug": "",
                "sku": "ADMIN-001",
                "description": "A staff-managed product.",
                "price": "22.50",
                "stock": "7",
                "is_active": "on",
                "_save": "Save",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        product = Product.objects.get(sku="ADMIN-001")
        self.assertEqual(product.slug, "admin-created-product")
        self.assertEqual(product.stock, 7)

    def test_customer_cannot_open_product_admin(self):
        customer = get_user_model().objects.create_user(
            email="customer@example.com",
            username="customer",
            password="A-strong-password-123!",
        )
        self.client.force_login(customer)

        response = self.client.get(self.add_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response.url)


class LowStockNotificationTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Low stock goods")
        self.product = Product.objects.create(
            category=self.category,
            name="Low Stock Bowl",
            sku="LOW-STOCK-001",
            description="A product for low-stock alert tests.",
            price=Decimal("18.00"),
            stock=8,
        )
        self.staff_user = get_user_model().objects.create_user(
            email="inventory-staff@example.com",
            username="inventory-staff",
            password="A-strong-password-123!",
            is_staff=True,
        )
        self.customer = get_user_model().objects.create_user(
            email="inventory-customer@example.com",
            username="inventory-customer",
            password="A-strong-password-123!",
        )
        self.inactive_staff = get_user_model().objects.create_user(
            email="inactive-staff@example.com",
            username="inactive-staff",
            password="A-strong-password-123!",
            is_staff=True,
            is_active=False,
        )
        self.request = RequestFactory().post("/admin/catalog/product/")
        self.request.user = self.staff_user
        self.product_admin = ProductAdmin(Product, AdminSite())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_stock_crossing_threshold_emails_active_staff_after_commit(self):
        another_staff_user = get_user_model().objects.create_user(
            email="another-inventory-staff@example.com",
            username="another-inventory-staff",
            password="A-strong-password-123!",
            is_staff=True,
        )
        self.product.stock = LOW_STOCK_THRESHOLD

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.product_admin.save_model(
                self.request,
                self.product,
                None,
                change=True,
            )
            self.assertEqual(len(mail.outbox), 0)

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(
            {tuple(alert.to) for alert in mail.outbox},
            {
                (self.staff_user.email,),
                (another_staff_user.email,),
            },
        )
        alert = next(
            message for message in mail.outbox if message.to == [self.staff_user.email]
        )
        self.assertIn("LOW-STOCK-001", alert.subject)
        self.assertIn("Current stock: 5", alert.body)
        self.assertIn("Alert threshold: 5 units", alert.body)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_inactive_product_stock_change_does_not_send_alert(self):
        self.product.is_active = False
        self.product.save(update_fields=("is_active",))
        self.product.stock = LOW_STOCK_THRESHOLD

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.product_admin.save_model(
                self.request,
                self.product,
                None,
                change=True,
            )

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_reductions_while_already_low_do_not_send_repeated_alerts(self):
        self.product.stock = LOW_STOCK_THRESHOLD
        self.product.save(update_fields=("stock",))
        self.product.stock -= 1

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.product_admin.save_model(
                self.request,
                self.product,
                None,
                change=True,
            )

        self.assertEqual(len(callbacks), 0)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_restocking_allows_a_later_threshold_crossing_alert(self):
        self.product.stock = LOW_STOCK_THRESHOLD
        self.product.save(update_fields=("stock",))

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.product.stock = LOW_STOCK_THRESHOLD + 1
            self.product_admin.save_model(
                self.request,
                self.product,
                None,
                change=True,
            )
            self.product.stock = LOW_STOCK_THRESHOLD
            self.product_admin.save_model(
                self.request,
                self.product,
                None,
                change=True,
            )

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_new_product_with_low_initial_stock_does_not_send_alert(self):
        product = Product(
            category=self.category,
            name="New Low Stock Bowl",
            sku="NEW-LOW-STOCK-001",
            description="A new product with intentionally low stock.",
            price=Decimal("18.00"),
            stock=0,
        )

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.product_admin.save_model(
                self.request,
                product,
                None,
                change=False,
            )

        self.assertEqual(len(callbacks), 0)
        self.assertEqual(len(mail.outbox), 0)
