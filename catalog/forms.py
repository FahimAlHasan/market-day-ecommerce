from django import forms

from accounts.forms import StyledFormMixin

from .models import Category


class ProductFilterForm(StyledFormMixin, forms.Form):
    query = forms.CharField(
        required=False,
        max_length=100,
        label="Search products",
    )
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        required=False,
        empty_label="All categories",
    )
    availability = forms.ChoiceField(
        required=False,
        choices=(
            ("all", "All products"),
            ("in_stock", "In stock"),
            ("sold_out", "Sold out"),
        ),
        initial="all",
    )
    min_price = forms.DecimalField(
        required=False,
        min_value=0,
        label="Minimum price",
    )
    max_price = forms.DecimalField(
        required=False,
        min_value=0,
        label="Maximum price",
    )
    sort = forms.ChoiceField(
        required=False,
        choices=(
            ("newest", "Newest"),
            ("price_low", "Price: low to high"),
            ("price_high", "Price: high to low"),
            ("name", "Name"),
        ),
        initial="newest",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(is_active=True)

    def clean(self):
        cleaned_data = super().clean()
        min_price = cleaned_data.get("min_price")
        max_price = cleaned_data.get("max_price")
        if min_price is not None and max_price is not None and min_price > max_price:
            self.add_error("max_price", "Maximum price must be at least the minimum.")
        return cleaned_data
