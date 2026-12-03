from django.core.paginator import Paginator
from django.db.models import Count, F, Prefetch
from django.shortcuts import get_object_or_404, render

from .coin_photos import coin_photos
from .models import CoinType, Continent, Country, Period


def index(request):
    countries = Country.objects.prefetch_related("periods")
    continents = Continent.objects.prefetch_related(Prefetch("countries", queryset=countries))
    return render(request, "coins/index.html", {
        "continents": continents,
        "unassigned": countries.filter(continent__isnull=True),
    })


def period_detail(request, country_slug, period_slug):
    period = get_object_or_404(
        Period.objects.select_related("country__continent").prefetch_related("currency_systems__denominations"),
        country__slug=country_slug,
        slug=period_slug,
    )
    coin_types = CoinType.objects.filter(denomination__currency_system__period=period)
    counts = dict(
        coin_types.order_by().values_list("category").annotate(total=Count("pk"))
    )
    categories = list(CoinType.Category.choices)
    if counts.get(""):
        categories.append(("uncategorized", "Без категории"))

    active = request.GET.get("type")
    if active not in dict(categories):
        active = CoinType.Category.REGULAR
    denomination_id = request.GET.get("denomination", "")
    currencies = period.currency_systems.all()
    denomination_options = [
        denomination for currency in currencies for denomination in currency.denominations.all()
    ]
    denominations_by_id = {str(item.pk): item for item in denomination_options}

    visible_types = coin_types.filter(category="" if active == "uncategorized" else active)
    if denomination_id in denominations_by_id:
        visible_types = visible_types.filter(denomination_id=denomination_id)

    page = Paginator(visible_types.select_related("denomination__currency_system"), 48).get_page(
        request.GET.get("page")
    )
    cards = []
    for coin in page:
        photos = [photo for photo in coin_photos(coin, period) if photo["side"] != "edge"]
        cards.append({"coin": coin, "photos": photos})
    page_filters = request.GET.copy()
    page_filters.pop("page", None)

    return render(request, "coins/period.html", {
        "period": period,
        "currencies": currencies,
        "euro_conversion": any(currency.slug == "euro" for currency in currencies)
        or (country_slug, period_slug) == ("austria", "ucoin-311"),
        "tabs": [
            {
                "code": code,
                "label": label,
                "count": counts.get("" if code == "uncategorized" else code, 0),
                "active": code == active,
            }
            for code, label in categories
        ],
        "active": active,
        "denomination_options": denomination_options,
        "selected_denomination": denominations_by_id.get(denomination_id),
        "cards": cards,
        "page": page,
        "page_filters": page_filters.urlencode(),
    })



def type_detail(request, pk):
    coin_type = get_object_or_404(
        CoinType.objects.select_related("denomination__currency_system__period__country"),
        pk=pk,
    )
    period = coin_type.denomination.currency_system.period
    issues = list(coin_type.issues.order_by(F("year").desc(nulls_last=True), "mint", "variety", "pk"))
    return render(request, "coins/type.html", {
        "coin_type": coin_type,
        "period": period,
        "photos": list(coin_photos(coin_type, period)),
        "issues": issues,
        "has_legacy_mintage": any(issue.mintage is not None for issue in issues),
        "other_types": coin_type.denomination.coin_types.exclude(pk=coin_type.pk),
    })
