"""Opt-in, independent from the collection and from helper invitations."""
from datetime import timedelta
import hashlib
from io import BytesIO

from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from PIL import Image, ImageDraw

from .euro_finder import cents, VALUES
from .models import CoinType, EuroTrainingPhoto

CONSENT = "mooneta-euro-362-v1"
LIMIT = 650_000


def fail(message, status=400):
    return JsonResponse({"message": message}, status=status)


def clean_photo(data):
    with Image.open(BytesIO(data), formats=["JPEG"]) as image:
        if image.size != (768, 768):
            raise ValueError()
        rgb = image.convert("RGB")
    mask = Image.new("L", rgb.size)
    ImageDraw.Draw(mask).ellipse((0, 0, 767, 767), fill=255)
    safe = Image.new("RGB", rgb.size, "white")
    safe.paste(rgb, mask=mask)
    if safe.crop((126,126,642,642)).convert("L").getextrema()[0] > 248:
        raise ValueError()
    output = BytesIO()
    safe.save(output, "JPEG", quality=92)
    return output.getvalue()


@never_cache
@require_POST
@csrf_protect
def submit(request, pk):
    if request.headers.get("X-Euro-Consent") != CONSENT or request.headers.get("X-Coin-Confirmed") != "yes":
        return fail("Нужны подтверждение типа и согласие на обучение.")
    if request.content_type != "image/jpeg" or not 0 < int(request.META.get("CONTENT_LENGTH") or 0) <= LIMIT:
        return fail("Нужен небольшой JPEG из окна сравнения.", 413)
    key = "euro362:" + hashlib.sha256(request.META.get("REMOTE_ADDR", "").encode()).hexdigest()
    if not cache.add(key, 1, 600) and cache.incr(key) > 30:
        return fail("Слишком много попыток. Попробуйте позже.", 429)
    if pk > 2**63-1:
        return fail("Недоступный тип.")
    coin = CoinType.objects.select_related("denomination__currency_system__period__country").filter(pk=pk).first()
    if not coin:
        return fail("Тип не найден.", 404)
    system = coin.denomination.currency_system
    unit = cents(coin.denomination)
    if (system.period.country.slug == "eu" or
            (system.slug != "euro" and system.period.name != "Европейский союз (Евро)") or
            not ((coin.category == "1" and unit in VALUES) or (coin.category == "2" and unit == 200))):
        return fail("Недоступный тип.")
    photos = EuroTrainingPhoto.objects
    if photos.filter(approved=False).count() >= 500 or photos.filter(
            received__gte=timezone.now()-timedelta(days=1)).count() >= 200:
        return fail("Приём временно приостановлен. Попробуйте позднее.", 429)
    try:
        jpeg = clean_photo(request.body)
    except (OSError, ValueError, Image.DecompressionBombError):
        return fail("Не удалось проверить изображение. Повторите съёмку.")
    _, created = photos.get_or_create(fingerprint=hashlib.sha256(jpeg).hexdigest(),
        defaults=dict(coin=coin, jpeg=jpeg, consent=CONSENT))
    if not created:
        return fail("Это фото уже получено. Повторно не сохранено.", 409)
    return JsonResponse({"message": "Спасибо! Фото отправлено на проверку."}, status=201)
