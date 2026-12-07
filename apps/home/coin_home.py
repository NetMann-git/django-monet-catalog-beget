from django.db.models import Count, Q
from django.shortcuts import render

from apps.products.coin_flags import COUNTRY_FLAGS
from apps.products.coin_photos import COMBINED_PHOTO_SIDE, coin_photos
from apps.products.models import CoinType, Continent


def showcase_coins():
    period_path = "denomination__currency_system__period"
    photographed = (
        Q(obverse_image__gt="") | Q(reverse_image__gt="")
        | Q(catalog_photos__has_key="obverse") | Q(catalog_photos__has_key="reverse")
        | Q(catalog_photos__has_key=COMBINED_PHOTO_SIDE)
    )
    coins = CoinType.objects.select_related(period_path + "__country").order_by("pk")
    austrian_euros = coins.filter(
        denomination__currency_system__period__country__slug="austria",
        denomination__currency_system__period__slug="ucoin-311",
    )
    selections = (
        (austrian_euros.filter(catalog_number="KM# 3089"), "reverse"),
        (austrian_euros.filter(denomination__slug="5-eurocents").filter(photographed), "reverse"),
        (austrian_euros.filter(title__icontains="Моцарт").filter(photographed), "obverse"),
    )
    limit = 12
    chosen = {}

    for matches, preferred_side in selections:
        coin = matches.exclude(pk__in=chosen).first()
        if coin is not None:
            chosen[coin.pk] = (coin, preferred_side)

    photographed_coins = coins.filter(photographed).exclude(pk__in=chosen)
    for coin in photographed_coins[:limit - len(chosen)]:
        chosen[coin.pk] = (coin, "obverse")

    if len(chosen) < limit:
        remaining_coins = coins.exclude(pk__in=chosen)
        for coin in remaining_coins[:limit - len(chosen)]:
            chosen[coin.pk] = (coin, "obverse")

    for coin, preferred_side in chosen.values():
        period = coin.denomination.currency_system.period
        photos = [
            photo for photo in coin_photos(coin, period)
            if photo["side"] in {"obverse", "reverse", COMBINED_PHOTO_SIDE}
        ]
        photo = next(
            (photo for photo in photos if photo["side"] == preferred_side),
            photos[0] if photos else None,
        )
        yield {
            "coin": coin,
            "period": period,
            "flag": COUNTRY_FLAGS.get(period.country.slug),
            "photo": photo,
        }


def coin_home(request):
    continents = Continent.objects.filter(countries__isnull=False).annotate(
        coin_count=Count("countries__periods__currency_systems__denominations__coin_types"),
    )
    continent_order = (
        "europe", "asia", "africa", "north-america", "south-america", "america",
        "oceania", "antarctica", "historical-countries",
    )
    positions = {slug: index for index, slug in enumerate(continent_order)}
    return render(request, "home/coin_home.html", {
        "continents": sorted(continents, key=lambda group: positions.get(group.slug, len(positions))),
        "cards": list(showcase_coins()),
    })
