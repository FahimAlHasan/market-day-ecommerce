from django.urls import reverse
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.serializers import (
    CharField,
    DecimalField,
    ModelSerializer,
    SerializerMethodField,
)
from rest_framework.views import APIView

from .forms import ProductFilterForm
from .models import Category, Product
from .services import PRODUCTS_PER_PAGE, get_catalog_products


class ProductSerializer(ModelSerializer):
    category = CharField(source="category.name", read_only=True)
    price = DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    is_in_stock = SerializerMethodField()
    image = SerializerMethodField()
    detail_url = SerializerMethodField()
    add_to_cart_url = SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "slug",
            "category",
            "price",
            "is_in_stock",
            "image",
            "detail_url",
            "add_to_cart_url",
        )

    def get_is_in_stock(self, product):
        return product.stock > 0

    def get_image(self, product):
        if not product.image:
            return None
        request = self.context.get("request")
        if request is None:
            return product.image.url
        return request.build_absolute_uri(product.image.url)

    def get_detail_url(self, product):
        return reverse("catalog:product_detail", kwargs={"slug": product.slug})

    def get_add_to_cart_url(self, product):
        return reverse("cart:add", args=(product.pk,))


class CategorySerializer(ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name")


class CatalogPagination(PageNumberPagination):
    page_size = PRODUCTS_PER_PAGE


class PublicCatalogAPIView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)


class ProductListAPIView(PublicCatalogAPIView):
    pagination_class = CatalogPagination

    def get(self, request):
        filter_form = ProductFilterForm(request.query_params)
        if not filter_form.is_valid():
            return Response(
                {"errors": filter_form.errors.get_json_data()},
                status=400,
            )

        products = get_catalog_products(filter_form.cleaned_data)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(products, request, view=self)
        serializer = ProductSerializer(
            page,
            many=True,
            context={"request": request},
        )
        return paginator.get_paginated_response(serializer.data)


class CategoryListAPIView(PublicCatalogAPIView):
    def get(self, request):
        categories = Category.objects.filter(is_active=True)
        serializer = CategorySerializer(categories, many=True)
        return Response(serializer.data)
