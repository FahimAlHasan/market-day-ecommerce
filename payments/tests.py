from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.models import Category, Product
from orders.models import Order, OrderItem

from .gateway import (
    SSLCommerzCommunicationError,
    SSLCommerzResponseError,
    SSLCommerzSessionRejected,
    create_session,
    initiate_refund,
    query_refund,
    query_transaction,
    validate_transaction,
)
from .models import Payment, PaymentAttempt, PaymentRefund
from .services import (
    approve_reviewed_payment,
    initiate_full_sslcommerz_refund,
    initiate_sslcommerz_payment,
    mark_cod_payment_collected,
    process_sslcommerz_notification,
    refresh_sslcommerz_refund,
)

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


@override_settings(
    SSLCOMMERZ_STORE_ID="sandbox-store",
    SSLCOMMERZ_STORE_PASSWD="sandbox-password",
    SSLCOMMERZ_SANDBOX=True,
    PUBLIC_SITE_URL="https://shop.example",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class SSLCommerzPaymentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="buyer@example.com",
            username="buyer",
            password="A-strong-password-123!",
        )
        self.other_user = User.objects.create_user(
            email="other@example.com",
            username="other",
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
        category = Category.objects.create(name="Payment goods")
        product = Product.objects.create(
            category=category,
            name="Payment test item",
            sku="PAYMENT-001",
            description="A product for payment tests.",
            price=Decimal("25.50"),
            stock=2,
        )
        OrderItem.objects.create(
            order=self.order,
            product=product,
            product_name=product.name,
            sku=product.sku,
            unit_price=product.price,
            quantity=2,
        )
        self.payment = Payment.objects.create(
            order=self.order,
            method=Payment.Method.SSLCOMMERZ,
            amount=Decimal("51.00"),
        )

    def create_attempt(self, status=PaymentAttempt.Status.PENDING):
        return PaymentAttempt.objects.create(
            payment=self.payment,
            transaction_id=uuid4().hex[:30].upper(),
            status=status,
            checkout_url="https://sandbox.sslcommerz.com/pay/session",
        )

    def mark_payment_paid(self):
        attempt = self.create_attempt(status=PaymentAttempt.Status.PAID)
        attempt.bank_transaction_id = "bank-transaction-123"
        attempt.save(update_fields=("bank_transaction_id",))
        self.payment.status = Payment.Status.PAID
        self.payment.save(update_fields=("status",))
        self.order.status = Order.Status.PAID
        self.order.save(update_fields=("status",))
        return attempt

    @patch("payments.services.create_session")
    def test_customer_can_start_hosted_payment(self, create_session_mock):
        create_session_mock.return_value = {
            "status": "SUCCESS",
            "GatewayPageURL": "https://sandbox.sslcommerz.com/gwprocess/checkout",
            "sessionkey": "session-key",
        }
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("payments:start", args=[self.order.order_number])
        )

        attempt = PaymentAttempt.objects.get(payment=self.payment)
        parameters = create_session_mock.call_args.args[0]
        self.assertEqual(
            response["Location"],
            "https://sandbox.sslcommerz.com/gwprocess/checkout",
        )
        self.assertEqual(attempt.status, PaymentAttempt.Status.PENDING)
        self.assertEqual(len(attempt.transaction_id), 30)
        self.assertEqual(parameters["total_amount"], "51.00")
        self.assertEqual(parameters["num_of_item"], "2")
        self.assertEqual(parameters["currency"], "BDT")
        self.assertEqual(parameters["tran_id"], attempt.transaction_id)
        self.assertEqual(
            parameters["success_url"],
            "https://shop.example/payments/sslcommerz/success/",
        )

    @patch("payments.services.create_session")
    def test_another_customer_cannot_start_payment(self, create_session_mock):
        self.client.force_login(self.other_user)

        response = self.client.post(
            reverse("payments:start", args=[self.order.order_number])
        )

        self.assertEqual(response.status_code, 404)
        create_session_mock.assert_not_called()
        self.assertEqual(PaymentAttempt.objects.count(), 0)

    @patch("payments.services.create_session")
    def test_reopening_payment_reuses_active_session(self, create_session_mock):
        self.client.force_login(self.user)
        start_url = reverse("payments:start", args=[self.order.order_number])
        create_session_mock.return_value = {
            "status": "SUCCESS",
            "GatewayPageURL": "https://sandbox.sslcommerz.com/gwprocess/checkout",
            "sessionkey": "session-key",
        }

        first_response = self.client.post(start_url)
        second_response = self.client.post(start_url)

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 302)
        self.assertEqual(PaymentAttempt.objects.filter(payment=self.payment).count(), 1)
        create_session_mock.assert_called_once()

    @patch("payments.services.create_session")
    def test_rejected_gateway_session_can_be_retried(self, create_session_mock):
        create_session_mock.side_effect = [
            SSLCommerzSessionRejected("Rejected"),
            {
                "status": "SUCCESS",
                "GatewayPageURL": "https://sandbox.sslcommerz.com/gwprocess/checkout",
                "sessionkey": "session-key",
            },
        ]

        with self.assertRaises(SSLCommerzSessionRejected):
            initiate_sslcommerz_payment(self.payment.pk)

        failed_attempt = PaymentAttempt.objects.get(payment=self.payment)
        self.assertEqual(failed_attempt.status, PaymentAttempt.Status.FAILED)
        retry = initiate_sslcommerz_payment(self.payment.pk)
        self.assertEqual(retry.status, PaymentAttempt.Status.PENDING)
        self.assertEqual(PaymentAttempt.objects.filter(payment=self.payment).count(), 2)

    @patch("payments.services.validate_transaction")
    def test_verified_success_marks_payment_and_order_paid(self, validate_mock):
        attempt = self.create_attempt()
        validate_mock.return_value = {
            "tran_id": attempt.transaction_id,
            "val_id": "validation-id",
            "status": "VALID",
            "amount": "51.00",
            "currency": "BDT",
            "risk_level": "0",
            "bank_tran_id": "bank-transaction-success",
        }

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            result = process_sslcommerz_notification(
                attempt.transaction_id,
                "validation-id",
            )

        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(result.status, PaymentAttempt.Status.PAID)
        self.assertEqual(attempt.validation_id, "validation-id")
        self.assertEqual(attempt.bank_transaction_id, "bank-transaction-success")
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)
        validate_mock.assert_called_once_with("validation-id")

    @patch("payments.services.validate_transaction")
    def test_duplicate_success_notification_is_idempotent(self, validate_mock):
        attempt = self.create_attempt()
        validate_mock.return_value = {
            "tran_id": attempt.transaction_id,
            "status": "VALID",
            "amount": "51.00",
            "currency": "BDT",
            "risk_level": "0",
        }

        with self.captureOnCommitCallbacks(execute=True):
            process_sslcommerz_notification(attempt.transaction_id, "validation-id")
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            process_sslcommerz_notification(attempt.transaction_id, "validation-id")

        self.assertEqual(callbacks, [])
        self.assertEqual(len(mail.outbox), 1)
        validate_mock.assert_called_once()

    @patch("payments.services.validate_transaction")
    def test_mismatched_amount_does_not_mark_payment_paid(self, validate_mock):
        attempt = self.create_attempt()
        validate_mock.return_value = {
            "tran_id": attempt.transaction_id,
            "status": "VALID",
            "amount": "50.99",
            "currency": "BDT",
            "risk_level": "0",
        }

        with self.assertRaises(SSLCommerzResponseError):
            process_sslcommerz_notification(attempt.transaction_id, "validation-id")

        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)
        self.assertEqual(self.order.status, Order.Status.PENDING)

    @patch("payments.services.validate_transaction")
    def test_high_risk_success_waits_for_staff_review(self, validate_mock):
        attempt = self.create_attempt()
        validate_mock.return_value = {
            "tran_id": attempt.transaction_id,
            "status": "VALID",
            "amount": "51.00",
            "currency": "BDT",
            "risk_level": "1",
        }
        reviewer = User.objects.create_user(
            email="reviewer@example.com",
            username="reviewer",
            password="A-strong-password-123!",
            is_staff=True,
        )

        process_sslcommerz_notification(attempt.transaction_id, "validation-id")
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.REVIEW)
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW)
        self.assertEqual(self.order.status, Order.Status.PENDING)

        with self.captureOnCommitCallbacks(execute=True):
            approve_reviewed_payment(attempt.pk, reviewer)

        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.reviewed_by, reviewer)
        self.assertIsNotNone(attempt.reviewed_at)

    @patch("payments.services.validate_transaction")
    def test_late_high_risk_callback_cancels_the_retry(self, validate_mock):
        late_attempt = self.create_attempt(status=PaymentAttempt.Status.FAILED)
        retry_attempt = self.create_attempt()
        validate_mock.return_value = {
            "tran_id": late_attempt.transaction_id,
            "status": "VALID",
            "amount": "51.00",
            "currency": "BDT",
            "risk_level": "1",
        }

        process_sslcommerz_notification(late_attempt.transaction_id, "validation-id")

        late_attempt.refresh_from_db()
        retry_attempt.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(late_attempt.status, PaymentAttempt.Status.REVIEW)
        self.assertEqual(retry_attempt.status, PaymentAttempt.Status.CANCELLED)
        self.assertEqual(self.payment.status, Payment.Status.REVIEW)

    @patch("payments.services.validate_transaction")
    def test_high_risk_callback_does_not_downgrade_a_paid_payment(self, validate_mock):
        attempt = self.create_attempt()
        self.payment.status = Payment.Status.PAID
        self.payment.save(update_fields=("status",))
        self.order.status = Order.Status.PAID
        self.order.save(update_fields=("status",))
        validate_mock.return_value = {
            "tran_id": attempt.transaction_id,
            "status": "VALID",
            "amount": "51.00",
            "currency": "BDT",
            "risk_level": "1",
        }

        process_sslcommerz_notification(attempt.transaction_id, "validation-id")

        attempt.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW)
        self.assertEqual(self.payment.status, Payment.Status.PAID)

    def test_staff_admin_action_approves_reviewed_payment(self):
        attempt = self.create_attempt(status=PaymentAttempt.Status.REVIEW)
        self.payment.status = Payment.Status.REVIEW
        self.payment.save(update_fields=("status",))
        staff_user = User.objects.create_user(
            email="review-admin@example.com",
            username="review-admin",
            password="A-strong-password-123!",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)

        response = self.client.post(
            reverse("admin:payments_payment_changelist"),
            {
                "action": "approve_selected_reviewed_payments",
                "_selected_action": [str(self.payment.pk)],
                "index": "0",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.reviewed_by, staff_user)

    @patch("payments.services.initiate_refund")
    def test_refund_admin_action_requires_confirmation(self, initiate_refund_mock):
        attempt = self.mark_payment_paid()
        initiate_refund_mock.return_value = {
            "status": "success",
            "refund_ref_id": "refund-reference-admin",
            "bank_tran_id": attempt.bank_transaction_id,
        }
        staff_user = User.objects.create_user(
            email="refund-admin@example.com",
            username="refund-admin",
            password="A-strong-password-123!",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)
        url = reverse("admin:payments_payment_changelist")
        action_data = {
            "action": "initiate_selected_full_refund",
            "_selected_action": [str(self.payment.pk)],
            "index": "0",
        }
        other_order = Order.objects.create(
            user=self.user,
            checkout_token=uuid4(),
            recipient_name="Sam Shopper",
            phone_number="01700000000",
            address_line_1="12 Market Road",
            city="Dhaka",
            region="Dhaka",
            country="Bangladesh",
        )
        other_payment = Payment.objects.create(
            order=other_order,
            method=Payment.Method.CASH_ON_DELIVERY,
            amount=Decimal("10.00"),
        )
        multiple_selection = self.client.post(
            url,
            {
                **action_data,
                "_selected_action": [
                    str(self.payment.pk),
                    str(other_payment.pk),
                ],
            },
        )
        self.assertEqual(multiple_selection.status_code, 302)
        initiate_refund_mock.assert_not_called()

        confirmation = self.client.post(url, action_data)

        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Confirm full refund")
        initiate_refund_mock.assert_not_called()

        response = self.client.post(
            url,
            {
                **action_data,
                "confirm_refund": "yes",
                "refund_remarks": "Customer returned the order",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            PaymentRefund.objects.get(payment=self.payment).status,
            PaymentRefund.Status.PROCESSING,
        )
        initiate_refund_mock.assert_called_once()

    @patch("payments.services.initiate_refund")
    def test_customer_cannot_trigger_the_admin_refund_action(
        self,
        initiate_refund_mock,
    ):
        self.mark_payment_paid()
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("admin:payments_payment_changelist"),
            {
                "action": "initiate_selected_full_refund",
                "_selected_action": [str(self.payment.pk)],
                "index": "0",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(PaymentRefund.objects.exists())
        initiate_refund_mock.assert_not_called()

    def test_customer_order_details_show_refund_status(self):
        attempt = self.mark_payment_paid()
        self.payment.status = Payment.Status.REFUNDED
        self.payment.save(update_fields=("status",))
        PaymentRefund.objects.create(
            payment=self.payment,
            payment_attempt=attempt,
            refund_transaction_id=uuid4().hex[:30].upper(),
            refund_reference_id="refund-reference-ui",
            amount=self.payment.amount,
            remarks="Customer return",
            status=PaymentRefund.Status.REFUNDED,
            completed_at=timezone.now(),
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("orders:detail", args=[self.order.order_number])
        )

        self.assertContains(response, "Full refund: Refunded (BDT 51.00)")

    @patch("payments.services.initiate_refund")
    def test_staff_can_initiate_a_full_refund(self, initiate_refund_mock):
        attempt = self.mark_payment_paid()
        initiate_refund_mock.return_value = {
            "status": "success",
            "refund_ref_id": "refund-reference-1",
            "bank_tran_id": attempt.bank_transaction_id,
        }

        refund = initiate_full_sslcommerz_refund(
            self.payment.pk,
            self.user,
            "Customer returned the order",
        )

        self.payment.refresh_from_db()
        self.assertEqual(refund.status, PaymentRefund.Status.PROCESSING)
        self.assertEqual(refund.amount, Decimal("51.00"))
        self.assertEqual(refund.payment_attempt, attempt)
        self.assertEqual(refund.initiated_by, self.user)
        self.assertEqual(refund.refund_reference_id, "refund-reference-1")
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        initiate_refund_mock.assert_called_once_with(
            attempt.bank_transaction_id,
            refund.refund_transaction_id,
            "51.00",
            "Customer returned the order",
        )

    @patch("payments.services.initiate_refund")
    def test_failed_refund_can_retry_with_the_same_provider_transaction_id(
        self,
        initiate_refund_mock,
    ):
        self.mark_payment_paid()
        initiate_refund_mock.side_effect = [
            {"status": "failed", "errorReason": "Bank declined the request"},
            {
                "status": "success",
                "refund_ref_id": "refund-reference-2",
                "bank_tran_id": "bank-transaction-123",
            },
        ]

        refund = initiate_full_sslcommerz_refund(
            self.payment.pk,
            self.user,
            "Customer return",
        )
        failed_transaction_id = refund.refund_transaction_id
        self.assertEqual(refund.status, PaymentRefund.Status.FAILED)
        self.assertEqual(refund.error_reason, "Bank declined the request")

        refund = initiate_full_sslcommerz_refund(
            self.payment.pk,
            self.user,
            "Retry customer return",
        )

        self.assertEqual(refund.status, PaymentRefund.Status.PROCESSING)
        self.assertEqual(refund.refund_transaction_id, failed_transaction_id)
        self.assertEqual(initiate_refund_mock.call_count, 2)

    @patch("payments.services.initiate_refund")
    def test_uncertain_refund_response_is_held_for_staff_retry(
        self,
        initiate_refund_mock,
    ):
        self.mark_payment_paid()
        initiate_refund_mock.side_effect = SSLCommerzCommunicationError(
            "Could not communicate with SSLCommerz."
        )

        with self.assertRaises(SSLCommerzCommunicationError):
            initiate_full_sslcommerz_refund(
                self.payment.pk,
                self.user,
                "Customer return",
            )

        refund = PaymentRefund.objects.get(payment=self.payment)
        self.assertEqual(refund.status, PaymentRefund.Status.REVIEW)
        self.assertFalse(refund.refund_reference_id)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)

    @patch("payments.services.query_refund")
    def test_refund_is_complete_only_after_provider_status_confirmation(
        self,
        query_refund_mock,
    ):
        attempt = self.mark_payment_paid()
        refund = PaymentRefund.objects.create(
            payment=self.payment,
            payment_attempt=attempt,
            refund_transaction_id=uuid4().hex[:30].upper(),
            refund_reference_id="refund-reference-3",
            amount=self.payment.amount,
            remarks="Customer return",
            status=PaymentRefund.Status.PROCESSING,
        )
        query_refund_mock.return_value = {
            "refund_ref_id": refund.refund_reference_id,
            "bank_tran_id": attempt.bank_transaction_id,
            "tran_id": attempt.transaction_id,
            "status": "refunded",
        }

        refund = refresh_sslcommerz_refund(refund.pk)

        self.payment.refresh_from_db()
        self.assertEqual(refund.status, PaymentRefund.Status.REFUNDED)
        self.assertIsNotNone(refund.completed_at)
        self.assertEqual(self.payment.status, Payment.Status.REFUNDED)

    @patch("payments.services.query_refund")
    def test_mismatched_refund_status_is_held_for_review(self, query_refund_mock):
        attempt = self.mark_payment_paid()
        refund = PaymentRefund.objects.create(
            payment=self.payment,
            payment_attempt=attempt,
            refund_transaction_id=uuid4().hex[:30].upper(),
            refund_reference_id="refund-reference-4",
            amount=self.payment.amount,
            remarks="Customer return",
            status=PaymentRefund.Status.PROCESSING,
        )
        query_refund_mock.return_value = {
            "refund_ref_id": "another-refund",
            "bank_tran_id": attempt.bank_transaction_id,
            "tran_id": attempt.transaction_id,
            "status": "refunded",
        }

        refund = refresh_sslcommerz_refund(refund.pk)

        self.payment.refresh_from_db()
        self.assertEqual(refund.status, PaymentRefund.Status.REVIEW)
        self.assertEqual(self.payment.status, Payment.Status.PAID)

    def test_unpaid_or_non_sslcommerz_payments_cannot_be_refunded(self):
        with self.assertRaises(ValidationError):
            initiate_full_sslcommerz_refund(
                self.payment.pk,
                self.user,
                "Customer return",
            )

    def test_refund_reason_must_fit_the_provider_limit(self):
        self.mark_payment_paid()
        for reason in ("", "   ", "r" * 256):
            with self.subTest(reason_length=len(reason)):
                with self.assertRaises(ValidationError):
                    initiate_full_sslcommerz_refund(
                        self.payment.pk,
                        self.user,
                        reason,
                    )

        self.assertFalse(PaymentRefund.objects.exists())

        self.payment.method = Payment.Method.CASH_ON_DELIVERY
        self.payment.status = Payment.Status.PAID
        self.payment.save(update_fields=("method", "status"))
        with self.assertRaises(ValidationError):
            initiate_full_sslcommerz_refund(
                self.payment.pk,
                self.user,
                "Customer return",
            )

    @patch("payments.services.query_transaction")
    def test_verified_failure_allows_a_new_attempt(self, query_mock):
        attempt = self.create_attempt()
        query_mock.return_value = {
            "tran_id": attempt.transaction_id,
            "status": "FAILED",
        }

        result = process_sslcommerz_notification(attempt.transaction_id)

        self.payment.refresh_from_db()
        self.assertEqual(result.status, PaymentAttempt.Status.FAILED)
        self.assertEqual(self.payment.status, Payment.Status.PENDING)

    @patch("payments.views.process_sslcommerz_notification")
    def test_ipn_endpoint_accepts_provider_post_without_csrf(self, process_mock):
        process_mock.return_value = self.create_attempt()
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("payments:ipn"),
            {"tran_id": "sandbox-transaction"},
        )

        self.assertEqual(response.status_code, 200)


@override_settings(
    SSLCOMMERZ_STORE_ID="sandbox-store",
    SSLCOMMERZ_STORE_PASSWD="sandbox-password",
    SSLCOMMERZ_SANDBOX=True,
    PUBLIC_SITE_URL="https://shop.example",
)
class SSLCommerzGatewayClientTests(TestCase):
    @patch("payments.gateway.build_opener")
    def test_session_api_uses_sandbox_and_rejects_untrusted_redirects(
        self,
        opener_factory_mock,
    ):
        opener_mock = MagicMock()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = (
            b'{"status":"SUCCESS","GatewayPageURL":'
            b'"https://sandbox.sslcommerz.com/gwprocess/checkout"}'
        )
        opener_mock.open.return_value = response
        opener_factory_mock.return_value = opener_mock

        result = create_session({"tran_id": "abc"})

        request = opener_mock.open.call_args.args[0]
        self.assertIn(
            "https://sandbox.sslcommerz.com/gwprocess/v4/api.php",
            request.full_url,
        )
        self.assertIn(b"store_id=sandbox-store", request.data)
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(
            opener_factory_mock.call_args.args[0].__name__,
            "_NoRedirectHandler",
        )

        response.__enter__.return_value.read.return_value = (
            b'{"status":"SUCCESS","GatewayPageURL":"https://attacker.example/pay"}'
        )
        with self.assertRaises(SSLCommerzResponseError):
            create_session({"tran_id": "abc"})

    @patch("payments.gateway.build_opener")
    def test_validation_and_status_query_use_the_sandbox_apis(
        self,
        opener_factory_mock,
    ):
        opener_mock = MagicMock()
        response = MagicMock()
        response.__enter__.return_value.read.side_effect = [
            b'{"tran_id":"tran-123","status":"VALID"}',
            b'[{"tran_id":"tran-123","status":"FAILED"}]',
        ]
        opener_mock.open.return_value = response
        opener_factory_mock.return_value = opener_mock

        validation = validate_transaction("validation-id")
        status = query_transaction("tran-123")

        self.assertEqual(validation["status"], "VALID")
        self.assertEqual(status["status"], "FAILED")
        validation_url = opener_mock.open.call_args_list[0].args[0].full_url
        query_url = opener_mock.open.call_args_list[1].args[0].full_url
        self.assertIn("/validator/api/validationserverAPI.php?", validation_url)
        self.assertIn("val_id=validation-id", validation_url)
        self.assertIn("/validator/api/merchantTransIDvalidationAPI.php?", query_url)
        self.assertIn("tran_id=tran-123", query_url)

    @patch("payments.gateway.build_opener")
    def test_refund_apis_use_the_sandbox_host(self, opener_factory_mock):
        opener_mock = MagicMock()
        response = MagicMock()
        response.__enter__.return_value.read.side_effect = [
            b'{"status":"success","refund_ref_id":"refund-reference"}',
            b'{"status":"refunded","refund_ref_id":"refund-reference"}',
        ]
        opener_mock.open.return_value = response
        opener_factory_mock.return_value = opener_mock

        initiated = initiate_refund(
            "bank-transaction",
            "refund-transaction",
            "51.00",
            "Customer return",
        )
        queried = query_refund("refund-reference")

        self.assertEqual(initiated["status"], "success")
        self.assertEqual(queried["status"], "refunded")
        initiation_url = opener_mock.open.call_args_list[0].args[0].full_url
        query_url = opener_mock.open.call_args_list[1].args[0].full_url
        self.assertIn(
            "https://sandbox.sslcommerz.com/validator/api/merchantTransIDvalidationAPI.php?",
            initiation_url,
        )
        self.assertIn("refund_trans_id=refund-transaction", initiation_url)
        self.assertIn("bank_tran_id=bank-transaction", initiation_url)
        self.assertIn("refund_ref_id=refund-reference", query_url)
