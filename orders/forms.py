from django import forms

from accounts.models import Address


class CheckoutForm(forms.Form):
    address = forms.ModelChoiceField(
        queryset=Address.objects.none(),
        empty_label=None,
        label="Shipping address",
    )
    checkout_token = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["address"].queryset = Address.objects.filter(user=user)
        self.fields["address"].widget.attrs["class"] = "form-select"
