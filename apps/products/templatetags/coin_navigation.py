from django import template

from apps.products.coin_directory import catalog_country_groups

register = template.Library()


@register.inclusion_tag("coins/_catalog_navigation.html", takes_context=True)
def coin_catalog_navigation(context):
    if "groups" in context:
        groups, unassigned = context["groups"], context["unassigned"]
    else:
        groups, unassigned = catalog_country_groups()
    if unassigned:
        groups = [*groups, {"continent": None, "countries": unassigned}]

    period = context.get("period")
    if period:
        continent_id = period.country.continent_id
        groups = [
            {**group, "expanded": getattr(group["continent"], "pk", None) == continent_id}
            for group in groups
        ]
    return {"navigation_groups": groups, "current_period": period}
