"""Filtering and search for the coin shop."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import F, IntegerField, Max, Q
from django.db.models.functions import Cast, Lower

from apps.products.constants import AVAILABILITY_CHOICES
from apps.products.models import ProductAttribute
from apps.products.shop_attributes import COIN_SHOP_ATTRIBUTES


def parse_price(value):
    if not value:
        return None
    try:
        price = Decimal(value.replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    if price.is_finite() and 0 <= price <= Decimal("99999999.99"):
        return price.quantize(Decimal("0.01")) if price.as_tuple().exponent >= -2 else None
    return None


def normalize_search(value):
    return value.casefold().replace("ё", "е")


def filter_shop_search(queryset, query):
    """Match words across the listing and its coin characteristics."""
    words = normalize_search(query).split()
    attributes = defaultdict(list)
    values = ProductAttribute.objects.filter(
        product_id__in=queryset.order_by().values("pk"),
        attribute_type__slug__in=COIN_SHOP_ATTRIBUTES,
        attribute_value__isnull=False,
    ).values_list("product_id", "attribute_value__value")
    for product_id, value in values.iterator(chunk_size=2000):
        attributes[product_id].append(value)
    rows = queryset.order_by().values_list(
        "pk", "title", "article", "short_description", "description", "category__title",
    )
    matches = []
    for product_id, *fields in rows.iterator(chunk_size=2000):
        haystack = normalize_search(" ".join(filter(None, fields + attributes[product_id])))
        if all(word in haystack for word in words):
            matches.append(product_id)
    return queryset.filter(pk__in=matches)


class CatalogFilter:
    def __init__(self, params):
        self.query = params.get("q", "").strip()[:255]
        self.sort = params.get("sort", "")
        self.category = params.get("category", "")
        self.badge = params.get("badge", "")
        self.availability = params.get("availability", "")
        self.attributes = {slug: params.get(slug, "") for slug in COIN_SHOP_ATTRIBUTES}
        self.price_min = params.get("price_min", "")
        self.price_max = params.get("price_max", "")
        self.lower = parse_price(self.price_min)
        self.upper = parse_price(self.price_max)
        self.invalid_price = (
            (self.price_min and self.lower is None)
            or (self.price_max and self.upper is None)
            or (self.lower is not None and self.upper is not None and self.lower > self.upper)
        )

    def apply(self, queryset):
        if self.invalid_price:
            return queryset.none()
        if self.category:
            if not (self.category.isascii() and self.category.isdecimal() and len(self.category) < 19):
                return queryset.none()
            queryset = queryset.filter(category_id=self.category)
        if self.badge:
            queryset = queryset.filter(badges__slug=self.badge)
        if self.availability:
            queryset = queryset.filter(availability_status=self.availability)
        for slug, value in self.attributes.items():
            if value:
                products = ProductAttribute.objects.filter(
                    attribute_type__slug=slug, attribute_value__value=value,
                ).values("product_id")
                queryset = queryset.filter(pk__in=products)
        if self.lower is not None or self.upper is not None:
            queryset = queryset.filter(currency="RUB")
            if self.lower is not None:
                queryset = queryset.filter(price__gte=self.lower)
            if self.upper is not None:
                queryset = queryset.filter(price__lte=self.upper)
        if self.query:
            queryset = filter_shop_search(queryset, self.query)
        ordering = {
            "price_asc": "price",
            "price_desc": "-price",
            "title_asc": Lower("title"),
            "title_desc": Lower("title").desc(),
        }
        if self.sort in ordering:
            return queryset.order_by(ordering[self.sort], "pk")
        if self.sort == "year_desc":
            year = Max(
                Cast("attributes__attribute_value__value", IntegerField()),
                filter=Q(
                    attributes__attribute_type__slug="coin_year",
                    attributes__attribute_value__value__regex=r"^-?[0-9]{1,4}$",
                ),
            )
            return queryset.annotate(shop_year=year).order_by(
                F("shop_year").desc(nulls_last=True),
                "pk",
            )
        return queryset

    def context(self, base_products, categories):
        options = defaultdict(list)
        pairs = ProductAttribute.objects.filter(
            product_id__in=base_products.order_by().values("pk"),
            attribute_type__slug__in=COIN_SHOP_ATTRIBUTES,
            attribute_value__isnull=False,
        ).order_by("attribute_value__value").values_list(
            "attribute_type__slug", "attribute_value__value",
        ).distinct()
        for slug, value in pairs:
            if slug == "coin_year" and not (
                value.removeprefix("-").isascii() and value.removeprefix("-").isdecimal()
                and len(value.removeprefix("-")) <= 4
            ):
                continue
            options[slug].append((value, f"{value[1:]} до н. э." if slug == "coin_year" and value.startswith("-") else value))
        years = options["coin_year"]
        years.sort(key=lambda option: int(option[0]), reverse=True)
        filters = [
            ("category", "Категория", self.category, [(str(c.pk), c.title) for c in categories]),
            *((slug, label, self.attributes[slug], options[slug])
              for slug, label in COIN_SHOP_ATTRIBUTES.items()),
            ("availability", "Наличие", self.availability, AVAILABILITY_CHOICES),
        ]
        controls = [
            {"key": key, "label": label, "value": value, "options": choices,
             "display": dict(choices).get(value, value)}
            for key, label, value, choices in filters
        ]
        active = [(control["key"], control["value"]) for control in controls if control["value"]]
        active.extend((key, value) for key, value in (
            ("q", self.query), ("badge", self.badge),
            ("price_min", self.price_min), ("price_max", self.price_max),
        ) if value)
        return {
            "shop_controls": controls,
            "active_shop_parameters": active,
            "active_filter_count": len(active),
            "selected_badge": self.badge,
            "search_query": self.query,
            "selected_sort": self.sort,
            "selected_price_min": self.price_min,
            "selected_price_max": self.price_max,
            "invalid_price": self.invalid_price,
        }
