from typing import ClassVar

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_GET, require_http_methods
from django.views.generic import FormView

from .forms import AccountUpdateForm, RegistrationForm, ShippingAddressForm
from .models import Address
from .services import delete_address, save_address


class RegisterView(FormView):
    template_name = "accounts/form_page.html"
    form_class = RegistrationForm
    success_url = reverse_lazy("accounts:login")
    extra_context: ClassVar[dict[str, str]] = {
        "page_title": "Create your account",
        "heading": "Join market day",
        "submit_label": "Create account",
    }

    def form_valid(self, form):
        form.save()
        messages.success(
            self.request,
            "Your account is ready. Sign in to continue.",
        )
        return super().form_valid(form)


@login_required
def account(request):
    form = AccountUpdateForm(
        request.POST or None,
        instance=request.user,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your account details have been updated.")
        return redirect("accounts:account")

    return render(
        request,
        "accounts/account.html",
        {
            "form": form,
            "page_title": "My account",
        },
    )


@login_required
@require_GET
def address_list(request):
    addresses = Address.objects.filter(user=request.user)
    return render(
        request,
        "accounts/addresses/list.html",
        {"addresses": addresses},
    )


@login_required
@require_http_methods(["GET", "POST"])
def address_create(request):
    form = ShippingAddressForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        save_address(form, request.user)
        messages.success(request, "Your shipping address has been added.")
        return redirect("accounts:address_list")

    return render(
        request,
        "accounts/addresses/form.html",
        {"form": form, "heading": "Add a shipping address"},
    )


@login_required
@require_http_methods(["GET", "POST"])
def address_update(request, address_id):
    address = get_object_or_404(Address, pk=address_id, user=request.user)
    form = ShippingAddressForm(
        request.POST if request.method == "POST" else None,
        instance=address,
    )
    if request.method == "POST" and form.is_valid():
        save_address(form, request.user)
        messages.success(request, "Your shipping address has been updated.")
        return redirect("accounts:address_list")

    return render(
        request,
        "accounts/addresses/form.html",
        {"form": form, "heading": "Edit a shipping address"},
    )


@login_required
@require_http_methods(["GET", "POST"])
def address_delete(request, address_id):
    address = get_object_or_404(Address, pk=address_id, user=request.user)
    if request.method == "POST":
        delete_address(address, request.user)
        messages.success(request, "Your shipping address has been removed.")
        return redirect("accounts:address_list")

    return render(
        request,
        "accounts/addresses/confirm_delete.html",
        {"address": address},
    )
