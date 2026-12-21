"""Positions in percent of the uncropped catalogue photograph, independent of issue year."""
import json
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import CoinPhotoGuide, CoinType

# Catalogue image basename -> year centre, mint centre. Do not infer by denomination.
GERMANY = {
    **dict.fromkeys(("km-207", "km-208", "km-209"), (59, 79, 45, 81)),
    **dict.fromkeys(("km-210", "km-211", "km-212", "km-254", "km-255", "km-256"), (50, 77, 50, 81)),
    **dict.fromkeys(("km-213", "km-214", "km-257", "km-258"), (50, 81, 64, 78)),
    "km-253": (50, 9, 20, 49), "km-259": (50, 76, 62, 74),
    "km-260": (50, 10, 50, 17), "km-261": (50, 9, 66, 27),
    "km-261a": (50, 9, 66, 27), "km-276": (50, 9),
    "km-277": (62, 83, 82, 60), "km-285": (50, 89, 28, 27),
    "km-293": (50, 90, 65, 29), "km-305": (50, 90, 79, 43),
    "km-306": (61, 79), "km-314": (56, 19, 81, 41),
    "km-315": (50, 61, 81, 62), "km-334": (37, 25, 18, 46),
    "km-336": (28, 41, 23, 61), "km-337": (37, 29, 35, 45),
    "km-339": (83, 66, 77, 52), "km-347": (33, 29, 66, 28),
    "km-356": (50, 27, 19, 57), "km-366": (23, 59, 81, 59),
    "km-367": (31, 31, 50, 81), "uc-100": (50, 24, 29, 33),
    "uc-101": (45, 83, 36, 81), "uc-102": (50, 20, 33, 25),
    "uc-103": (30, 49, 26, 53), "uc-104": (37, 30, 20, 50),
    "uc-105": (26, 36, 76, 37), "uc-106": (71, 57, 45, 81),
    "uc-107": (28, 40, 27, 54), "uc-108": (30, 71, 74, 71),
    "uc-109": (31, 40, 26, 46), "uc-110": (54, 81, 72, 64),
    "uc-111": (52, 82, 45, 82), "uc-112": (50, 82, 50, 78),
    "uc-113": (50, 81, 19, 42), "uc-114": (78, 36, 36, 21),
}
BUILTIN = {f"coins/germany/euro-2002-2026/{name}-obverse.jpg": xy for name, xy in GERMANY.items()}


def photo_key(photo):
    return urlsplit(photo["url"]).path


def annotate(coin, photos, custom):
    points = custom.get(coin.pk)
    for photo in photos:
        key = photo_key(photo)
        photo["key"] = key
        photo["guides"] = {}
        if points is None:
            xy = BUILTIN.get(photo.get("path", ""))
            if xy and photo["side"] == "obverse":
                photo["guides"]["year"] = xy[:2]
                if len(xy) == 4:
                    photo["guides"]["mint"] = xy[2:]
        else:
            for field, point in points.items():
                if point[0] == key:
                    photo["guides"][field] = point[1:]
    return photos


def settings_for(owner, ids):
    return dict(CoinPhotoGuide.objects.filter(owner=owner, coin_type_id__in=ids)
                .values_list("coin_type_id", "points"))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, pk):
    from .helper_years import gallery
    coin = get_object_or_404(CoinType.objects.filter(
        issues__collection_wishes__owner=request.user).distinct(), pk=pk)
    photos = annotate(coin, gallery(coin, coin.denomination.currency_system.period),
                      settings_for(request.user, [pk]))
    if request.method == "POST":
        fields = dict(owner=request.user, coin_type=coin)
        if request.POST.get("action") == "reset":
            CoinPhotoGuide.objects.filter(**fields).delete()
        else:
            try:
                points = json.loads(request.POST["points"])
                if not isinstance(points, dict) or set(points) - {"year", "mint"}:
                    raise ValueError
                for point in points.values():
                    if (not isinstance(point, list) or len(point) != 3 or
                            point[0] not in [p["key"] for p in photos] or
                            not all(type(v) in (float, int) and 0 <= v <= 100 for v in point[1:])):
                        raise ValueError
            except (ValueError, KeyError):
                return HttpResponseBadRequest("Проверьте фото и положение меток.")
            CoinPhotoGuide.objects.update_or_create(**fields, defaults={"points": points})
        messages.success(request, "Подсказки обновлены.")
        return redirect("coin_guide", pk=pk)
    return render(request, "coins/coin_guide.html", dict(coin=coin, photos=photos, wishes_tab=True))
