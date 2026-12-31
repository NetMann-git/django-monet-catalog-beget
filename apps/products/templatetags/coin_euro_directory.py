from django import template

register = template.Library()


@register.inclusion_tag("coins/_euro_directory.html")
def coin_euro_directory(country):
    return {
        "country": country,
        "periods": country.catalog_periods,
        "coin_count": country.coin_count,
    }
