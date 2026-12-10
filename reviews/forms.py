from typing import ClassVar

from django import forms

from .models import Review


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ("rating", "title", "body")
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "rating": forms.Select(
                choices=(
                    (5, "5 - Excellent"),
                    (4, "4 - Very good"),
                    (3, "3 - Good"),
                    (2, "2 - Fair"),
                    (1, "1 - Poor"),
                ),
                attrs={"class": "form-select"},
            ),
            "title": forms.TextInput(attrs={"class": "form-control", "maxlength": 120}),
            "body": forms.Textarea(
                attrs={"class": "form-control", "rows": 4, "maxlength": 2000}
            ),
        }
