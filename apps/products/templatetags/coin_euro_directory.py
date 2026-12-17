from django import template
from django.db.models import Count

from apps.products.models import Period

register = template.Library()


@register.inclusion_tag("coins/_euro_directory.html")
def coin_euro_directory(country):
    periods = list(
        Period.objects.filter(name="Европейский союз (Евро)")
        .exclude(country=country)
        .select_related("country")
        .annotate(coin_count=Count("currency_systems__denominations__coin_types"))
    )
    periods.sort(key=lambda period: (
        period.country.name.casefold().replace("ё", "е"),
        period.country.slug,
        period.slug,
    ))
    return {
        "country": country,
        "periods": periods,
        "coin_count": sum(period.coin_count for period in periods),
    }
