from django import forms
from django.core.exceptions import ValidationError

from accounts.models import Address
from payments.gateway import SSLCommerzError, validate_configuration
from payments.models import Payment


class CheckoutForm(forms.Form):
    address = forms.ModelChoiceField(
        queryset=Address.objects.none(),
        empty_label=None,
        label="Shipping address",
    )
    payment_method = forms.ChoiceField(
        choices=Payment.Method.choices,
        initial=Payment.Method.CASH_ON_DELIVERY,
        label="Payment method",
        widget=forms.RadioSelect,
    )
    checkout_token = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["address"].queryset = Address.objects.filter(user=user)
        self.fields["address"].widget.attrs["class"] = "form-select"
        self.fields["payment_method"].widget.attrs["class"] = "form-check-input"

    def clean_payment_method(self):
        payment_method = self.cleaned_data["payment_method"]
        if payment_method == Payment.Method.SSLCOMMERZ:
            try:
                validate_configuration()
            except SSLCommerzError as error:
                raise ValidationError(str(error)) from error
            if len(self.user.email) > 50:
                raise ValidationError(
                    "This email address is too long for the payment provider."
                )
        return payment_method
