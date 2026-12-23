from django import template
from django.conf import settings
from django.http.request import split_domain_port

register = template.Library()


@register.simple_tag
def local_training(request):
    return bool(getattr(settings, 'MOONETA_SYNC_CLIENT_DIR', None) and request.user.is_superuser
                and request.META.get('REMOTE_ADDR') in ('127.0.0.1', '::1')
                and split_domain_port(request.get_host())[0] in ('localhost', '127.0.0.1', '[::1]'))


@register.simple_tag
def euro_weights_version():
    if getattr(settings, 'MOONETA_SYNC_CLIENT_DIR', None):
        from apps.products.euro_model_versions import ASSET, digest
        try:
            return digest((settings.BASE_DIR / ASSET).read_bytes())[:16]
        except OSError:
            pass
    return '361'
