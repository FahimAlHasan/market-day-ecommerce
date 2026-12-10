from typing import ClassVar

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.generic import FormView

from .forms import AccountUpdateForm, RegistrationForm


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
