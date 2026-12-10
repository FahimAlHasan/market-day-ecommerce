from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import Address
from catalog.models import Category, Product
from orders.models import Order, OrderItem

from .models import Review
from .services import has_verified_purchase

User = get_user_model()


class ReviewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="reviewer@example.com",
            username="reviewer",
            password="A-strong-password-123!",
            first_name="Rae",
        )
        self.other_user = User.objects.create_user(
            email="other@example.com",
            username="other",
            password="A-strong-password-123!",
        )
        category = Category.objects.create(name="Review goods")
        self.product = Product.objects.create(
            category=category,
            name="Ceramic Mug",
            sku="MUG-001",
            description="A handmade ceramic mug.",
            price=Decimal("18.00"),
            stock=10,
        )
        self.address = Address.objects.create(
            user=self.user,
            recipient_name="Rae Reviewer",
            phone_number="+8801712345678",
            address_line_1="4 Review Lane",
            city="Dhaka",
            region="Dhaka",
            country="Bangladesh",
        )
        self.client.force_login(self.user)

    def create_order(self, user=None, status=Order.Status.DELIVERED):
        user = user or self.user
        address = self.address
        if user != self.user:
            address = Address.objects.create(
                user=user,
                recipient_name="Other Customer",
                phone_number="+8801712345679",
                address_line_1="8 Other Lane",
                city="Dhaka",
                region="Dhaka",
                country="Bangladesh",
            )
        order = Order.objects.create(
            checkout_token=uuid4(),
            user=user,
            shipping_address=address,
            recipient_name=address.recipient_name,
            phone_number=address.phone_number,
            address_line_1=address.address_line_1,
            address_line_2=address.address_line_2,
            city=address.city,
            region=address.region,
            postal_code=address.postal_code,
            country=address.country,
            status=status,
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            unit_price=self.product.price,
            quantity=1,
        )
        return order

    def review_data(self, **overrides):
        return {
            "rating": "4",
            "title": "Lovely mug",
            "body": "Comfortable to hold and nicely made.",
            **overrides,
        }

    def submit_url(self):
        return reverse("reviews:submit", args=[self.product.pk])

    def test_review_submission_requires_login(self):
        self.client.logout()

        response = self.client.post(self.submit_url(), self.review_data())

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.submit_url()}",
        )

    def test_customer_must_have_a_delivered_purchase_to_review(self):
        response = self.client.post(self.submit_url(), self.review_data(), follow=True)

        self.assertContains(response, "after a delivered order.")
        self.assertFalse(Review.objects.exists())

    def test_pending_order_does_not_verify_purchase(self):
        self.create_order(status=Order.Status.PENDING)

        self.assertFalse(has_verified_purchase(self.user, self.product))

    def test_another_customers_purchase_does_not_verify_this_user(self):
        self.create_order(user=self.other_user)

        self.assertFalse(has_verified_purchase(self.user, self.product))

    def test_delivered_customer_can_submit_review_for_moderation(self):
        self.create_order()

        response = self.client.post(
            self.submit_url(),
            self.review_data(),
            follow=True,
        )
        review = Review.objects.get(user=self.user, product=self.product)

        self.assertContains(response, "submitted for approval.")
        self.assertEqual(review.rating, 4)
        self.assertFalse(review.is_approved)

    def test_invalid_rating_is_rejected(self):
        self.create_order()

        response = self.client.post(
            self.submit_url(),
            self.review_data(rating="6"),
            follow=True,
        )

        self.assertContains(response, "Rating:")
        self.assertFalse(Review.objects.exists())

    def test_customer_can_update_their_review_and_it_returns_to_moderation(self):
        self.create_order()
        review = Review.objects.create(
            user=self.user,
            product=self.product,
            rating=3,
            title="Initial review",
            body="Initial review body.",
            is_approved=True,
        )

        response = self.client.post(
            self.submit_url(),
            self.review_data(rating="5", title="Updated review"),
            follow=True,
        )

        review.refresh_from_db()
        self.assertContains(response, "updated and submitted for approval.")
        self.assertEqual(
            Review.objects.filter(user=self.user, product=self.product).count(), 1
        )
        self.assertEqual(review.rating, 5)
        self.assertEqual(review.title, "Updated review")
        self.assertFalse(review.is_approved)

    def test_database_enforces_one_review_per_product_and_customer(self):
        Review.objects.create(
            user=self.user,
            product=self.product,
            rating=4,
            title="First review",
            body="Good.",
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            Review.objects.create(
                user=self.user,
                product=self.product,
                rating=5,
                title="Duplicate review",
                body="Also good.",
            )

    def test_only_approved_reviews_and_average_are_public(self):
        self.create_order()
        Review.objects.create(
            user=self.user,
            product=self.product,
            rating=4,
            title="Approved note",
            body="A public review.",
            is_approved=True,
        )
        Review.objects.create(
            user=self.other_user,
            product=self.product,
            rating=1,
            title="Awaiting moderation",
            body="This should not be public.",
            is_approved=False,
        )

        response = self.client.get(
            reverse("catalog:product_detail", args=[self.product.slug])
        )

        self.assertContains(response, "Approved note")
        self.assertContains(response, "4.0")
        self.assertNotContains(response, "Awaiting moderation")
        self.assertEqual(response.context["review_count"], 1)

    def test_customer_can_only_see_their_own_review_form(self):
        self.create_order(user=self.other_user)

        response = self.client.get(
            reverse("catalog:product_detail", args=[self.product.slug])
        )

        self.assertFalse(response.context["can_review"])
        self.assertIsNone(response.context["review_form"])
