from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from .forms import EmailAuthenticationForm, StyledPasswordResetForm
from .views import (
    RegisterView,
    account,
    address_create,
    address_delete,
    address_list,
    address_update,
)

app_name = "accounts"

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path(
        "login/",
        auth_views.LoginView.as_view(
            authentication_form=EmailAuthenticationForm,
            template_name="accounts/form_page.html",
            extra_context={
                "page_title": "Sign in",
                "heading": "Welcome back",
                "submit_label": "Sign in",
            },
        ),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", account, name="account"),
    path("addresses/", address_list, name="address_list"),
    path("addresses/add/", address_create, name="address_create"),
    path(
        "addresses/<int:address_id>/edit/",
        address_update,
        name="address_update",
    ),
    path(
        "addresses/<int:address_id>/delete/",
        address_delete,
        name="address_delete",
    ),
    path(
        "password/change/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/form_page.html",
            success_url=reverse_lazy("accounts:password_change_done"),
            extra_context={
                "page_title": "Change password",
                "heading": "Choose a new password",
                "submit_label": "Update password",
            },
        ),
        name="password_change",
    ),
    path(
        "password/change/done/",
        auth_views.PasswordChangeDoneView.as_view(
            template_name="accounts/message_page.html",
            extra_context={
                "page_title": "Password changed",
                "heading": "Password updated",
                "message": "Your password has been changed.",
            },
        ),
        name="password_change_done",
    ),
    path(
        "password/reset/",
        auth_views.PasswordResetView.as_view(
            form_class=StyledPasswordResetForm,
            template_name="accounts/form_page.html",
            email_template_name="accounts/password_reset_email.txt",
            subject_template_name="accounts/password_reset_subject.txt",
            success_url=reverse_lazy("accounts:password_reset_done"),
            extra_context={
                "page_title": "Reset password",
                "heading": "Reset your password",
                "submit_label": "Send reset link",
            },
        ),
        name="password_reset",
    ),
    path(
        "password/reset/sent/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="accounts/message_page.html",
            extra_context={
                "page_title": "Reset email sent",
                "heading": "Check your inbox",
                "message": "If an account matches that email, a reset link has been sent.",
            },
        ),
        name="password_reset_done",
    ),
    path(
        "password/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="accounts/form_page.html",
            success_url=reverse_lazy("accounts:password_reset_complete"),
            extra_context={
                "page_title": "Choose a new password",
                "heading": "Choose a new password",
                "submit_label": "Save password",
            },
        ),
        name="password_reset_confirm",
    ),
    path(
        "password/reset/complete/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="accounts/message_page.html",
            extra_context={
                "page_title": "Password reset complete",
                "heading": "Password updated",
                "message": "Your password has been reset. You can now sign in.",
            },
        ),
        name="password_reset_complete",
    ),
]
