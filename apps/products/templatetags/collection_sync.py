from django import template
from apps.products.coin_sync_ui import checkpoint

register = template.Library()


@register.simple_tag
def can_sync(request):
    return bool(request and checkpoint(request))
