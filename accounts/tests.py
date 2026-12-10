from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Address

User = get_user_model()


class RegistrationTests(TestCase):
    def setUp(self):
        self.url = reverse("accounts:register")
        self.valid_data = {
            "email": "SHOPPER@example.com",
            "username": "shopper",
            "first_name": "Sam",
            "last_name": "Shopper",
            "password1": "A-strong-password-123!",
            "password2": "A-strong-password-123!",
        }

    def test_registration_creates_customer_with_normalized_email(self):
        response = self.client.post(self.url, self.valid_data)

        self.assertRedirects(response, reverse("accounts:login"))
        user = User.objects.get(username="shopper")
        self.assertEqual(user.email, "shopper@example.com")
        self.assertFalse(user.is_staff)
        self.assertTrue(user.check_password(self.valid_data["password1"]))

    def test_duplicate_email_is_rejected_case_insensitively(self):
        User.objects.create_user(
            email="shopper@example.com",
            username="existing",
            password="A-strong-password-123!",
        )

        response = self.client.post(self.url, self.valid_data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "An account with this email already exists.")
        self.assertEqual(User.objects.count(), 1)

    def test_registration_cannot_grant_staff_permissions(self):
        response = self.client.post(self.url, {**self.valid_data, "is_staff": "on"})

        self.assertRedirects(response, reverse("accounts:login"))
        self.assertFalse(User.objects.get(username="shopper").is_staff)

    def test_registration_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)

        response = client.post(self.url, self.valid_data)

        self.assertEqual(response.status_code, 403)

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            self.url,
            {
                **self.valid_data,
                "password1": "password",
                "password2": "password",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This password is too common.")
        self.assertFalse(User.objects.filter(username="shopper").exists())

    def test_superuser_manager_sets_administrator_permissions(self):
        user = User.objects.create_superuser(
            email="admin@example.com",
            username="admin",
            password="A-strong-password-123!",
        )

        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)


class AccountAccessTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="shopper@example.com",
            username="shopper",
            password="A-strong-password-123!",
            first_name="Sam",
        )

    def test_login_accepts_email_case_insensitively(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "SHOPPER@EXAMPLE.COM", "password": "A-strong-password-123!"},
        )

        self.assertRedirects(response, reverse("accounts:account"))
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_profile_requires_authentication(self):
        response = self.client.get(reverse("accounts:account"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('accounts:account')}",
        )

    def test_profile_updates_only_the_authenticated_user(self):
        other_user = User.objects.create_user(
            email="other@example.com",
            username="other",
            password="A-strong-password-123!",
            first_name="Other",
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("accounts:account"),
            {
                "email": "UPDATED@example.com",
                "first_name": "Updated",
                "last_name": "Shopper",
                "is_staff": "on",
            },
        )

        self.assertRedirects(response, reverse("accounts:account"))
        self.user.refresh_from_db()
        other_user.refresh_from_db()
        self.assertEqual(self.user.email, "updated@example.com")
        self.assertEqual(self.user.first_name, "Updated")
        self.assertFalse(self.user.is_staff)
        self.assertEqual(other_user.email, "other@example.com")
        self.assertEqual(other_user.first_name, "Other")

    def test_logout_ends_session(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("accounts:logout"))

        self.assertRedirects(response, reverse("core:home"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_change_updates_password(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("accounts:password_change"),
            {
                "old_password": "A-strong-password-123!",
                "new_password1": "Another-strong-password-456!",
                "new_password2": "Another-strong-password-456!",
            },
        )

        self.assertRedirects(response, reverse("accounts:password_change_done"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Another-strong-password-456!"))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_sends_email_for_known_account(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {"email": self.user.email},
        )

        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("password/reset/", mail.outbox[0].body)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_does_not_disclose_unknown_email(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {"email": "unknown@example.com"},
        )

        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)


class ShippingAddressTests(TestCase):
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
        self.client.force_login(self.user)
        self.address_data = {
            "recipient_name": "Sam Shopper",
            "phone_number": "+880 1712-345678",
            "address_line_1": "12 Market Road",
            "address_line_2": "Apartment 3",
            "city": "Dhaka",
            "region": "Dhaka",
            "postal_code": "1205",
            "country": "Bangladesh",
        }

    def create_address(self, user=None, **extra_fields):
        address_fields = {
            "recipient_name": "Sam Shopper",
            "phone_number": "+880 1712-345678",
            "address_line_1": "12 Market Road",
            "city": "Dhaka",
            "region": "Dhaka",
            **extra_fields,
        }
        return Address.objects.create(user=user or self.user, **address_fields)

    def test_address_list_requires_authentication(self):
        self.client.logout()

        response = self.client.get(reverse("accounts:address_list"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('accounts:address_list')}",
        )

    def test_first_address_becomes_default(self):
        response = self.client.post(
            reverse("accounts:address_create"),
            self.address_data,
        )

        self.assertRedirects(response, reverse("accounts:address_list"))
        address = Address.objects.get(user=self.user)
        self.assertTrue(address.is_default)

    def test_new_default_replaces_existing_default(self):
        old_default = self.create_address(is_default=True)

        response = self.client.post(
            reverse("accounts:address_create"),
            {
                **self.address_data,
                "address_line_1": "New Market Road",
                "is_default": "on",
            },
        )

        self.assertRedirects(response, reverse("accounts:address_list"))
        old_default.refresh_from_db()
        new_default = Address.objects.get(address_line_1="New Market Road")
        self.assertFalse(old_default.is_default)
        self.assertTrue(new_default.is_default)

    def test_unchecking_default_promotes_another_address(self):
        old_default = self.create_address(is_default=True)
        next_address = self.create_address(
            address_line_1="22 Market Road",
            is_default=False,
        )

        response = self.client.post(
            reverse("accounts:address_update", args=[old_default.pk]),
            self.address_data,
        )

        self.assertRedirects(response, reverse("accounts:address_list"))
        old_default.refresh_from_db()
        next_address.refresh_from_db()
        self.assertFalse(old_default.is_default)
        self.assertTrue(next_address.is_default)

    def test_removing_default_promotes_another_address(self):
        old_default = self.create_address(is_default=True)
        next_address = self.create_address(
            address_line_1="22 Market Road",
            is_default=False,
        )

        response = self.client.post(
            reverse("accounts:address_delete", args=[old_default.pk])
        )

        self.assertRedirects(response, reverse("accounts:address_list"))
        self.assertFalse(Address.objects.filter(pk=old_default.pk).exists())
        next_address.refresh_from_db()
        self.assertTrue(next_address.is_default)

    def test_customer_cannot_view_or_delete_another_users_address(self):
        other_address = self.create_address(
            user=self.other_user,
            address_line_1="99 Private Road",
        )

        edit_response = self.client.get(
            reverse("accounts:address_update", args=[other_address.pk])
        )
        delete_response = self.client.post(
            reverse("accounts:address_delete", args=[other_address.pk])
        )

        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertTrue(Address.objects.filter(pk=other_address.pk).exists())

    def test_invalid_phone_number_is_rejected(self):
        response = self.client.post(
            reverse("accounts:address_create"),
            {**self.address_data, "phone_number": "not a phone"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a valid phone number.")
        self.assertFalse(Address.objects.filter(user=self.user).exists())

    def test_database_allows_only_one_default_per_user(self):
        self.create_address(is_default=True)

        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_address(
                address_line_1="22 Market Road",
                is_default=True,
            )
