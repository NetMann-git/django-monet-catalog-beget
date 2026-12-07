from django import template

from apps.products.coin_directory import catalog_country_groups

register = template.Library()


@register.inclusion_tag("coins/_catalog_navigation.html", takes_context=True)
def coin_catalog_navigation(context):
    if "groups" in context:
        groups, unassigned = context["groups"], context["unassigned"]
    else:
        groups, unassigned = catalog_country_groups(include_counts=True)
    if unassigned:
        groups = [*groups, {"continent": None, "countries": unassigned}]

    period = context.get("period")
    current_country = None
    other_groups = []
    for group in groups:
        countries = []
        for country in group["countries"]:
            if period and country.pk == period.country_id:
                current_country = country
            else:
                countries.append(country)
        if countries:
            other_groups.append({**group, "countries": countries})

    return {
        "navigation_groups": other_groups,
        "current_country": current_country,
        "current_period": period,
    }
