from django import template
from ..models import CoinQuestion

register = template.Library()


@register.simple_tag
def unanswered_coins(user):
    if not getattr(user, "is_authenticated", False):
        return 0
    return CoinQuestion.objects.filter(owner=user, status="new").count()
