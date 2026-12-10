from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from catalog.models import Category, Product
from orders.models import Order, OrderItem

User = get_user_model()


class HomePageTests(TestCase):
    def test_home_page_renders_storefront_foundation(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/home.html")
        self.assertContains(response, "A better kind of everyday shopping")
        self.assertContains(response, "Browse the collection")


class StaffDashboardTests(TestCase):
    def setUp(self):
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="A-strong-password-123!",
            is_staff=True,
        )
        permissions = Permission.objects.filter(
            content_type__app_label__in=("catalog", "orders"),
            codename__in=("view_product", "view_order"),
        )
        self.staff_user.user_permissions.add(*permissions)

        self.customer = User.objects.create_user(
            email="customer@example.com",
            username="customer",
            password="A-strong-password-123!",
        )
        category = Category.objects.create(name="Dashboard goods")
        self.available_product = self.create_product(
            category,
            name="Available item",
            sku="DASHBOARD-AVAILABLE",
            stock=3,
        )
        self.out_of_stock_product = self.create_product(
            category,
            name="Out-of-stock item",
            sku="DASHBOARD-OUT",
            stock=0,
        )
        self.create_product(
            category,
            name="Inactive item",
            sku="DASHBOARD-INACTIVE",
            stock=0,
            is_active=False,
        )
        self.create_order(Order.Status.PENDING, Decimal("10.00"))
        self.create_order(Order.Status.PAID, Decimal("12.00"))
        self.create_order(Order.Status.DELIVERED, Decimal("8.00"))
        self.create_order(Order.Status.CANCELLED, Decimal("50.00"))
        self.client.force_login(self.staff_user)

    @staticmethod
    def create_product(category, **overrides):
        fields = {
            "category": category,
            "description": "A dashboard test product.",
            "price": Decimal("20.00"),
            **overrides,
        }
        return Product.objects.create(**fields)

    def create_order(self, status, unit_price):
        order = Order.objects.create(
            checkout_token=uuid4(),
            user=self.customer,
            recipient_name="Test Customer",
            phone_number="+880 1700-000000",
            address_line_1="1 Test Road",
            city="Dhaka",
            region="Dhaka",
            country="Bangladesh",
            status=status,
        )
        OrderItem.objects.create(
            order=order,
            product=self.available_product,
            product_name=self.available_product.name,
            sku=self.available_product.sku,
            unit_price=unit_price,
            quantity=1,
        )
        return order

    def test_staff_dashboard_shows_protected_metrics_and_recent_orders(self):
        response = self.client.get(reverse("core:staff_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/staff_dashboard.html")
        self.assertEqual(response.context["pending_orders"], 1)
        self.assertEqual(response.context["orders_this_month"], 3)
        self.assertEqual(response.context["active_customers"], 1)
        self.assertEqual(response.context["active_products"], 2)
        self.assertEqual(response.context["out_of_stock_products"], 1)
        self.assertEqual(response.context["sales_total"], Decimal("20.00"))
        self.assertEqual(
            response.context["sales_this_month"],
            Decimal("20.00"),
        )
        self.assertContains(response, self.out_of_stock_product.name)
        self.assertNotContains(response, "Inactive item")
        self.assertContains(response, self.customer.email)

    def test_staff_without_required_model_permissions_is_denied(self):
        staff_without_permissions = User.objects.create_user(
            email="limited-staff@example.com",
            username="limited-staff",
            password="A-strong-password-123!",
            is_staff=True,
        )
        self.client.force_login(staff_without_permissions)

        response = self.client.get(reverse("core:staff_dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_customer_is_redirected_away_from_staff_dashboard(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("core:staff_dashboard"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response.url)

    def test_guest_is_redirected_to_staff_login(self):
        self.client.logout()

        response = self.client.get(reverse("core:staff_dashboard"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response.url)
