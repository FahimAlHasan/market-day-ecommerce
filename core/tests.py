from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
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


class HealthCheckTests(TestCase):
    def test_health_endpoint_returns_plain_text(self):
        response = self.client.get(reverse("core:health"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")
        self.assertEqual(response["Content-Type"], "text/plain")

    def test_health_endpoint_rejects_non_get_requests(self):
        response = self.client.post(reverse("core:health"))

        self.assertEqual(response.status_code, 405)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SUPPORT_EMAIL="support@example.test",
)
class ContactFormTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("core:contact")
        self.form_data = {
            "name": "Sam Customer",
            "email": "sam@example.test",
            "subject": "Order question",
            "message": "Could you help me with my recent order?",
        }

    def test_guest_can_view_support_form(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/contact.html")
        self.assertContains(response, "Contact support")
        self.assertContains(response, "Send message")

    def test_valid_submission_emails_support_with_reply_to(self):
        response = self.client.post(self.url, self.form_data, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertContains(response, "Your message has been sent")
        self.assertEqual(len(mail.outbox), 1)
        support_email = mail.outbox[0]
        self.assertEqual(support_email.to, ["support@example.test"])
        self.assertEqual(support_email.reply_to, ["sam@example.test"])
        self.assertEqual(
            support_email.subject,
            "Market Day support request: Order question",
        )
        self.assertIn("Sam Customer", support_email.body)
        self.assertIn("Could you help me with my recent order?", support_email.body)

    def test_support_submission_is_rate_limited_per_source_address(self):
        first_response = self.client.post(self.url, self.form_data)
        second_response = self.client.post(self.url, self.form_data)

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 429)
        self.assertContains(
            second_response,
            "Please wait one minute before sending another support request.",
            status_code=429,
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_invalid_email_does_not_send_message(self):
        response = self.client.post(
            self.url,
            {**self.form_data, "email": "not-an-email"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"],
            "email",
            "Enter a valid email address.",
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_multiline_subject_is_rejected(self):
        response = self.client.post(
            self.url,
            {**self.form_data, "subject": "Order question\nBcc: attacker@example.test"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"],
            "subject",
            "Enter a subject on one line.",
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_smtp_exception_is_logged_and_not_reported_as_success(self):
        with (
            patch(
                "core.views.EmailMessage.send",
                side_effect=OSError("SMTP unavailable"),
            ),
            self.assertLogs("core.views", level="ERROR"),
        ):
            response = self.client.post(self.url, self.form_data)
        retry_response = self.client.post(self.url, self.form_data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "We could not send your message")
        self.assertNotContains(response, "Your message has been sent")
        self.assertEqual(retry_response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    def test_zero_sent_messages_is_not_reported_as_success(self):
        with (
            patch("core.views.EmailMessage.send", return_value=0),
            self.assertLogs("core.views", level="ERROR"),
        ):
            response = self.client.post(self.url, self.form_data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "We could not send your message")
        self.assertNotContains(response, "Your message has been sent")
        self.assertEqual(len(mail.outbox), 0)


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
