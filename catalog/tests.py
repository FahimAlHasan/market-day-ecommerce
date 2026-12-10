from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms import modelform_factory
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .models import (
    PRODUCT_IMAGE_MAX_BYTES,
    Category,
    Product,
    validate_product_image_size,
)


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
