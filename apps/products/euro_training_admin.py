import base64
from io import BytesIO
from PIL import Image
from .euro_border import border_warning

from django.contrib import admin
from django.utils.html import format_html

from .coin_photos import coin_photos, COMBINED_PHOTO_SIDE
from .models import EuroTrainingPhoto


@admin.register(EuroTrainingPhoto)
class EuroTrainingPhotoAdmin(admin.ModelAdmin):
    list_display = ("__str__", "country", "received", "approved")
    list_filter = ("approved",)
    fields = ("country", "coin", "received", "consent", "pictures", "approved")
    readonly_fields = ("country", "coin", "received", "consent", "pictures")
    list_select_related = ("coin__denomination__currency_system__period__country",)
    actions = None

    def get_urls(self):
        from django.conf import settings
        from django.urls import path
        urls = super().get_urls()
        if getattr(settings, 'MOONETA_SYNC_CLIENT_DIR', None):
            from .euro_training_panel import panel
            urls.insert(0, path('check/', self.admin_site.admin_view(panel), name='euro_training_check'))
        return urls

    def has_add_permission(self, request):
        return False

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_change_permission = has_delete_permission = has_view_permission

    def get_queryset(self, request):
        return super().get_queryset(request).defer("jpeg")

    @admin.display(description="Страна")
    def country(self, obj):
        return obj.coin.denomination.currency_system.period.country.name

    @admin.display(description="Снимок и эталон")
    def pictures(self, obj):
        faces = {p["side"]: p for p in coin_photos(obj.coin, obj.coin.denomination.currency_system.period)}
        face = faces.get("obverse") or faces.get(COMBINED_PHOTO_SIDE)
        reference = format_html('<img src="{}" width="320" alt="Каталог">', face["url"]) if face else "Нет эталона"
        with Image.open(BytesIO(obj.jpeg)) as img:
            hint = border_warning(img.convert("RGB"))
        return format_html('<p>{}</p><img width="320" alt="Получено" src="data:image/jpeg;base64,{}"> {}',
                           hint, base64.b64encode(obj.jpeg).decode("ascii"), reference)
