from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, render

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
        Period.objects.select_related("country").prefetch_related("currency_systems__denominations__coin_types"),
        country__slug=country_slug,
        slug=period_slug,
    )
    return render(request, "coins/period.html", {"period": period})


def type_detail(request, pk):
    coin_type = get_object_or_404(
        CoinType.objects.select_related("denomination__currency_system__period__country"),
        pk=pk,
    )
    return render(request, "coins/type.html", {
        "coin_type": coin_type,
        "period": coin_type.denomination.currency_system.period,
        "issues": coin_type.issues.order_by("year", "mint", "variety", "pk"),
    })
