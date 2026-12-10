from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order

from .models import Payment
from .services import mark_cod_payment_collected

User = get_user_model()


class PaymentCollectionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="buyer@example.com",
            username="buyer",
            password="A-strong-password-123!",
        )
        self.order = Order.objects.create(
            user=self.user,
            checkout_token=uuid4(),
            recipient_name="Sam Shopper",
            phone_number="01700000000",
            address_line_1="12 Market Road",
            city="Dhaka",
            region="Dhaka",
            country="Bangladesh",
        )
        self.payment = Payment.objects.create(
            order=self.order,
            method=Payment.Method.CASH_ON_DELIVERY,
            amount=Decimal("51.00"),
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_collection_marks_payment_and_pending_order_paid(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            payment = mark_cod_payment_collected(self.payment.pk)

        self.order.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("now Paid", mail.outbox[0].subject)

    def test_collection_is_idempotent(self):
        mark_cod_payment_collected(self.payment.pk)

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            payment = mark_cod_payment_collected(self.payment.pk)

        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertEqual(callbacks, [])

    def test_cancelled_order_cannot_have_payment_collected(self):
        self.order.status = Order.Status.CANCELLED
        self.order.save(update_fields=("status",))

        with self.assertRaises(ValidationError):
            mark_cod_payment_collected(self.payment.pk)

        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)

    def test_staff_admin_action_marks_payment_collected(self):
        staff_user = User.objects.create_user(
            email="admin@example.com",
            username="admin",
            password="A-strong-password-123!",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)

        response = self.client.post(
            reverse("admin:payments_payment_changelist"),
            {
                "action": "mark_selected_as_collected",
                "_selected_action": [str(self.payment.pk)],
                "index": "0",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.order.status, Order.Status.PAID)
