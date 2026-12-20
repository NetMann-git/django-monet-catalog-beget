from django import template
from django.conf import settings
from apps.products.management.commands.check_coin_merge import load
from django.core.management import CommandError

from apps.products import coin_sync_credentials as vault
from apps.products.coin_sync_ui import checkpoint

register = template.Library()


@register.simple_tag
def can_sync(request):
    state = request and checkpoint(request)
    if not state:
        return None
    info = dict(last=vault.last_check(), available=vault.win32cred is not None, saved=False)
    try:
        last = load(settings.MOONETA_SYNC_CLIENT_DIR / "last-complete.json")
        if last["users"] == state["users"]:
            info["complete"] = last["time"]
    except (CommandError, KeyError, TypeError):
        pass
    if info["available"]:
        try:
            info["saved"] = bool(vault.credential(vault.target(request.user, state["users"])))
        except CommandError:
            info["available"] = False
    return info
