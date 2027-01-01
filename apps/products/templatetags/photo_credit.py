import re

from django import template

register = template.Library()
_DOMAIN = re.compile(
    r"(?<![\w@.-])(?:https?://)?(?:[\w-]+\.)+(?:[a-zа-яё]{2,}|xn--[\w-]+)"
    r"(?![\w-])(?::\d+)?(?:[/?#]\S*)?\.?", re.I,
)


@register.filter
def credit_label(value, fallback=""):
    """Keep author names, leaving source URLs to the link attributes."""
    if not value:
        return ""
    text = str(value)
    if not _DOMAIN.search(text):
        return text
    return _DOMAIN.sub("", text).strip(" \t\n·/|—–-:,()©") or fallback
