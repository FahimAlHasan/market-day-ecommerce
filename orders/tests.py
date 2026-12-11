from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import transaction
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.models import Address
from cart.cart import CART_SESSION_KEY
from catalog.models import Category, Product
from payments.models import Payment, PaymentAttempt, PaymentRefund

from .admin import OrderAdmin, OrderAdminForm
from .models import Order, OrderItem
from .services import cancel_order

User = get_user_model()


class CheckoutAndOrderTests(TestCase):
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
        self.address = self.create_address(self.user)
        self.other_address = self.create_address(
            self.other_user,
            recipient_name="Other Customer",
            address_line_1="99 Other Road",
        )
        category = Category.objects.create(name="Checkout goods")
        self.product = Product.objects.create(
            category=category,
            name="Woven Basket",
            sku="BASKET-001",
            description="A woven storage basket.",
            price=Decimal("25.50"),
            stock=6,
        )
        self.client.force_login(self.user)
        self.client.post(
            reverse("cart:add", args=[self.product.pk]),
            {"quantity": "2"},
        )

    @staticmethod
    def create_address(user, **overrides):
        fields = {
            "recipient_name": "Sam Shopper",
            "phone_number": "+880 1712-345678",
            "address_line_1": "12 Market Road",
            "address_line_2": "Apartment 3",
            "city": "Dhaka",
            "region": "Dhaka",
            "postal_code": "1205",
            "country": "Bangladesh",
            **overrides,
        }
        return Address.objects.create(user=user, **fields)

    def get_checkout_token(self):
        response = self.client.get(reverse("orders:checkout"))
        self.assertEqual(response.status_code, 200)
        return response.context["form"].initial["checkout_token"]

    def submit_checkout(
        self,
        token,
        address=None,
        payment_method=Payment.Method.CASH_ON_DELIVERY,
    ):
        return self.client.post(
            reverse("orders:checkout"),
            {
                "address": (address or self.address).pk,
                "checkout_token": token,
                "payment_method": payment_method,
            },
        )

    def test_checkout_requires_authentication(self):
        self.client.logout()

        response = self.client.get(reverse("orders:checkout"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('orders:checkout')}",
        )

    def test_checkout_redirects_to_cart_when_empty(self):
        self.client.post(reverse("cart:remove", args=[self.product.pk]))

        response = self.client.get(reverse("orders:checkout"))

        self.assertRedirects(response, reverse("cart:detail"))

    def test_checkout_requires_a_saved_address(self):
        self.address.delete()

        response = self.client.get(reverse("orders:checkout"))

        self.assertRedirects(response, reverse("accounts:address_create"))

    def test_checkout_rejects_another_customers_address(self):
        token = self.get_checkout_token()

        response = self.submit_checkout(token, self.other_address)

        self.assertEqual(response.status_code, 200)
        self.assertIn("address", response.context["form"].errors)
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    def test_order_placement_snapshots_data_and_decrements_stock(self):
        token = self.get_checkout_token()
        response = self.submit_checkout(token)

        order = Order.objects.get(user=self.user)
        line = order.items.get()
        self.product.refresh_from_db()
        self.assertRedirects(
            response,
            reverse("orders:detail", args=[order.order_number]),
        )
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(
            order.payment.method,
            Payment.Method.CASH_ON_DELIVERY,
        )
        self.assertEqual(order.payment.amount, Decimal("51.00"))
        self.assertEqual(order.payment.currency, "BDT")
        self.assertEqual(order.payment.status, Payment.Status.PENDING)
        self.assertEqual(order.recipient_name, "Sam Shopper")
        self.assertEqual(order.address_line_1, "12 Market Road")
        self.assertEqual(line.product_name, "Woven Basket")
        self.assertEqual(line.sku, "BASKET-001")
        self.assertEqual(line.unit_price, Decimal("25.50"))
        self.assertEqual(line.quantity, 2)
        self.assertEqual(order.total, Decimal("51.00"))
        self.assertEqual(self.product.stock, 4)
        self.assertEqual(self.client.session.get(CART_SESSION_KEY), None)
        detail_response = self.client.get(
            reverse("orders:detail", args=[order.order_number])
        )
        self.assertContains(detail_response, "Cash on Delivery")
        self.assertContains(detail_response, "Pending")
        self.assertContains(detail_response, "BDT 51.00")

    def test_checkout_displays_cash_on_delivery(self):
        response = self.client.get(reverse("orders:checkout"))

        self.assertContains(response, "Cash on Delivery")
        self.assertContains(
            response,
            "Choose Cash on Delivery to pay in cash when your order arrives",
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_successful_checkout_sends_order_confirmation_after_commit(self):
        token = self.get_checkout_token()

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.submit_checkout(token)
            self.assertEqual(len(mail.outbox), 0)

        order = Order.objects.get(user=self.user)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(callbacks), 2)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertIn(order.order_number, mail.outbox[0].subject)
        self.assertIn("Woven Basket (BASKET-001) x 2", mail.outbox[0].body)
        self.assertIn("BDT 51.00", mail.outbox[0].body)
        self.assertIn("Payment method: Cash on Delivery", mail.outbox[0].body)
        self.assertIn("12 Market Road", mail.outbox[0].body)

    def test_order_uses_database_price_not_submitted_price(self):
        token = self.get_checkout_token()
        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address": self.address.pk,
                "checkout_token": token,
                "price": "0.01",
                "total": "0.02",
                "payment_method": Payment.Method.CASH_ON_DELIVERY,
            },
        )

        order = Order.objects.get(user=self.user)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(order.total, Decimal("51.00"))
        self.assertEqual(order.payment.method, Payment.Method.CASH_ON_DELIVERY)

    def test_unavailable_payment_method_is_rejected(self):
        token = self.get_checkout_token()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address": self.address.pk,
                "checkout_token": token,
                "payment_method": "bogus",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("payment_method", response.context["form"].errors)
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    def test_online_payment_requires_provider_configuration(self):
        token = self.get_checkout_token()

        response = self.submit_checkout(
            token,
            payment_method=Payment.Method.SSLCOMMERZ,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SSLCommerz credentials are not configured.")
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    @override_settings(
        SSLCOMMERZ_STORE_ID="sandbox-store",
        SSLCOMMERZ_STORE_PASSWD="sandbox-password",
        PUBLIC_SITE_URL="http://shop.example",
    )
    def test_online_checkout_requires_a_public_https_origin(self):
        token = self.get_checkout_token()

        response = self.submit_checkout(
            token,
            payment_method=Payment.Method.SSLCOMMERZ,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "PUBLIC_SITE_URL must be a public HTTPS origin",
        )
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    @override_settings(
        SSLCOMMERZ_STORE_ID="sandbox-store",
        SSLCOMMERZ_STORE_PASSWD="sandbox-password",
        PUBLIC_SITE_URL="https://shop.example",
    )
    def test_online_checkout_creates_server_priced_payment_record(self):
        token = self.get_checkout_token()

        response = self.submit_checkout(
            token,
            payment_method=Payment.Method.SSLCOMMERZ,
        )

        order = Order.objects.get(user=self.user)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(order.payment.method, Payment.Method.SSLCOMMERZ)
        self.assertEqual(order.payment.amount, Decimal("51.00"))
        self.assertContains(
            self.client.get(reverse("orders:detail", args=[order.order_number])),
            "Pay securely with SSLCommerz",
        )

    @override_settings(
        SSLCOMMERZ_STORE_ID="sandbox-store",
        SSLCOMMERZ_STORE_PASSWD="sandbox-password",
        PUBLIC_SITE_URL="https://shop.example",
    )
    def test_online_checkout_rejects_amount_below_provider_minimum(self):
        self.product.price = Decimal("4.50")
        self.product.save(update_fields=("price",))
        token = self.get_checkout_token()

        response = self.submit_checkout(
            token,
            payment_method=Payment.Method.SSLCOMMERZ,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "between BDT 10.00 and BDT 500,000.00")
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    def test_stock_is_revalidated_and_cart_is_preserved_when_unavailable(self):
        token = self.get_checkout_token()
        self.product.stock = 1
        self.product.save(update_fields=("stock",))

        response = self.submit_checkout(token)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Some cart items are unavailable.")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(
            self.client.session[CART_SESSION_KEY], {str(self.product.pk): 2}
        )

    def test_product_deactivation_during_checkout_prevents_order(self):
        token = self.get_checkout_token()
        self.product.is_active = False
        self.product.save(update_fields=("is_active",))

        response = self.submit_checkout(token)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Some cart items are unavailable.")
        self.assertEqual(Order.objects.count(), 0)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_repeated_checkout_submission_sends_only_one_confirmation(self):
        token = self.get_checkout_token()

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            first_response = self.submit_checkout(token)
            order = Order.objects.get(user=self.user)
            second_response = self.submit_checkout(token)

        self.assertRedirects(
            first_response,
            reverse("orders:detail", args=[order.order_number]),
        )
        self.assertRedirects(
            second_response,
            reverse("orders:detail", args=[order.order_number]),
        )
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(len(callbacks), 2)
        self.assertEqual(len(mail.outbox), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 4)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_checkout_crossing_low_stock_threshold_emails_staff(self):
        staff_user = User.objects.create_user(
            email="inventory-staff@example.com",
            username="inventory-staff",
            password="A-strong-password-123!",
            is_staff=True,
        )
        token = self.get_checkout_token()

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.submit_checkout(token)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(callbacks), 2)
        self.assertEqual(len(mail.outbox), 2)
        low_stock_email = next(
            message
            for message in mail.outbox
            if message.subject.startswith("Low stock")
        )
        self.assertEqual(low_stock_email.to, [staff_user.email])
        self.assertIn("Current stock: 4", low_stock_email.body)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_email_failure_does_not_undo_successful_order(self):
        token = self.get_checkout_token()

        with (
            self.assertLogs("django.test", level="ERROR") as logs,
            patch(
                "orders.notifications.send_mail",
                side_effect=OSError("SMTP unavailable"),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.submit_checkout(token)

        self.assertEqual(response.status_code, 302)
        self.assertIn("Error calling", logs.output[0])
        self.assertEqual(Order.objects.filter(user=self.user).count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 4)

    def test_cart_change_invalidates_old_checkout_token(self):
        token = self.get_checkout_token()
        self.client.post(
            reverse("cart:update", args=[self.product.pk]),
            {"quantity": "3"},
        )

        response = self.submit_checkout(token)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your cart or product prices changed.")
        self.assertEqual(Order.objects.count(), 0)

    def test_price_change_requires_checkout_review(self):
        token = self.get_checkout_token()
        self.product.price = Decimal("30.00")
        self.product.save(update_fields=("price",))

        response = self.submit_checkout(token)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "product prices changed")
        self.assertContains(response, "৳60.00")
        self.assertNotContains(response, f'value="{token}"')
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    def test_order_address_snapshot_survives_address_edit(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order = Order.objects.get(user=self.user)

        self.address.address_line_1 = "Updated Market Road"
        self.address.save(update_fields=("address_line_1",))
        order.refresh_from_db()

        self.assertEqual(order.address_line_1, "12 Market Road")

    def test_order_product_snapshot_survives_catalog_edit(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order_item = OrderItem.objects.get(order__user=self.user)

        self.product.name = "Renamed Basket"
        self.product.price = Decimal("40.00")
        self.product.save(update_fields=("name", "price"))
        order_item.refresh_from_db()

        self.assertEqual(order_item.product_name, "Woven Basket")
        self.assertEqual(order_item.unit_price, Decimal("25.50"))
        self.assertEqual(order_item.line_total, Decimal("51.00"))

    def test_order_history_and_details_are_private_to_the_owner(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order = Order.objects.get(user=self.user)

        self.client.force_login(self.other_user)
        response = self.client.get(reverse("orders:detail", args=[order.order_number]))
        history_response = self.client.get(reverse("orders:list"))

        self.assertEqual(response.status_code, 404)
        self.assertNotContains(history_response, order.order_number)

    def test_guest_must_sign_in_to_see_order_history(self):
        self.client.logout()

        response = self.client.get(reverse("orders:list"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('orders:list')}",
        )

    def test_pending_order_cancellation_restores_stock_once(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order = Order.objects.get(user=self.user)
        cancel_url = reverse("orders:cancel", args=[order.order_number])

        first_response = self.client.post(cancel_url)
        second_response = self.client.post(cancel_url, follow=True)

        self.assertRedirects(
            first_response,
            reverse("orders:detail", args=[order.order_number]),
        )
        self.assertContains(second_response, "Only pending orders can be cancelled.")
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(order.payment.status, Payment.Status.CANCELLED)
        self.assertEqual(self.product.stock, 6)

    def test_non_pending_order_cannot_be_cancelled(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order = Order.objects.get(user=self.user)
        order.status = Order.Status.SHIPPED
        order.save(update_fields=("status",))

        response = self.client.post(
            reverse("orders:cancel", args=[order.order_number]),
            follow=True,
        )

        self.assertContains(response, "Only pending orders can be cancelled.")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 4)

    def test_cancellation_requires_post(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order = Order.objects.get(user=self.user)

        response = self.client.get(reverse("orders:cancel", args=[order.order_number]))

        self.assertEqual(response.status_code, 405)

    def test_customer_cannot_cancel_another_customers_order(self):
        token = self.get_checkout_token()
        self.submit_checkout(token)
        order = Order.objects.get(user=self.user)
        self.client.force_login(self.other_user)

        response = self.client.post(reverse("orders:cancel", args=[order.order_number]))

        self.assertEqual(response.status_code, 404)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 4)


class OrderStatusNotificationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            email="status-customer@example.com",
            username="status-customer",
            password="A-strong-password-123!",
        )
        self.staff_user = User.objects.create_user(
            email="status-staff@example.com",
            username="status-staff",
            password="A-strong-password-123!",
            is_staff=True,
        )
        category = Category.objects.create(name="Status notification goods")
        self.product = Product.objects.create(
            category=category,
            name="Status Test Product",
            sku="STATUS-001",
            description="A product for order status notification tests.",
            price=Decimal("10.00"),
            stock=4,
        )
        self.order = Order.objects.create(
            checkout_token=uuid4(),
            user=self.customer,
            recipient_name="Status Customer",
            phone_number="+880 1700-000000",
            address_line_1="1 Status Road",
            city="Dhaka",
            region="Dhaka",
            country="Bangladesh",
        )
        OrderItem.objects.create(
            order=self.order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            unit_price=self.product.price,
            quantity=2,
        )
        self.request = RequestFactory().post("/admin/orders/order/")
        self.request.user = self.staff_user
        self.order_admin = OrderAdmin(Order, AdminSite())

    def test_order_admin_cannot_manually_mark_payment_as_paid(self):
        pending_form = OrderAdminForm(instance=self.order)
        pending_choices = dict(pending_form.fields["status"].choices)
        self.assertNotIn(Order.Status.PAID, pending_choices)

        payment = Payment.objects.create(
            order=self.order,
            method=Payment.Method.CASH_ON_DELIVERY,
            amount=Decimal("20.00"),
            status=Payment.Status.PAID,
        )
        self.order.status = Order.Status.PAID
        self.order.save(update_fields=("status",))
        paid_form = OrderAdminForm(instance=self.order)
        paid_choices = dict(paid_form.fields["status"].choices)
        self.assertIn(Order.Status.PAID, paid_choices)
        self.assertNotIn(Order.Status.PENDING, paid_choices)
        self.assertEqual(payment.status, Payment.Status.PAID)

    def test_order_admin_cannot_ship_during_refund_or_reset_a_refunded_order(self):
        payment = Payment.objects.create(
            order=self.order,
            method=Payment.Method.SSLCOMMERZ,
            amount=Decimal("20.00"),
            status=Payment.Status.PAID,
        )
        attempt = PaymentAttempt.objects.create(
            payment=payment,
            transaction_id=uuid4().hex[:30].upper(),
            bank_transaction_id="bank-tx-1",
            status=PaymentAttempt.Status.PAID,
        )
        PaymentRefund.objects.create(
            payment=payment,
            payment_attempt=attempt,
            refund_transaction_id=uuid4().hex[:30].upper(),
            amount=payment.amount,
            remarks="Customer return",
            status=PaymentRefund.Status.PROCESSING,
        )

        pending_form = OrderAdminForm(instance=self.order)
        pending_choices = dict(pending_form.fields["status"].choices)
        self.assertNotIn(Order.Status.SHIPPED, pending_choices)
        self.assertNotIn(Order.Status.DELIVERED, pending_choices)

        payment.status = Payment.Status.REFUNDED
        payment.save(update_fields=("status",))
        refund = payment.refund
        refund.status = PaymentRefund.Status.REFUNDED
        refund.save(update_fields=("status",))
        self.order.status = Order.Status.DELIVERED
        self.order.save(update_fields=("status",))

        refunded_form = OrderAdminForm(instance=self.order)
        refunded_choices = dict(refunded_form.fields["status"].choices)
        self.assertNotIn(Order.Status.PAID, refunded_choices)
        self.assertNotIn(Order.Status.PENDING, refunded_choices)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_staff_status_change_sends_email_after_commit(self):
        self.order.status = Order.Status.SHIPPED

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.order_admin.save_model(self.request, self.order, None, change=True)
            self.assertEqual(len(mail.outbox), 0)

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.customer.email])
        self.assertIn(self.order.order_number, mail.outbox[0].subject)
        self.assertIn("Previous status: Pending", mail.outbox[0].body)
        self.assertIn("Current status: Shipped", mail.outbox[0].body)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_admin_save_without_status_change_sends_no_email(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.order_admin.save_model(self.request, self.order, None, change=True)

        self.assertEqual(len(callbacks), 0)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_customer_cancellation_sends_status_email_after_commit(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            cancel_order(self.order.pk, self.customer)
            self.assertEqual(len(mail.outbox), 0)

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Current status: Cancelled", mail.outbox[0].body)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 6)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_rolled_back_cancellation_does_not_send_status_email(self):
        with (
            self.captureOnCommitCallbacks(execute=True) as callbacks,
            self.assertRaises(RuntimeError),
            transaction.atomic(),
        ):
            cancel_order(self.order.pk, self.customer)
            raise RuntimeError("Roll back the cancellation.")

        self.assertEqual(len(callbacks), 0)
        self.assertEqual(len(mail.outbox), 0)
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING)
        self.assertEqual(self.product.stock, 4)
