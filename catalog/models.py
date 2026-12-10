from pathlib import Path
from typing import ClassVar
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MinValueValidator,
)
from django.db import models
from django.utils.text import slugify

PRODUCT_IMAGE_MAX_BYTES = 5 * 1024 * 1024
PRODUCT_IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp")


def validate_product_image_size(image):
    if image.size > PRODUCT_IMAGE_MAX_BYTES:
        raise ValidationError("Product images must be 5 MB or smaller.")


def product_image_upload_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    if suffix.lstrip(".") not in PRODUCT_IMAGE_EXTENSIONS:
        suffix = ".jpg"
    return f"products/{uuid4().hex}{suffix}"


def unique_slug(instance, value):
    base_slug = slugify(value) or instance._meta.model_name
    slug = base_slug
    suffix = 2
    existing = type(instance).objects.all()
    if instance.pk:
        existing = existing.exclude(pk=instance.pk)
    while existing.filter(slug=slug).exists():
        slug = f"{base_slug}-{suffix}"
        suffix += 1
    return slug


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(models.Model):
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    sku = models.CharField(max_length=64, unique=True)
    description = models.TextField()
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
    )
    stock = models.PositiveIntegerField(default=0)
    image = models.ImageField(
        upload_to=product_image_upload_path,
        blank=True,
        validators=[
            FileExtensionValidator(allowed_extensions=PRODUCT_IMAGE_EXTENSIONS),
            validate_product_image_size,
        ],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(price__gt=0),
                name="catalog_product_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(stock__gte=0),
                name="catalog_product_stock_nonnegative",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name)
        super().save(*args, **kwargs)

    @property
    def is_in_stock(self):
        return self.stock > 0

    def __str__(self):
        return self.name
